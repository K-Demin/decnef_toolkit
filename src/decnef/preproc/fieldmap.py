from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

from decnef.external.runner import run_command
from decnef.io.nifti import (
    ensure_dir,
    gunzip_if_needed,
    is_current_grid_output,
    prefer_uncompressed_nifti,
    require_same_grid,
)


@dataclass(frozen=True)
class FieldmapProducts:
    ap_mc: Path
    pa_mc: Path
    ap_mean: Path
    pa_mean: Path
    pyhysco_fieldmap: Path | None = None


def pyhysco_phase_encoding_direction(epi_phase_encoding: str) -> int:
    return 1 if str(epi_phase_encoding).upper() == "AP" else 2


def pyhysco_polarity(epi_phase_encoding: str) -> int:
    return 1 if str(epi_phase_encoding).upper() == "AP" else -1


def motion_correct_fieldmaps_to_reference(
    *,
    ap: Path,
    pa: Path,
    epi_ref: Path,
    fmap_dir: Path,
    force: bool = False,
    dry_run: bool = False,
) -> FieldmapProducts:
    """
    Motion-correct AP/PA fieldmap series to the same distorted EPI reference
    used by realtime motion correction.

    Keeps the DecNef-compatible filenames:
    fmap/AP_mc.nii.gz, fmap/PA_mc.nii.gz, fmap/AP_mean.nii, fmap/PA_mean.nii.
    """
    fmap_dir = Path(fmap_dir) if dry_run else ensure_dir(Path(fmap_dir))
    ap = Path(ap)
    pa = Path(pa)
    epi_ref = Path(epi_ref)
    ap_mc = fmap_dir / "AP_mc.nii.gz"
    pa_mc = fmap_dir / "PA_mc.nii.gz"
    ap_mean_gz = fmap_dir / "AP_mean.nii.gz"
    pa_mean_gz = fmap_dir / "PA_mean.nii.gz"
    fsl_env = {"FSLOUTPUTTYPE": "NIFTI_GZ"}

    for src, dst in ((ap, ap_mc), (pa, pa_mc)):
        if not force and is_current_grid_output(dst, epi_ref, [src, epi_ref]):
            continue
        run_command(
            ["mcflirt", "-in", str(src), "-out", str(dst), "-reffile", str(epi_ref)],
            env=fsl_env,
            dry_run=dry_run,
        )
        if not dry_run:
            require_same_grid(dst, epi_ref, f"{dst.name}")

    for src, dst in ((ap_mc, ap_mean_gz), (pa_mc, pa_mean_gz)):
        if not force and is_current_grid_output(dst, epi_ref, [src, epi_ref]):
            continue
        run_command(["fslmaths", str(src), "-Tmean", str(dst)], env=fsl_env, dry_run=dry_run)
        if not dry_run:
            require_same_grid(dst, epi_ref, f"{dst.name}")

    if dry_run:
        ap_mean = ap_mean_gz.with_suffix("")
        pa_mean = pa_mean_gz.with_suffix("")
    else:
        ap_mean = gunzip_if_needed(ap_mean_gz)
        pa_mean = gunzip_if_needed(pa_mean_gz)
        require_same_grid(ap_mean, epi_ref, ap_mean.name)
        require_same_grid(pa_mean, epi_ref, pa_mean.name)

    return FieldmapProducts(ap_mc=ap_mc, pa_mc=pa_mc, ap_mean=ap_mean, pa_mean=pa_mean)


def _pyhysco_script(pyhysco_src: Path | None, *, require_exists: bool = True) -> tuple[Path, Path]:
    if pyhysco_src is None:
        env_src = os.environ.get("DECNEF_PYHYSCO_SRC")
        if env_src:
            pyhysco_src = Path(env_src)
    if pyhysco_src is None:
        raise ValueError(
            "PyHySCO source path is required. Set paths.pyhysco_src in config or "
            "DECNEF_PYHYSCO_SRC in the environment."
        )
    pyhysco_src = Path(pyhysco_src)
    script = pyhysco_src / "scripts" / "pyhysco.py"
    if require_exists and not script.exists():
        raise FileNotFoundError(f"PyHySCO script not found: {script}")
    return pyhysco_src, script


def run_pyhysco_fieldmap(
    *,
    ap_mean: Path,
    pa_mean: Path,
    fmap_dir: Path,
    epi_phase_encoding: str,
    pyhysco_src: Path | None = None,
    output_stem: str = "pyhysco_epi",
    force: bool = False,
    dry_run: bool = False,
) -> Path:
    fmap_dir = Path(fmap_dir) if dry_run else ensure_dir(Path(fmap_dir))
    ap_mean = Path(ap_mean)
    pa_mean = Path(pa_mean)
    field = fmap_dir / f"{output_stem}-EstFieldMap.nii"
    field_gz = fmap_dir / f"{output_stem}-EstFieldMap.nii.gz"

    if not force and is_current_grid_output(field, ap_mean, [ap_mean, pa_mean]):
        return field

    src_dir, script = _pyhysco_script(pyhysco_src, require_exists=not dry_run)
    if not dry_run:
        for stale in (field, field_gz):
            if stale.exists():
                stale.unlink()

    command = [
        "bash",
        "-lc",
        (
            f'export PYTHONPATH="{src_dir}:$PYTHONPATH"; '
            f'"{sys.executable}" "{script}" "{ap_mean}" "{pa_mean}" '
            f"{pyhysco_phase_encoding_direction(epi_phase_encoding)} "
            f'--output_dir "{fmap_dir / output_stem}" --max_iter 50 --correction jac'
        ),
    ]
    run_command(command, dry_run=dry_run)

    if dry_run:
        return field
    if not field.exists() and not field_gz.exists():
        raise FileNotFoundError(f"Expected PyHySCO fieldmap not found: {field_gz}")
    if field_gz.exists():
        field = gunzip_if_needed(field_gz)
    require_same_grid(field, ap_mean, field.name)
    return field


def prepare_pyhysco_fieldmap(
    *,
    ap: Path,
    pa: Path,
    epi_ref: Path,
    fmap_dir: Path,
    epi_phase_encoding: str,
    pyhysco_src: Path | None = None,
    force: bool = False,
    dry_run: bool = False,
) -> FieldmapProducts:
    products = motion_correct_fieldmaps_to_reference(
        ap=ap,
        pa=pa,
        epi_ref=epi_ref,
        fmap_dir=fmap_dir,
        force=force,
        dry_run=dry_run,
    )
    field = run_pyhysco_fieldmap(
        ap_mean=products.ap_mean,
        pa_mean=products.pa_mean,
        fmap_dir=fmap_dir,
        epi_phase_encoding=epi_phase_encoding,
        pyhysco_src=pyhysco_src,
        force=force,
        dry_run=dry_run,
    )
    return FieldmapProducts(
        ap_mc=products.ap_mc,
        pa_mc=products.pa_mc,
        ap_mean=products.ap_mean,
        pa_mean=products.pa_mean,
        pyhysco_fieldmap=field,
    )


def resolve_pyhysco_fieldmap(fmap_dir: Path) -> Path:
    fmap_dir = Path(fmap_dir)
    aligned = prefer_uncompressed_nifti(fmap_dir / "pyhysco_epi-EstFieldMap.nii")
    if aligned.exists():
        return aligned
    return prefer_uncompressed_nifti(fmap_dir / "pyhysco-EstFieldMap.nii")
