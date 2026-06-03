from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from decnef.config import DecnefConfig


def merge_session_metadata(path: Path, payload: dict[str, Any]) -> dict[str, Any]:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data: dict[str, Any] = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
    data.update(payload)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return data


def realtime_session_metadata(
    *,
    cfg: DecnefConfig,
    settings,
    incoming_dir: Path,
    mode: str,
) -> dict[str, Any]:
    event_schedule = getattr(settings, "event_schedule", None)
    event_source = getattr(event_schedule, "source", None)
    return {
        "created_at": time.time(),
        "subject": cfg.subject,
        "session": cfg.session,
        "run": settings.run,
        "mode": mode,
        "incoming_dir": str(incoming_dir),
        "analysis_space": settings.analysis_space or cfg.preproc.analysis_space,
        "fieldmap_method": settings.fieldmap_method or cfg.preproc.fieldmap_method,
        "rt_ref_epi": str(cfg.rt_ref_epi),
        "fmap_dir": str(cfg.fmap_dir),
        "pyhysco_fieldmap": str(cfg.pyhysco_fieldmap),
        "voxel_norm_ref_volumes": settings.norm_ref_volumes,
        "enable_motion_regression": bool(settings.enable_motion_regression),
        "enable_fd_censor": bool(settings.enable_fd_censor),
        "fd_threshold": settings.fd_threshold,
        "enable_dvars_censor": bool(settings.enable_dvars_censor),
        "dvars_threshold": settings.dvars_threshold,
        "event_schedule": str(event_source) if event_source is not None else None,
    }
