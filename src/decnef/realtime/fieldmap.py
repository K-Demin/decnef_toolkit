from __future__ import annotations

import shlex
from dataclasses import dataclass
from pathlib import Path

from decnef.external.runner import run_command
from decnef.io.nifti import prefer_uncompressed_nifti
from decnef.preproc.fieldmap import pyhysco_phase_encoding_direction, pyhysco_polarity
from decnef.realtime.pyhysco_apply import apply_pyhysco_fieldmap


@dataclass(frozen=True)
class AntsUnwarpInputs:
    warp: Path
    affine: Path
    reference: Path


def resolve_pyhysco_fieldmap(fmap_dir: Path) -> Path:
    fmap_dir = Path(fmap_dir)
    aligned = prefer_uncompressed_nifti(fmap_dir / "pyhysco_epi-EstFieldMap.nii")
    if aligned.exists():
        return aligned
    return prefer_uncompressed_nifti(fmap_dir / "pyhysco-EstFieldMap.nii")


def resolve_ants_unwarp_inputs(
    fmap_dir: Path,
    epi_phase_encoding: str,
    rt_ref_epi: Path,
) -> AntsUnwarpInputs:
    fmap_dir = Path(fmap_dir)
    if str(epi_phase_encoding).upper() == "AP":
        aligned_warp = prefer_uncompressed_nifti(fmap_dir / "AP2PA_epi_1Warp.nii")
        legacy_warp = prefer_uncompressed_nifti(fmap_dir / "AP2PA_1Warp.nii")
        legacy_ref = prefer_uncompressed_nifti(fmap_dir / "AP_mean.nii")
    else:
        aligned_warp = prefer_uncompressed_nifti(fmap_dir / "AP2PA_epi_1InverseWarp.nii")
        legacy_warp = prefer_uncompressed_nifti(fmap_dir / "AP2PA_1InverseWarp.nii")
        legacy_ref = prefer_uncompressed_nifti(fmap_dir / "PA_mean.nii")

    aligned_affine = fmap_dir / "AP2PA_epi_0GenericAffine.mat"
    if aligned_warp.exists() and aligned_affine.exists():
        return AntsUnwarpInputs(aligned_warp, aligned_affine, Path(rt_ref_epi))

    return AntsUnwarpInputs(legacy_warp, fmap_dir / "AP2PA_0GenericAffine.mat", legacy_ref)


def apply_fieldmap_file(
    *,
    method: str,
    epi_path: Path,
    out_path: Path,
    fmap_dir: Path,
    epi_phase_encoding: str,
    rt_ref_epi: Path,
    device: str | None = None,
    dry_run: bool = False,
) -> Path:
    method = str(method).lower()
    if method == "pyhysco":
        fieldmap = resolve_pyhysco_fieldmap(fmap_dir)
        if dry_run:
            return Path(out_path)
        if not fieldmap.exists():
            raise FileNotFoundError(f"Missing PyHySCO fieldmap: {fieldmap}")
        return apply_pyhysco_fieldmap(
            epi_path=epi_path,
            fieldmap_path=fieldmap,
            out_path=out_path,
            phase_encoding_direction=pyhysco_phase_encoding_direction(epi_phase_encoding),
            polarity=pyhysco_polarity(epi_phase_encoding),
            device=device,
        )

    if method == "ants":
        inputs = resolve_ants_unwarp_inputs(fmap_dir, epi_phase_encoding, rt_ref_epi)
        if not dry_run and (not inputs.warp.exists() or not inputs.affine.exists()):
            raise FileNotFoundError(
                f"Missing ANTs fieldmap transform: {inputs.warp}, {inputs.affine}"
            )
        command = [
            "bash",
            "-lc",
            (
                "antsApplyTransforms -d 3 -e 3 "
                f"-i {shlex.quote(str(epi_path))} "
                f"-r {shlex.quote(str(inputs.reference))} "
                f"-o {shlex.quote(str(out_path))} "
                f"-t {shlex.quote(str(inputs.warp))} "
                f"-t {shlex.quote(str(inputs.affine))} --float 1"
            ),
        ]
        run_command(command, dry_run=dry_run)
        return Path(out_path)

    raise ValueError(f"Unknown fieldmap method: {method}")
