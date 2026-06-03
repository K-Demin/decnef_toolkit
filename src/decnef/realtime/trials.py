from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from decnef.realtime.events import EventSchedule


@dataclass(frozen=True)
class TrialScore:
    trial: str
    score_window_start_volume: int
    score_window_end_volume: int
    n_scores_used: int
    trial_score_raw: float
    trial_score_z: float | None = None
    trial_score_percentile: float | None = None

    @property
    def score_missing(self) -> int:
        return int(self.n_scores_used == 0 or not np.isfinite(self.trial_score_raw))


def aggregate_trial_scores(
    *,
    scores_csv: Path,
    event_schedule: EventSchedule,
    event_types: tuple[str, ...] = ("scans",),
    score_column: str = "score_raw",
    reference_stats: dict | None = None,
    require_reg_ready: bool = True,
) -> list[TrialScore]:
    scores = _load_scores(
        scores_csv,
        score_column=score_column,
        require_reg_ready=require_reg_ready,
    )
    windows_by_trial = _trial_windows(event_schedule, event_types)
    results: list[TrialScore] = []
    for trial, (start, end) in sorted(
        windows_by_trial.items(),
        key=lambda item: _sort_key(item[0]),
    ):
        used = [
            score
            for volume_idx, score in scores.items()
            if start <= volume_idx <= end and np.isfinite(score)
        ]
        trial_raw = float(np.mean(used)) if used else float("nan")
        trial_z = _z_score(trial_raw, reference_stats)
        results.append(
            TrialScore(
                trial=trial,
                score_window_start_volume=start,
                score_window_end_volume=end,
                n_scores_used=len(used),
                trial_score_raw=trial_raw,
                trial_score_z=trial_z,
                trial_score_percentile=_percentile_from_z(trial_z),
            )
        )
    return results


def write_trial_scores(path: Path, rows: list[TrialScore]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "trial",
                "score_window_start_volume",
                "score_window_end_volume",
                "n_scores_used",
                "trial_score_raw",
                "trial_score_z",
                "trial_score_percentile",
                "score_missing",
            ],
        )
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    "trial": row.trial,
                    "score_window_start_volume": row.score_window_start_volume,
                    "score_window_end_volume": row.score_window_end_volume,
                    "n_scores_used": row.n_scores_used,
                    "trial_score_raw": row.trial_score_raw,
                    "trial_score_z": "" if row.trial_score_z is None else row.trial_score_z,
                    "trial_score_percentile": ""
                    if row.trial_score_percentile is None
                    else row.trial_score_percentile,
                    "score_missing": row.score_missing,
                }
            )


def _load_scores(
    scores_csv: Path,
    *,
    score_column: str,
    require_reg_ready: bool,
) -> dict[int, float]:
    out: dict[int, float] = {}
    with Path(scores_csv).open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            if require_reg_ready and row.get("reg_ready") not in (None, "", "1", "True", "true"):
                continue
            try:
                out[int(row["volume_idx"])] = float(row[score_column])
            except (KeyError, TypeError, ValueError):
                continue
    return out


def _trial_windows(
    event_schedule: EventSchedule,
    event_types: tuple[str, ...],
) -> dict[str, tuple[int, int]]:
    wanted = {event_type.lower() for event_type in event_types}
    windows: dict[str, tuple[int, int]] = {}
    for window in event_schedule.windows:
        if window.trial is None or window.event_type.lower() not in wanted:
            continue
        current = windows.get(window.trial)
        if current is None:
            windows[window.trial] = (window.start_volume, window.end_volume)
        else:
            windows[window.trial] = (
                min(current[0], window.start_volume),
                max(current[1], window.end_volume),
            )
    return windows


def _z_score(value: float, reference_stats: dict | None) -> float | None:
    if reference_stats is None or not np.isfinite(value):
        return None
    return float((value - reference_stats["mean"]) / reference_stats["std"])


def _percentile_from_z(z_score: float | None) -> float | None:
    if z_score is None or not np.isfinite(z_score):
        return None
    return float(np.clip(50.0 * (1.0 + math.erf(z_score / math.sqrt(2.0))), 0.0, 100.0))


def _sort_key(value: str) -> tuple[int, str]:
    try:
        return int(value), value
    except ValueError:
        return 10**9, value
