import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from decnef.cli import build_parser
from decnef.config.schema import config_from_mapping
from decnef.decoder import DecoderScorer
from decnef.io import parse_dicom_name, prepare_realtime_volume_input
from decnef.realtime import (
    JsonlFeedbackPublisher,
    LatestJsonFeedbackPublisher,
    RealtimeOnlineRunner,
    RealtimeSessionRunner,
    RealtimeVolumeResult,
    RealtimeVolumeSettings,
    EventSchedule,
    UdpFeedbackPublisher,
    aggregate_trial_scores,
    build_trial_event_schedule,
    discover_existing_dicoms,
    feedback_payload,
    framewise_displacement,
    load_reference_score_stats,
    realtime_run_paths,
    robust_z,
    write_event_schedule_csv,
    write_trial_scores,
)
from decnef.templates import get_template, render_template_config
from decnef.workflows import build_workflow_commands, format_workflow_commands


def _cfg():
    return config_from_mapping(
        {
            "subject": "sub-001",
            "session": "day-01",
            "paths": {
                "data_root": "/raw",
                "incoming_root": "/incoming",
                "output_root": "/derivatives",
                "decoder": "/decoder.nii",
            },
            "scanner": {"tr": 1.0, "epi_phase_encoding": "PA"},
        }
    )


def test_realtime_run_paths_keep_legacy_volume_names() -> None:
    paths = realtime_run_paths(_cfg(), "003")

    assert paths.run_dir == Path("/derivatives/sub-001/day-01/func/003")
    assert paths.raw_volume(7) == paths.run_dir / "raw" / "vol_00007.nii"
    assert paths.mc_volume(7) == paths.run_dir / "mc" / "vol_00007_mc.nii"
    assert paths.unwarped_volume(7) == paths.run_dir / "unwarped" / "vol_00007_mc_uw.nii"
    assert paths.reg_volume(7) == paths.run_dir / "reg" / "vol_00007_reg.nii"


def test_parse_dicom_name_and_dry_run_conversion_path(tmp_path: Path) -> None:
    parsed = parse_dicom_name("001_000004_000003.dcm")

    assert parsed is not None
    assert parsed.series_id == 1
    assert parsed.run_id == 4
    assert parsed.scan == 3
    prepared = prepare_realtime_volume_input(
        dicom_path=tmp_path / "001_000004_000003.dcm",
        raw_dir=tmp_path / "raw",
        volume_idx=3,
        dry_run=True,
    )
    assert prepared.raw_nii == tmp_path / "raw" / "vol_00003.nii"


def test_discover_existing_dicoms_filters_run_and_sorts_scan(tmp_path: Path) -> None:
    for name in [
        "001_000004_000003.dcm",
        "001_000004_000001.dcm",
        "001_000005_000002.dcm",
        "notes.txt",
    ]:
        (tmp_path / name).touch()

    volumes = discover_existing_dicoms(tmp_path, run="4")

    assert [item.volume_idx for item in volumes] == [1, 3]
    assert [item.dicom_path.name for item in volumes] == [
        "001_000004_000001.dcm",
        "001_000004_000003.dcm",
    ]


def _dummy_result(volume_idx: int, event_type: str | None = None) -> RealtimeVolumeResult:
    base = Path("/run")
    return RealtimeVolumeResult(
        volume_idx=volume_idx,
        raw_nii=base / "raw.nii",
        mc_nii=base / "mc.nii",
        unwarped_nii=base / "uw.nii",
        reg_nii=base / "reg.nii",
        score_input_nii=base / "score.nii",
        score_input_orig_nii=None,
        fd=0.12,
        reg_ready=True,
        score_raw=1.5,
        event_type=event_type,
    )


def test_feedback_payload_and_file_publishers(tmp_path: Path) -> None:
    result = _dummy_result(5)
    payload = feedback_payload(result)
    event_payload = feedback_payload(_dummy_result(6, event_type="feedback"))

    assert payload["volume_idx"] == 5
    assert payload["score_raw"] == 1.5
    assert event_payload["event_type"] == "feedback"
    jsonl = tmp_path / "feedback.jsonl"
    latest = tmp_path / "latest.json"
    JsonlFeedbackPublisher(jsonl).publish(result)
    LatestJsonFeedbackPublisher(latest).publish(result)

    assert json.loads(jsonl.read_text(encoding="utf-8").splitlines()[0])["volume_idx"] == 5
    assert json.loads(latest.read_text(encoding="utf-8"))["score_raw"] == 1.5


