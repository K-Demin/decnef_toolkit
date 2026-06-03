from __future__ import annotations

import shlex
from dataclasses import dataclass
from pathlib import Path

from decnef.config import DecnefConfig
from decnef.external import run_command


@dataclass(frozen=True)
class AnalysisTransformResult:
    path: Path
    analysis_space: str
    transformed: bool


def apply_analysis_transform(
    *,
    cfg: DecnefConfig,
    input_nii: Path,
    output_nii: Path,
    analysis_space: str | None = None,
    reference_nii: Path | None = None,
    original_input_nii: Path | None = None,
    original_output_nii: Path | None = None,
    dry_run: bool = False,
) -> AnalysisTransformResult:
    space = (analysis_space or cfg.preproc.analysis_space).lower()
    if space == "epi":
        return AnalysisTransformResult(
            path=Path(input_nii),
            analysis_space=space,
            transformed=False,
        )

    reference = Path(reference_nii or cfg.paths.decoder)
    if space == "t1":
        _apply_epi_to_t1(cfg, input_nii, output_nii, reference, dry_run=dry_run)
        if original_input_nii is not None and original_output_nii is not None:
            _apply_epi_to_t1(
                cfg,
                original_input_nii,
                original_output_nii,
                reference,
                dry_run=dry_run,
            )
        return AnalysisTransformResult(
            path=Path(output_nii),
            analysis_space=space,
            transformed=True,
        )

    if space == "mni":
        _apply_epi_to_mni(cfg, input_nii, output_nii, reference, dry_run=dry_run)
        if original_input_nii is not None and original_output_nii is not None:
            _apply_epi_to_mni(
                cfg,
                original_input_nii,
                original_output_nii,
                reference,
                dry_run=dry_run,
            )
        return AnalysisTransformResult(
            path=Path(output_nii),
            analysis_space=space,
            transformed=True,
        )

    raise ValueError(f"Unsupported analysis_space={space!r}")


def _apply_epi_to_t1(
    cfg: DecnefConfig,
    input_nii: Path,
    output_nii: Path,
    reference_nii: Path,
    *,
    dry_run: bool,
) -> None:
    epi2t1 = cfg.trans_dir / "epi2t1_Composite.h5"
    if not dry_run:
        _require_existing(reference_nii, "T1/decoder reference")
        _require_existing(epi2t1, "EPI-to-T1 transform")
    Path(output_nii).parent.mkdir(parents=True, exist_ok=True)
    _run_ants_apply(
        input_nii=input_nii,
        reference_nii=reference_nii,
        output_nii=output_nii,
        transforms=[epi2t1],
        dry_run=dry_run,
    )


def _apply_epi_to_mni(
    cfg: DecnefConfig,
    input_nii: Path,
    output_nii: Path,
    reference_nii: Path,
    *,
    dry_run: bool,
) -> None:
    epi2t1 = cfg.trans_dir / "epi2t1_Composite.h5"
    t1_to_mni = cfg.subject_session_dir / "anat" / "warp_T1_to_MNI_synth.nii"
    if not dry_run:
        _require_existing(reference_nii, "MNI/decoder reference")
        _require_existing(epi2t1, "EPI-to-T1 transform")
        _require_existing(t1_to_mni, "T1-to-MNI transform")
    Path(output_nii).parent.mkdir(parents=True, exist_ok=True)
    _run_ants_apply(
        input_nii=input_nii,
        reference_nii=reference_nii,
        output_nii=output_nii,
        transforms=[t1_to_mni, epi2t1],
        dry_run=dry_run,
    )


def _run_ants_apply(
    *,
    input_nii: Path,
    reference_nii: Path,
    output_nii: Path,
    transforms: list[Path],
    dry_run: bool,
) -> None:
    transform_args = " ".join(f"-t {shlex.quote(str(transform))}" for transform in transforms)
    command = (
        "antsApplyTransforms -d 3 "
        f"-i {shlex.quote(str(input_nii))} "
        f"-r {shlex.quote(str(reference_nii))} "
        f"-o {shlex.quote(str(output_nii))} "
        f"{transform_args} -n Linear --float 1"
    )
    run_command(["bash", "-lc", command], dry_run=dry_run)


def _require_existing(path: Path, label: str) -> None:
    if not Path(path).exists():
        raise FileNotFoundError(f"Missing {label}: {path}")
