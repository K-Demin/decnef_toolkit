from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from decnef.io.nifti import ensure_dir


@dataclass(frozen=True)
class RTReferencePaths:
    epi: Path
    mask: Path


def rt_reference_paths(trans_dir: Path) -> RTReferencePaths:
    trans_dir = Path(trans_dir)
    return RTReferencePaths(
        epi=trans_dir / "rt_ref_epi.nii",
        mask=trans_dir / "rt_ref_epi_mask.nii",
    )


def set_rt_reference_if_missing(
    epi_mean: Path,
    epi_mask_mean: Path | None,
    trans_dir: Path,
    *,
    overwrite: bool = False,
    dry_run: bool = False,
) -> RTReferencePaths:
    """Create the distorted-space realtime motion reference files."""
    paths = rt_reference_paths(Path(trans_dir) if dry_run else ensure_dir(Path(trans_dir)))
    if dry_run:
        return paths
    if overwrite or not paths.epi.exists():
        shutil.copyfile(epi_mean, paths.epi)
    if epi_mask_mean is not None and Path(epi_mask_mean).exists():
        if overwrite or not paths.mask.exists():
            shutil.copyfile(epi_mask_mean, paths.mask)
    return paths