def test_udp_feedback_publisher_sends_json_payload() -> None:
    class FakeSocket:
        def __init__(self):
            self.sent = []
            self.closed = False

        def sendto(self, payload, address):
            self.sent.append((payload, address))

        def close(self):
            self.closed = True

    fake = FakeSocket()
    publisher = UdpFeedbackPublisher(
        "127.0.0.1",
        5555,
        socket_factory=lambda family, kind: fake,
    )

    publisher.publish(_dummy_result(7, event_type="feedback"))
    publisher.close()

    payload, address = fake.sent[0]
    decoded = json.loads(payload.decode("utf-8"))
    assert address == ("127.0.0.1", 5555)
    assert decoded["volume_idx"] == 7
    assert decoded["event_type"] == "feedback"
    assert fake.closed is True


def test_reference_score_stats_use_reg_ready_and_skip_first_ready(tmp_path: Path) -> None:
    scores = tmp_path / "scores.csv"
    scores.write_text(
        "\n".join(
            [
                "volume_idx,timestamp,score_raw,score_original,reg_ready,event_type",
                "1,0,10,,0,",
                "2,0,20,,1,",
                "3,0,30,,1,",
                "4,0,50,,1,",
            ]
        ),
        encoding="utf-8",
    )

    stats = load_reference_score_stats(scores, run_label="ref")

    assert stats is not None
    assert stats["run"] == "ref"
    assert stats["used_reg_ready"] is True
    assert stats["skipped_first_reg_ready"] is True
    assert stats["n"] == 2
    assert np.isclose(stats["mean"], 40.0)


def test_online_runner_waits_for_expected_scan(tmp_path: Path) -> None:
    class DummyRunner:
        settings = SimpleNamespace(run="4")

        def __init__(self) -> None:
            self.calls: list[str] = []

        def process_dicom(self, dicom_path: Path) -> RealtimeVolumeResult:
            self.calls.append(dicom_path.name)
            parsed = dicom_path.stem.split("_")
            return _dummy_result(int(parsed[2]))

    runner = DummyRunner()
    online = RealtimeOnlineRunner(runner, start_scan=1)
    scan_2 = tmp_path / "001_000004_000002.dcm"
    scan_1 = tmp_path / "001_000004_000001.dcm"
    scan_2.touch()
    scan_1.touch()

    assert online.enqueue(scan_2) is True
    assert online.drain_ready().processed == []
    assert online.enqueue(scan_1) is True
    drained = online.drain_ready()

    assert [result.volume_idx for result in drained.processed] == [1, 2]
    assert runner.calls == ["001_000004_000001.dcm", "001_000004_000002.dcm"]


def test_event_schedule_reads_csv_and_json(tmp_path: Path) -> None:
    csv_path = tmp_path / "events.csv"
    csv_path.write_text(
        "\n".join(
            [
                "start_volume,end_volume,event_type,trial",
                "1,10,baseline,",
                "11,13,cue,1",
                "14,18,scans,1",
            ]
        ),
        encoding="utf-8",
    )
    json_path = tmp_path / "events.json"
    json_path.write_text(
        json.dumps({"events": [{"start_tr": 19, "end_tr": 21, "stage": "feedback"}]}),
        encoding="utf-8",
    )

    csv_schedule = EventSchedule.from_path(csv_path)
    json_schedule = EventSchedule.from_path(json_path)

    assert csv_schedule.event_type_for_volume(2) == "baseline"
    assert csv_schedule.event_for_volume(12).trial == "1"
    assert csv_schedule.event_type_for_volume(99) is None
    assert json_schedule.event_type_for_volume(20) == "feedback"


