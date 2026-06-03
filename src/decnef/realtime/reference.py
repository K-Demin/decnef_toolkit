from __future__ import annotations

import csv
import math
from pathlib import Path

import numpy as np


def load_reference_score_stats(
    scores_csv: Path,
    *,
    regression_status_csv: Path | None = None,
    run_label: str | None = None,
) -> dict | None:
    scores_path = Path(scores_csv)
    if not scores_path.exists():
        return None

    reg_ready_map = _load_reg_ready_map(regression_status_csv)
    scores_all: list[float] = []
    scores_ready: list[tuple[int, float]] = []
    has_score_reg_ready = False

    with scores_path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        has_score_reg_ready = bool(reader.fieldnames and "reg_ready" in reader.fieldnames)
        for row in reader:
            try:
                volume_idx = int(row["volume_idx"])
                raw = float(row["score_raw"])
            except (TypeError, ValueError, KeyError):
                continue
            if not math.isfinite(raw):
                continue
            scores_all.append(raw)
            ready = _row_reg_ready(row) if has_score_reg_ready else None
            if reg_ready_map is not None:
                ready = reg_ready_map.get(volume_idx, False)
            if ready is None:
                ready = True
            if ready:
                scores_ready.append((volume_idx, raw))

    used_reg_ready = reg_ready_map is not None or has_score_reg_ready
    skipped_first_reg_ready = False
    if scores_ready and used_reg_ready:
        scores = [raw for _, raw in scores_ready[1:]]
        skipped_first_reg_ready = True
    else:
        scores = list(scores_all)
        used_reg_ready = False

    if used_reg_ready and not scores:
        scores = list(scores_all)
        used_reg_ready = False
        skipped_first_reg_ready = False

    if len(scores) < 2:
        return None

    values = np.asarray(scores, dtype=float)
    mean = float(np.nanmean(values))
    std = float(np.nanstd(values))
    if not math.isfinite(std) or std <= 0:
        return None

    return {
        "run": str(run_label or scores_path.parent.name),
        "mean": mean,
        "std": std,
        "n": int(len(scores)),
        "used_reg_ready": used_reg_ready,
        "skipped_first_reg_ready": skipped_first_reg_ready,
    }


def _load_reg_ready_map(path: Path | None) -> dict[int, bool] | None:
    if path is None or not Path(path).exists():
        return None
    out: dict[int, bool] = {}
    with Path(path).open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        if (
            not reader.fieldnames
            or "volume_idx" not in reader.fieldnames
            or "reg_ready" not in reader.fieldnames
        ):
            return None
        for row in reader:
            try:
                out[int(row["volume_idx"])] = bool(int(row["reg_ready"]))
            except (TypeError, ValueError, KeyError):
                continue
    return out


def _row_reg_ready(row: dict[str, str]) -> bool | None:
    try:
        value = row["reg_ready"]
        if value == "":
            return None
        return bool(int(value))
    except (TypeError, ValueError, KeyError):
        return None
