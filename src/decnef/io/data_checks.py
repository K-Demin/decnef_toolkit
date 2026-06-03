from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from decnef.config import DecnefConfig


@dataclass(frozen=True)
class DataCheck:
    name: str
    path: Path
    ok: bool
    required: bool = True


def check_configured_data(cfg: DecnefConfig) -> list[DataCheck]:
    checks = [
        DataCheck("data_root", cfg.paths.data_root, cfg.paths.data_root.exists()),
        DataCheck("incoming_root", cfg.paths.incoming_root, cfg.paths.incoming_root.exists()),
        DataCheck(
            "output_root",
            cfg.paths.output_root,
            cfg.paths.output_root.exists(),
            required=False,
        ),
        DataCheck("decoder", cfg.paths.decoder, cfg.paths.decoder.exists()),
    ]
    if cfg.paths.t1 is not None:
        checks.append(DataCheck("T1", cfg.paths.t1, cfg.paths.t1.exists()))
    if cfg.paths.epi is not None:
        checks.append(DataCheck("offline EPI", cfg.paths.epi, cfg.paths.epi.exists()))
    if cfg.paths.ap is not None:
        checks.append(DataCheck("AP fieldmap", cfg.paths.ap, cfg.paths.ap.exists()))
    if cfg.paths.pa is not None:
        checks.append(DataCheck("PA fieldmap", cfg.paths.pa, cfg.paths.pa.exists()))
    if cfg.paths.mni_template is not None:
        checks.append(
            DataCheck("MNI template", cfg.paths.mni_template, cfg.paths.mni_template.exists())
        )
    return checks


def format_data_checks(checks: list[DataCheck]) -> str:
    lines: list[str] = []
    for check in checks:
        status = "OK" if check.ok else ("MISSING" if check.required else "WILL CREATE")
        lines.append(f"{status}: {check.name} - {check.path}")
    return "\n".join(lines)