def test_build_trial_event_schedule_writes_expected_windows(tmp_path: Path) -> None:
    schedule = build_trial_event_schedule(
        n_trials=2,
        skip_first_trs=1,
        baseline_trs=2,
        iti_trs=1,
        cue_trs=1,
        scans_trs=2,
        delay_trs=1,
        feedback_trs=1,
    )
    out = tmp_path / "generated_events.csv"
    write_event_schedule_csv(out, schedule)
    reloaded = EventSchedule.from_path(out)

    assert reloaded.event_type_for_volume(1) == "skip"
    assert reloaded.event_type_for_volume(3) == "baseline"
    assert reloaded.event_type_for_volume(6) == "scans"
    assert reloaded.event_for_volume(13).trial == "2"


def test_trial_score_aggregation_uses_scans_windows_and_reg_ready(tmp_path: Path) -> None:
    scores = tmp_path / "scores.csv"
    scores.write_text(
        "\n".join(
            [
                "volume_idx,timestamp,score_raw,score_original,reg_ready,event_type",
                "14,0,10,,1,scans",
                "15,0,20,,0,scans",
                "16,0,30,,1,scans",
                "24,0,50,,1,scans",
                "25,0,70,,1,scans",
            ]
        ),
        encoding="utf-8",
    )
    schedule = EventSchedule.from_path(_write_events(tmp_path))
    rows = aggregate_trial_scores(
        scores_csv=scores,
        event_schedule=schedule,
        reference_stats={"mean": 40.0, "std": 10.0},
    )
    out_csv = tmp_path / "trial_scores.csv"
    write_trial_scores(out_csv, rows)

    assert len(rows) == 2
    assert rows[0].trial == "1"
    assert rows[0].n_scores_used == 2
    assert np.isclose(rows[0].trial_score_raw, 20.0)
    assert np.isclose(rows[0].trial_score_z, -2.0)
    assert rows[1].trial_score_raw == 60.0
    assert out_csv.exists()


def test_framewise_displacement_uses_degree_rotations() -> None:
    motion = np.array([1.0, 2.0, 3.0, 1.0, 0.0, 0.0])
    fd, delta = framewise_displacement(motion, np.zeros(6), radius_mm=50.0)

    assert np.allclose(delta, motion)
    assert np.isclose(fd, 6.0 + 50.0 * np.pi / 180.0)


def test_robust_z_waits_for_history_and_uses_mad() -> None:
    assert np.isnan(robust_z(1.0, [1.0, 1.1, 0.9, 1.0]))
    assert robust_z(10.0, [1.0, 1.1, 0.9, 1.0, 1.2]) > 10.0


def test_decoder_scorer_reads_roi_txt(tmp_path: Path) -> None:
    roi = tmp_path / "ROI_DECODER.txt"
    roi.write_text(
        "\n".join(
            [
                "2 2 2",
                "2",
                "1 1 1 0.5 0",
                "2 1 1 1.0 0",
                "0 0 0 2.0 0",
            ]
        ),
        encoding="utf-8",
    )
    scorer = DecoderScorer(tmp_path / "unused_decoder.nii", roi_txt=roi)
    volume = np.zeros((2, 2, 2), dtype=np.float32)
    volume[0, 0, 0] = 2.0
    volume[1, 0, 0] = 3.0

    assert scorer.score_from_array(volume) == 6.0


def test_rt_parser_accepts_existing_and_feedback_args() -> None:
    args = build_parser().parse_args(
        [
            "rt",
            "--config",
            "decnef_config.yml",
            "--run",
            "4",
            "--mode",
            "existing",
            "--limit",
            "2",
            "--reference-scores",
            "ref/scores.csv",
            "--event-schedule",
            "events.csv",
            "--feedback-latest-json",
            "feedback/latest.json",
            "--feedback-udp",
            "127.0.0.1:5555",
        ]
    )

    assert args.mode == "existing"
    assert args.run == "4"
    assert args.limit == 2
    assert args.reference_scores == Path("ref/scores.csv")
    assert args.event_schedule == Path("events.csv")
    assert args.feedback_udp == "127.0.0.1:5555"


def test_trial_scores_parser() -> None:
    args = build_parser().parse_args(
        [
            "trial-scores",
            "--scores",
            "func/1/scores.csv",
            "--event-schedule",
            "events.csv",
            "--output",
            "func/1/trial_scores.csv",
            "--event-type",
            "scans",
            "--event-type",
            "feedback",
        ]
    )

    assert args.scores == Path("func/1/scores.csv")
    assert args.event_type == ["scans", "feedback"]


