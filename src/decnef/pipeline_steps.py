from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class PipelineStep:
    name: str
    package: str
    description: str
    inputs: tuple[str, ...] = field(default_factory=tuple)
    outputs: tuple[str, ...] = field(default_factory=tuple)


def format_steps(steps: list[PipelineStep]) -> str:
    lines: list[str] = []
    for idx, step in enumerate(steps, start=1):
        lines.append(f"{idx}. {step.name} ({step.package})")
        lines.append(f"   {step.description}")
        if step.inputs:
            lines.append(f"   inputs: {', '.join(step.inputs)}")
        if step.outputs:
            lines.append(f"   outputs: {', '.join(step.outputs)}")
    return "\n".join(lines)
