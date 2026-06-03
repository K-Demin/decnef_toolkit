from pathlib import Path

import numpy as np

from decnef.config.schema import config_from_mapping
from decnef.decoder import DecoderScorer
from decnef.io import parse_dicom_name, prepare_realtime_volume_input
from decnef.realtime import (
    discover_existing_dicoms,
    framewise_displacement,
    realtime_run_paths,
    robust_z,
)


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
