from __future__ import annotations

import shlex
from dataclasses import dataclass
from pathlib import Path

from decnef.external import run_command
from decnef.io.nifti import ensure_dir


WM_LABELS: tuple[str, ...] = ("2", "41")
VENT_LABELS: tuple[str, ...] = ("4", "43", "5", "44", "14", "15")


@dataclass(frozen=True)
class NuisanceMaskProducts:
    gs_mask: Path
    slice_slab: Path
    wm_t1: Path
    vent_t1: Path
    wm_epi: Path
    vent_epi: Path


def prepare_nuisance_masks(
    *,
    anat_dir: Path,
    trans_dir: Path,
    subject_id: str,
    dry_run: bool = False,
    force: bool = False,
) -> NuisanceMaskProducts:
    trans_dir = Path(trans_dir) if dry_run else ensure_dir(Path(trans_dir))
    products = nuisance_mask_products(anat_dir, trans_dir)
    aseg = (
        Path(anat_dir)
        / "fastsurfer"
        / subject_id
        / "mri"
        / "aparc.DKTatlas+aseg.deep.mgz"
    )
    inv_comp = trans_dir / "epi2t1_InverseComposite.h5"
    epi_ref = trans_dir / "epi_unwarped_mean.nii"

    if not dry_run:
        _require(products.gs_mask, "unwarped EPI mask")
        _require(epi_ref, "unwarped EPI reference")
        _require(inv_comp, "EPI-to-T1 inverse composite")
        _require(aseg, "FastSurfer aparc/aseg")

    fsl_env = {"FSLOUTPUTTYPE": "NIFTI"}
    if force or not products.slice_slab.exists():
        run_command(
            ["fslmaths", str(products.gs_mask), "-Tmax", str(products.slice_slab)],
            env=fsl_env,
            dry_run=dry_run,
        )

    _binarize_t1_mask(aseg, products.wm_t1, WM_LABELS, dry_run=dry_run, force=force)
    _binarize_t1_mask(aseg, products.vent_t1, VENT_LABELS, dry_run=dry_run, force=force)
    _apply_t1_mask_to_epi(
        products.wm_t1,
        products.wm_epi,
        epi_ref,
        products.gs_mask,
        inv_comp,
        products.slice_slab,
        dry_run=dry_run,
        force=force,
    )
    _apply_t1_mask_to_epi(
        products.vent_t1,
        products.vent_epi,
        epi_ref,
        products.gs_mask,
        inv_comp,
        products.slice_slab,
        dry_run=dry_run,
        force=force,
    )
    if not dry_run:
        _require_same_shape(epi_ref, products.gs_mask, products.wm_epi, products.vent_epi)
    return products


def nuisance_mask_products(anat_dir: Path, trans_dir: Path) -> NuisanceMaskProducts:
    _ = anat_dir
    trans_dir = Path(trans_dir)
    return NuisanceMaskProducts(
        gs_mask=trans_dir / "epi_mask_mean.nii",
        slice_slab=trans_dir / "rt_slice_slab.nii",
        wm_t1=trans_dir / "WM_T1.nii",
        vent_t1=trans_dir / "Vent_T1.nii",
        wm_epi=trans_dir / "rt_WM_mask.nii",
        vent_epi=trans_dir / "rt_Vent_mask.nii",
    )


def _binarize_t1_mask(
    aseg: Path,
    out_mask: Path,
    labels: tuple[str, ...],
    *,
    dry_run: bool,
    force: bool,
) -> None:
    if not force and out_mask.exists():
        return
    run_command(
        ["mri_binarize", "--i", str(aseg), "--match", *labels, "--o", str(out_mask)],
        dry_run=dry_run,
    )


def _apply_t1_mask_to_epi(
    in_mask_t1: Path,
    out_mask_epi: Path,
    epi_ref: Path,
    epi_brainmask: Path,
    inv_comp: Path,
    slice_slab: Path,
    *,
    dry_run: bool,
    force: bool,
) -> None:
    fsl_env = {"FSLOUTPUTTYPE": "NIFTI"}
    if force or not out_mask_epi.exists():
        q = shlex.quote
        command = (
            "antsApplyTransforms -d 3 "
            f"-i {q(str(in_mask_t1))} "
            f"-r {q(str(epi_ref))} "
            f"-o {q(str(out_mask_epi))} "
            "-n NearestNeighbor "
            f"-t {q(str(inv_comp))} --float 1"
        )
        run_command(["bash", "-lc", command], dry_run=dry_run)
        run_command(
            ["fslmaths", str(out_mask_epi), "-thr", "0.5", "-bin", str(out_mask_epi)],
            env=fsl_env,
            dry_run=dry_run,
        )
        run_command(
            [
                "fslmaths",
                str(out_mask_epi),
                "-mul",
                str(epi_brainmask),
                str(out_mask_epi),
            ],
            env=fsl_env,
            dry_run=dry_run,
        )
    run_command(
        ["fslmaths", str(out_mask_epi), "-mul", str(slice_slab), str(out_mask_epi)],
        env=fsl_env,
        dry_run=dry_run,
    )


def _require(path: Path, label: str) -> None:
    if not Path(path).exists():
        raise FileNotFoundError(f"Missing {label}: {path}")


def _require_same_shape(reference: Path, *paths: Path) -> None:
    import nibabel as nib

    ref_shape = nib.load(str(reference)).shape[:3]
    for path in paths:
        shape = nib.load(str(path)).shape[:3]
        if shape != ref_shape:
            raise RuntimeError(
                f"Mask shape mismatch for {path.name}: {shape} vs {ref_shape}"
            )
