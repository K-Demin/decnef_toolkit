from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from decnef.templates import ExperimentTemplate, get_template


@dataclass(frozen=True)
class WorkflowCommand:
    label: str
    command: str
    description: str


def build_workflow_commands(
    *,
    template_name: str,
    config_path: Path,
    run: str,
    event_schedule: Path | None = None,
    feedback_dir: Path = Path("feedback"),
) -> list[WorkflowCommand]:
    template = get_template(template_name)
    config = Path(config_path)
    commands = [
        WorkflowCommand(
            "Check environment",
            "decnef check-env --scope realtime",
            "Confirm Python packages and external realtime tools are visible.",
        ),
        WorkflowCommand(
            "Check data paths",
            f"decnef check-data --config {config}",
            "Confirm the config points to expected inputs and prepared outputs.",
        ),
        WorkflowCommand(
            "Inspect plan",
            f"decnef inspect --config {config}",
            "Print resolved paths and the offline/realtime processing plan.",
        ),
        WorkflowCommand(
            "Prepare fieldmap",
            f"decnef prepare-fieldmap --config {config} --execute",
            "Motion-correct AP/PA to rt_ref_epi and build the PyHySCO fieldmap.",
        ),
    ]
    commands.extend(_realtime_commands(template, config, run, event_schedule, feedback_dir))
    return commands


def format_workflow_commands(commands: list[WorkflowCommand]) -> str:
    lines: list[str] = []
    for idx, item in enumerate(commands, start=1):
        lines.append(f"{idx}. {item.label}")
        lines.append(f"   {item.description}")
        lines.append(f"   {item.command}")
    return "\n".join(lines)


def _realtime_commands(
    template: ExperimentTemplate,
    config: Path,
    run: str,
    event_schedule: Path | None,
    feedback_dir: Path,
) -> list[WorkflowCommand]:
    latest_feedback = Path(feedback_dir) / "latest.json"
    events = Path(event_schedule or template.event_schedule or "events.csv")
    base_rt = (
        f"decnef rt --config {config} --run {run} --mode watch "
        f"--feedback-latest-json {latest_feedback}"
    )
    if template.event_schedule:
        base_rt += f" --event-schedule {events}"

    commands = [
        WorkflowCommand(
            "Start realtime run",
            f"{base_rt} --execute",
            "Watch incoming DICOMs, process volumes in order, and publish feedback.",
        )
    ]
    if template.event_schedule:
        commands.append(
            WorkflowCommand(
                "Aggregate trial scores",
                (
                    f"decnef trial-scores --scores func/{run}/scores.csv "
                    f"--event-schedule {events} --output func/{run}/trial_scores.csv"
                ),
                "Average per-volume decoder scores over each trial's scans window.",
            )
        )
    return commands
