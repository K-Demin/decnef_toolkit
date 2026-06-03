from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from decnef.config import DecnefConfig
from decnef.io import ensure_dir


@dataclass(frozen=True)
class RealtimeRunPaths:
    run_dir: Path

    @property
    def raw_dir(self) -> Path:
        return self.run_dir / "raw"

    @property
    def mc_dir(self) -> Path:
        return self.run_dir / "mc"

    @property
    def unwarped_dir(self) -> Path:
        return self.run_dir / "unwarped"

    @property
    def reg_dir(self) -> Path:
        return self.run_dir / "reg"

    @property
    def t1_dir(self) -> Path:
        return self.run_dir / "t1"

    @property
    def mni_dir(self) -> Path:
        return self.run_dir / "mni"

    @property
    def motion_file(self) -> Path:
        return self.run_dir / "motion_rt.1D"

    @property
    def fd_file(self) -> Path:
        return self.run_dir / "fd_rt.csv"

    @property
    def dvars_file(self) -> Path:
        return self.run_dir / "dvars_rt.csv"

    @property
    def regressors_file(self) -> Path:
        return self.run_dir / "regressors_rt.csv"

    @property
    def regression_status_file(self) -> Path:
        return self.run_dir / "regression_status_rt.csv"

    @property
    def scores_file(self) -> Path:
        return self.run_dir / "scores.csv"

    @property
    def scores_z_file(self) -> Path:
        return self.run_dir / "scores_z.csv"

    @property
    def session_metadata_file(self) -> Path:
        return self.run_dir / "session_metadata.json"

    def ensure_dirs(self) -> None:
        for directory in (
            self.raw_dir,
            self.mc_dir,
            self.unwarped_dir,
            self.reg_dir,
            self.t1_dir,
            self.mni_dir,
        ):
            ensure_dir(directory)

    def raw_volume(self, volume_idx: int) -> Path:
        return self.raw_dir / f"vol_{volume_idx:05d}.nii"

    def mc_volume(self, volume_idx: int) -> Path:
        return self.mc_dir / f"vol_{volume_idx:05d}_mc.nii"

    def unwarped_volume(self, volume_idx: int) -> Path:
        return self.unwarped_dir / f"vol_{volume_idx:05d}_mc_uw.nii"

    def reg_volume(self, volume_idx: int) -> Path:
        return self.reg_dir / f"vol_{volume_idx:05d}_reg.nii"

    def t1_volume(self, volume_idx: int) -> Path:
        return self.t1_dir / f"vol_{volume_idx:05d}_t1.nii"

    def t1_original_volume(self, volume_idx: int) -> Path:
        return self.t1_dir / f"vol_{volume_idx:05d}_t1_orig.nii"

    def mni_volume(self, volume_idx: int) -> Path:
        return self.mni_dir / f"vol_{volume_idx:05d}_mni.nii"

    def mni_original_volume(self, volume_idx: int) -> Path:
        return self.mni_dir / f"vol_{volume_idx:05d}_mni_orig.nii"


def realtime_run_paths(cfg: DecnefConfig, run: str | int) -> RealtimeRunPaths:
    return RealtimeRunPaths(cfg.subject_session_dir / "func" / str(run))
