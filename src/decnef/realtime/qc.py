from __future__ import annotations

import csv
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np


def append_motion(motion_path: Path, motion_vec: np.ndarray) -> None:
    motion_path = Path(motion_path)
    motion_path.parent.mkdir(parents=True, exist_ok=True)
    motion = np.asarray(motion_vec, dtype=float).reshape(-1)
    with motion_path.open("a", encoding="utf-8") as f:
        f.write(" ".join(f"{value:.6f}" for value in motion) + "\n")


def append_fd(fd_path: Path, volume_idx: int, fd_value: float) -> None:
    append_csv_row(fd_path, ["volume_idx", "fd"], [volume_idx, fd_value])


def append_dvars(
    qc_path: Path,
    volume_idx: int,
    fd: float,
    dvars: float,
    dvars_z: float,
) -> None:
    append_csv_row(
        qc_path,
        ["volume_idx", "fd", "dvars", "robust_z"],
        [volume_idx, fd, dvars, dvars_z],
    )


def append_regressors(
    reg_path: Path,
    volume_idx: int,
    reg_names: list[str],
    reg_row: np.ndarray,
) -> None:
    append_csv_row(
        reg_path,
        ["volume_idx", *reg_names],
        [volume_idx, *np.asarray(reg_row, dtype=float).reshape(-1).tolist()],
    )


def append_regression_status(
    qc_path: Path,
    volume_idx: int,
    fd: float,
    dvars: float,
    dvars_z: float,
    fd_censor: int,
    dvars_censor: int,
    reg_ready: bool,
    biopac_missing: bool = False,
) -> None:
    append_csv_row(
        qc_path,
        [
            "volume_idx",
            "fd",
            "dvars",
            "dvars_z",
            "fd_censor",
            "dvars_censor",
            "reg_ready",
            "biopac_missing",
        ],
        [
            volume_idx,
            fd,
            dvars,
            dvars_z,
            fd_censor,
            dvars_censor,
            int(reg_ready),
            int(biopac_missing),
        ],
    )


def append_score(
    csv_path: Path,
    volume_idx: int,
    raw_score: float,
    original_score: float | None = None,
    reg_ready: bool | None = None,
    timestamp: float | None = None,
    event_type: str | None = None,
) -> float:
    if timestamp is None:
        timestamp = time.time()
    append_csv_row(
        csv_path,
        ["volume_idx", "timestamp", "score_raw", "score_original", "reg_ready", "event_type"],
        [
            volume_idx,
            timestamp,
            raw_score,
            original_score,
            int(reg_ready) if reg_ready is not None else "",
            event_type or "",
        ],
    )
    return timestamp


def append_score_z(
    csv_path: Path,
    volume_idx: int,
    timestamp: float,
    raw_score: float,
    z_score: float,
    ref_stats: dict,
    reg_ready: bool | None = None,
    event_type: str | None = None,
) -> None:
    append_csv_row(
        csv_path,
        [
            "volume_idx",
            "timestamp",
            "score_raw",
            "score_z",
            "ref_run",
            "ref_mean",
            "ref_std",
            "ref_n",
            "ref_used_reg_ready",
            "reg_ready",
            "event_type",
        ],
        [
            volume_idx,
            timestamp,
            raw_score,
            z_score,
            ref_stats["run"],
            ref_stats["mean"],
            ref_stats["std"],
            ref_stats["n"],
            int(ref_stats.get("used_reg_ready", False)),
            int(reg_ready) if reg_ready is not None else "",
            event_type or "",
        ],
    )


