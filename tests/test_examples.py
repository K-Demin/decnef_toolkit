from pathlib import Path

from decnef.realtime import EventSchedule
from decnef.workflows import build_workflow_commands, format_workflow_commands


ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


def test_example_configs_have_required_sections() -> None:
    configs = [
        EXAMPLES / "decnef_config.yml",
        EXAMPLES / "basic" / "decnef_config.yml",
        EXAMPLES / "nf_basic" / "decnef_config.yml",
        EXAMPLES / "resting_state" / "decnef_config.yml",
    ]
    for config in configs:
        text = config.read_text(encoding="utf-8")
        assert "subject:" in text
        assert "paths:" in text
        assert "scanner:" in text
        assert "preproc:" in text
        assert "realtime:" in text
        assert "decoder:" in text
        assert "fieldmap_method: pyhysco" in text
        assert "use_preloaded_pyhysco: true" in text


def test_nf_example_event_schedule_loads() -> None:
    schedule = EventSchedule.from_path(EXAMPLES / "nf_basic" / "events.csv")

    assert schedule.event_type_for_volume(1) == "baseline"
    assert schedule.event_type_for_volume(14) == "scans"
    assert schedule.event_type_for_volume(20) == "feedback"
    assert schedule.event_for_volume(26).trial == "2"


def test_workflow_for_nf_example_mentions_feedback_and_trial_scores() -> None:
    commands = build_workflow_commands(
        template_name="nf-basic",
        config_path=EXAMPLES / "nf_basic" / "decnef_config.yml",
        run="1",
        event_schedule=EXAMPLES / "nf_basic" / "events.csv",
    )
    text = format_workflow_commands(commands)

    assert "decnef rt" in text
    assert "--feedback-latest-json feedback\\latest.json" in text or (
        "--feedback-latest-json feedback/latest.json" in text
    )
    assert "trial-scores" in text