def test_make_event_schedule_parser() -> None:
    args = build_parser().parse_args(
        [
            "make-event-schedule",
            "--output",
            "events.csv",
            "--n-trials",
            "20",
            "--baseline-trs",
            "10",
            "--scans-trs",
            "5",
            "--feedback-trs",
            "3",
        ]
    )

    assert args.output == Path("events.csv")
    assert args.n_trials == 20
    assert args.scans_trs == 5


def test_experiment_templates_render_expected_config() -> None:
    basic = render_template_config("basic")
    nf = render_template_config("nf-basic")
    resting = render_template_config("resting-state")

    assert "event_schedule: events.csv" in nf
    assert "enable_motion_regression: true" in nf
    assert "analysis_space: epi" in resting
    assert "enable_motion_regression: false" in basic
    assert get_template("nf-basic").schedule_defaults is not None


def test_templates_parser_and_init_template_with_schedule(tmp_path: Path) -> None:
    parser = build_parser()
    list_args = parser.parse_args(["templates"])
    show_args = parser.parse_args(["templates", "--name", "nf-basic"])
    init_args = parser.parse_args(
        [
            "init",
            str(tmp_path),
            "--template",
            "nf-basic",
            "--with-schedule",
        ]
    )

    assert list_args.cmd == "templates"
    assert show_args.name == "nf-basic"
    assert init_args.func(init_args) == 0
    assert (tmp_path / "decnef_config.yml").exists()
    assert (tmp_path / "events.csv").exists()
    assert "event_schedule: events.csv" in (tmp_path / "decnef_config.yml").read_text()
    assert EventSchedule.from_path(tmp_path / "events.csv").event_type_for_volume(11) == "iti"


def test_session_metadata_is_written_for_run(tmp_path: Path) -> None:
    events = _write_events(tmp_path)
    cfg = config_from_mapping(
        {
            "subject": "sub-001",
            "session": "day-01",
            "paths": {
                "data_root": str(tmp_path / "raw"),
                "incoming_root": str(tmp_path / "incoming"),
                "output_root": str(tmp_path / "derivatives"),
                "decoder": str(tmp_path / "decoder.nii"),
            },
            "scanner": {"tr": 1.0, "epi_phase_encoding": "PA"},
        }
    )
    settings = RealtimeVolumeSettings(
        run="4",
        analysis_space="epi",
        enable_motion_regression=True,
        event_schedule=EventSchedule.from_path(events),
    )
    runner = RealtimeSessionRunner(cfg, settings, incoming_dir=tmp_path / "incoming")
    runner.write_session_metadata(mode="existing")

    metadata_path = runner.processor.paths.session_metadata_file
    payload = json.loads(metadata_path.read_text(encoding="utf-8"))

    assert payload["run"] == "4"
    assert payload["mode"] == "existing"
    assert payload["analysis_space"] == "epi"
    assert payload["enable_motion_regression"] is True
    assert payload["event_schedule"] == str(events)


def test_workflow_commands_include_template_specific_steps() -> None:
    nf_commands = build_workflow_commands(
        template_name="nf-basic",
        config_path=Path("decnef_config.yml"),
        run="4",
    )
    resting_commands = build_workflow_commands(
        template_name="resting-state",
        config_path=Path("decnef_config.yml"),
        run="5",
    )
    nf_text = format_workflow_commands(nf_commands)
    resting_text = format_workflow_commands(resting_commands)

    assert "decnef rt --config decnef_config.yml --run 4 --mode watch" in nf_text
    assert "--event-schedule events.csv" in nf_text
    assert "trial-scores" in nf_text
    assert "trial-scores" not in resting_text


def test_workflow_parser() -> None:
    args = build_parser().parse_args(
        [
            "workflow",
            "--template",
            "nf-basic",
            "--config",
            "my_experiment/decnef_config.yml",
            "--run",
            "9",
        ]
    )

    assert args.template == "nf-basic"
    assert args.run == "9"


def _write_events(tmp_path: Path) -> Path:
    path = tmp_path / "events.csv"
    path.write_text(
        "\n".join(
            [
                "start_volume,end_volume,event_type,trial",
                "14,16,scans,1",
                "24,25,scans,2",
            ]
        ),
        encoding="utf-8",
    )
    return path