def append_csv_row(path: Path, header: list[str], row: list[object]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    exists = path.exists()
    with path.open("a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if not exists:
            writer.writerow(header)
        writer.writerow(row)


def framewise_displacement(
    motion_vec: np.ndarray,
    previous_motion: np.ndarray | None = None,
    *,
    radius_mm: float = 50.0,
) -> tuple[float, np.ndarray]:
    motion = np.asarray(motion_vec, dtype=float).reshape(6)
    if previous_motion is None:
        delta = np.zeros_like(motion)
    else:
        delta = motion - np.asarray(previous_motion, dtype=float).reshape(6)

    trans = delta[:3]
    rot_rad = delta[3:] * np.pi / 180.0
    disp_rot = radius_mm * rot_rad
    fd = float(np.sum(np.abs(np.concatenate([trans, disp_rot]))))
    return fd, delta


def compute_dvars(
    previous_volume: np.ndarray,
    current_volume: np.ndarray,
    mask: np.ndarray | None = None,
) -> float:
    diff = np.asarray(current_volume, dtype=np.float32) - np.asarray(
        previous_volume,
        dtype=np.float32,
    )
    if mask is not None:
        diff = diff[np.asarray(mask).astype(bool)]
    if diff.size == 0:
        return float("nan")
    return float(np.sqrt(np.mean(diff * diff)))


def robust_z(value: float, history: list[float], *, min_history: int = 5) -> float:
    if len(history) < min_history:
        return float("nan")
    clean_history = np.asarray([x for x in history if np.isfinite(x)], dtype=float)
    if clean_history.size < min_history:
        return float("nan")
    median = float(np.median(clean_history))
    mad = float(np.median(np.abs(clean_history - median)))
    if mad < 1e-8:
        return float("nan")
    return float((value - median) / (1.4826 * mad))


@dataclass
class RealtimeQcState:
    motion_path: Path
    fd_path: Path
    dvars_path: Path
    regression_status_path: Path
    skip_first_trs: int = 0
    radius_mm: float = 50.0
    enable_fd_censor: bool = False
    fd_threshold: float = 0.3
    enable_dvars_censor: bool = False
    dvars_threshold: float = 3.0
    dvars_warmup: int = 20
    censor_plus1: bool = True
    previous_motion: np.ndarray | None = None
    previous_volume_for_dvars: np.ndarray | None = None
    dvars_history: list[float] = field(default_factory=list)
    censor_next_fd: bool = False
    censor_next_dvars: bool = False
    last_dvars: float = float("nan")
    last_dvars_z: float = float("nan")

    def update(
        self,
        *,
        volume_idx: int,
        motion_vec: np.ndarray,
        mc_data: np.ndarray,
        dvars_mask: np.ndarray | None = None,
    ) -> tuple[float, int, int]:
        append_motion(self.motion_path, motion_vec)
        fd_value, _ = framewise_displacement(
            motion_vec,
            self.previous_motion,
            radius_mm=self.radius_mm,
        )
        self.previous_motion = np.asarray(motion_vec, dtype=float).reshape(6).copy()
        fd_to_save = float("nan") if volume_idx <= self.skip_first_trs else fd_value
        append_fd(self.fd_path, volume_idx, fd_to_save)

        fd_censor = self._fd_censor(fd_to_save, fd_value)
        dvars_censor = self._dvars_censor(volume_idx, fd_to_save, mc_data, dvars_mask)
        self.previous_volume_for_dvars = np.asarray(mc_data, dtype=np.float32).copy()
        return fd_to_save, fd_censor, dvars_censor

    def _fd_censor(self, fd_to_save: float, fd_value: float) -> int:
        if not self.enable_fd_censor:
            return 0
        censor = 0
        hit = np.isfinite(fd_to_save) and fd_value > self.fd_threshold
        if self.censor_next_fd:
            censor = 1
            self.censor_next_fd = False
        if hit:
            censor = 1
            if self.censor_plus1:
                self.censor_next_fd = True
        return censor

    def _dvars_censor(
        self,
        volume_idx: int,
        fd_to_save: float,
        mc_data: np.ndarray,
        dvars_mask: np.ndarray | None,
    ) -> int:
        if not self.enable_dvars_censor or dvars_mask is None:
            self.last_dvars = float("nan")
            self.last_dvars_z = float("nan")
            return 0

        if self.previous_volume_for_dvars is None:
            self.dvars_history.append(0.0)
            self.last_dvars = float("nan")
            self.last_dvars_z = float("nan")
            return 0

        value = compute_dvars(self.previous_volume_for_dvars, mc_data, dvars_mask)
        z_value = robust_z(value, self.dvars_history)
        self.dvars_history.append(value)
        append_dvars(self.dvars_path, volume_idx, fd_to_save, value, z_value)
        self.last_dvars = value
        self.last_dvars_z = z_value

        censor = 0
        enough = len(self.dvars_history) >= self.dvars_warmup
        hit = enough and np.isfinite(z_value) and z_value > self.dvars_threshold
        if self.censor_next_dvars:
            censor = 1
            self.censor_next_dvars = False
        if hit:
            censor = 1
            if self.censor_plus1:
                self.censor_next_dvars = True
        return censor
