from __future__ import annotations

import shlex
from dataclasses import dataclass
from pathlib import Path

from decnef.external import run_command
from decnef.io.nifti import ensure_dir


@dataclass(frozen=True)
class EPIToT1Products:
    warped: Path
    inverse_warped: Path
    composite: Path
    inverse_composite: Path


def register_epi_to_t1(
    *,
    epi_mean: Path,
    epi_mask_mean: Path,
    t1_n4: Path,
    t1_mask: Path,
    trans_dir: Path,
    dry_run: bool = False,
    force: bool = False,
) -> EPIToT1Products:
    trans_dir = Path(trans_dir) if dry_run else ensure_dir(Path(trans_dir))
    products = epi_to_t1_products(trans_dir)
    if not force and products.warped.exists() and products.inverse_warped.exists():
        if products.composite.exists():
            return products

    out_prefix = trans_dir / "epi2t1_"
    command = _ants_registration_command(
        out_prefix=out_prefix,
        warped=products.warped,
        inverse_warped=products.inverse_warped,
        epi_mean=Path(epi_mean),
        epi_mask_mean=Path(epi_mask_mean),
        t1_n4=Path(t1_n4),
        t1_mask=Path(t1_mask),
    )
    run_command(["bash", "-lc", command], dry_run=dry_run)
    run_command(["fslcpgeom", str(t1_n4), str(products.warped)], dry_run=dry_run)
    run_command(["fslcpgeom", str(t1_n4), str(products.inverse_warped)], dry_run=dry_run)
    return products


def epi_to_t1_products(trans_dir: Path) -> EPIToT1Products:
    trans_dir = Path(trans_dir)
    return EPIToT1Products(
        warped=trans_dir / "epi2t1_Warped.nii",
        inverse_warped=trans_dir / "epi2t1_InverseWarped.nii",
        composite=trans_dir / "epi2t1_Composite.h5",
        inverse_composite=trans_dir / "epi2t1_InverseComposite.h5",
    )


def _ants_registration_command(
    *,
    out_prefix: Path,
    warped: Path,
    inverse_warped: Path,
    epi_mean: Path,
    epi_mask_mean: Path,
    t1_n4: Path,
    t1_mask: Path,
) -> str:
    q = shlex.quote
    return (
        "export ANTS_USE_GPU=1; "
        "export ITK_GLOBAL_DEFAULT_NUMBER_OF_THREADS=$(nproc); "
        "export OMP_NUM_THREADS=$(nproc); "
        "antsRegistration "
        "--dimensionality 3 --float 1 --verbose 1 "
        f"--output [{q(str(out_prefix))},{q(str(warped))},{q(str(inverse_warped))}] "
        "--interpolation Linear "
        "--winsorize-image-intensities [0.005,0.995] "
        "--use-histogram-matching 0 "
        "--write-composite-transform 1 "
        f"--initial-moving-transform [{q(str(epi_mean))},{q(str(t1_n4))},1] "
        f"--masks [{q(str(epi_mask_mean))},{q(str(t1_mask))}] "
        "--transform Affine[0.1] "
        f"--metric MI[{q(str(t1_n4))},{q(str(epi_mean))},1,32,Regular,0.2] "
        "--convergence [1000x500x250x100,1e-7,15] "
        "--shrink-factors 8x4x2x1 "
        "--smoothing-sigmas 3x2x1x0vox "
        "--transform SyN[0.1,1,0] "
        f"--metric MI[{q(str(t1_n4))},{q(str(epi_mean))},1,32,Regular,0.2] "
        "--convergence [100x70x50x20,1e-7,15] "
        "--shrink-factors 6x4x2x1 "
        "--smoothing-sigmas 3x2x1x0vox"
    )
