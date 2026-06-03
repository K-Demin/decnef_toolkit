from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from decnef.external import run_command
from decnef.io.nifti import ensure_dir, gunzip_if_needed


@dataclass(frozen=True)
class OfflineEPIProducts:
    epi_unwarped: Path
    epi_brain: Path
    epi_mask: Path
    epi_unwarped_mean: Path
    epi_mask_mean: Path
    trans_epi_unwarped_mean: Path
    trans_epi_mask_mean: Path


def prepare_offline_unwarped_epi(
    *,
    epi_mc: Path,
    trans_dir: Path,
    fmap_dir: Path,
    epi_phase_encoding: str,
    rt_ref_epi: Path,
    fieldmap_method: str = "pyhysco",
    dry_run: bool = False,
    force: bool = False,
    device: str | None = None,
) -> OfflineEPIProducts:
    epi_mc = Path(epi_mc)
    run_dir = epi_mc.parent
    trans_dir = Path(trans_dir) if dry_run else ensure_dir(Path(trans_dir))
    products = offline_epi_products(run_dir, trans_dir)

    if force or not products.epi_unwarped.exists():
        from decnef.realtime.fieldmap import apply_fieldmap_file

        apply_fieldmap_file(
            method=fieldmap_method,
            epi_path=epi_mc,
            out_path=products.epi_unwarped,
            fmap_dir=fmap_dir,
            epi_phase_encoding=epi_phase_encoding,
            rt_ref_epi=rt_ref_epi,
            device=device,
            dry_run=dry_run,
        )

    if force or not (products.epi_brain.exists() and products.epi_mask.exists()):
        run_command(
            [
                "mri_synthstrip",
                "-i",
                str(products.epi_unwarped),
                "-o",
                str(products.epi_brain),
                "-m",
                str(products.epi_mask),
            ],
            dry_run=dry_run,
        )

    if force or not products.epi_unwarped_mean.exists():
        run_command(
            ["fslmaths", str(products.epi_unwarped), "-Tmean", str(products.epi_unwarped_mean)],
            dry_run=dry_run,
        )
    if force or not products.epi_mask_mean.exists():
        run_command(
            ["fslmaths", str(products.epi_mask), "-Tmean", str(products.epi_mask_mean)],
            dry_run=dry_run,
        )

    _copy_unwarped_references(products, dry_run=dry_run, force=force)
    return products


def offline_epi_products(run_dir: Path, trans_dir: Path) -> OfflineEPIProducts:
    run_dir = Path(run_dir)
    trans_dir = Path(trans_dir)
    return OfflineEPIProducts(
        epi_unwarped=run_dir / "epi_unwarped.nii",
        epi_brain=run_dir / "epi_brain.nii",
        epi_mask=run_dir / "epi_mask.nii",
        epi_unwarped_mean=run_dir / "epi_unwarped_mean.nii.gz",
        epi_mask_mean=run_dir / "epi_mask_mean.nii",
        trans_epi_unwarped_mean=trans_dir / "epi_unwarped_mean.nii",
        trans_epi_mask_mean=trans_dir / "epi_mask_mean.nii",
    )


def _copy_unwarped_references(
    products: OfflineEPIProducts,
    *,
    dry_run: bool,
    force: bool,
) -> None:
    if dry_run:
        return
    products.trans_epi_unwarped_mean.parent.mkdir(parents=True, exist_ok=True)
    if force or not products.trans_epi_unwarped_mean.exists():
        uncompressed_mean = gunzip_if_needed(products.epi_unwarped_mean)
        shutil.copyfile(uncompressed_mean, products.trans_epi_unwarped_mean)
    if force or not products.trans_epi_mask_mean.exists():
        shutil.copyfile(products.epi_mask_mean, products.trans_epi_mask_mean)
