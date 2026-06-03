from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from decnef.config import ConfigError, DecnefConfig
from decnef.pipeline_steps import PipelineStep
from decnef.preproc.anatomy import AnatomyProducts, prepare_anatomy
from decnef.preproc.decoder_space import (
    DecoderSpaceProducts,
    prepare_decoder_space_outputs,
)
from decnef.preproc.epi import OfflineEPIProducts, prepare_offline_unwarped_epi
from decnef.preproc.fieldmap import FieldmapProducts, prepare_pyhysco_fieldmap
from decnef.preproc.motion import (
    OfflineMotionProducts,
    motion_correct_epi_subset_and_make_reference,
)
from decnef.preproc.nuisance_masks import NuisanceMaskProducts, prepare_nuisance_masks
from decnef.preproc.registration import EPIToT1Products, register_epi_to_t1


@dataclass(frozen=True)
class PreprocExecutionProducts:
    anatomy: AnatomyProducts | None = None
    offline_motion: OfflineMotionProducts | None = None
    fieldmap: FieldmapProducts | None = None
    offline_epi: OfflineEPIProducts | None = None
    epi_to_t1: EPIToT1Products | None = None
    nuisance_masks: NuisanceMaskProducts | None = None
    decoder_space: DecoderSpaceProducts | None = None


def build_preproc_plan(cfg: DecnefConfig) -> list[PipelineStep]:
    """Return the offline preprocessing plan for this experiment config."""
    steps = [
        PipelineStep(
            "DICOM conversion",
            "dcm2niix",
            "Convert anatomical, AP/PA, and EPI DICOMs into NIfTI files.",
            outputs=("T1.nii.gz", "AP.nii.gz", "PA.nii.gz", "epi_4d.nii"),
        ),
        PipelineStep(
            "Anatomical preprocessing / masks",
            "FastSurfer, FreeSurfer, N4",
            "Prepare T1-derived masks and anatomical references.",
            inputs=("T1.nii.gz",),
            outputs=("T1_N4.nii", "brain masks", "segmentation outputs"),
        ),
        PipelineStep(
            "T1-to-MNI registration",
            "SynthMorph",
            "Create optional T1-to-MNI transform for MNI-space realtime scoring.",
            inputs=("T1_N4.nii",),
            outputs=("warp_T1_to_MNI_synth.nii.gz",),
        ),
        PipelineStep(
            "Offline EPI motion correction",
            "altered RTPSpy / AFNI-style volreg",
            "Motion-correct EPI volumes and create the distorted realtime motion reference.",
            inputs=("epi_4d.nii",),
            outputs=("epi_mc.nii", "motion.1D", "func/trans/rt_ref_epi.nii"),
        ),
        PipelineStep(
            "AP/PA motion correction to RT EPI reference",
            "FSL MCFLIRT",
            "Motion-correct AP and PA fieldmap series to func/trans/rt_ref_epi.nii.",
            inputs=("AP.nii.gz", "PA.nii.gz", "func/trans/rt_ref_epi.nii"),
            outputs=("fmap/AP_mc.nii.gz", "fmap/PA_mc.nii.gz"),
        ),
        PipelineStep(
            "AP/PA averaging",
            "FSL fslmaths",
            "Average motion-corrected AP/PA series before fieldmap estimation.",
            inputs=("fmap/AP_mc.nii.gz", "fmap/PA_mc.nii.gz"),
            outputs=("fmap/AP_mean.nii", "fmap/PA_mean.nii"),
        ),
        PipelineStep(
            "PyHySCO fieldmap construction",
            "PyHySCO",
            "Build AP/PA fieldmap on the same distorted EPI reference grid, akin to TOPUP.",
            inputs=("fmap/AP_mean.nii", "fmap/PA_mean.nii"),
            outputs=("fmap/pyhysco_epi-EstFieldMap.nii",),
        ),
        PipelineStep(
            "Offline fieldmap application",
            "altered PyHySCO apply script",
            "Apply fieldmap to offline motion-corrected EPI.",
            inputs=("epi_mc.nii", "fmap/pyhysco_epi-EstFieldMap.nii"),
            outputs=("epi_unwarped.nii", "epi_unwarped_mean.nii.gz"),
        ),
        PipelineStep(
            "EPI-to-T1 registration",
            "ANTs",
            "Register unwarped EPI mean to T1 for realtime spatial transforms.",
            inputs=("epi_unwarped_mean.nii.gz", "T1_N4.nii"),
            outputs=("epi2t1_Composite.h5",),
        ),
        PipelineStep(
            "Realtime-ready masks and decoder files",
            "nibabel, nilearn, FSL/FreeSurfer helpers",
            "Prepare masks and references used by nuisance regression and decoder scoring.",
            outputs=("epi_mask_mean.nii", "rt_WM_mask.nii", "ROI_DECODER.txt"),
        ),
    ]
    if not cfg.preproc.use_mni and cfg.preproc.analysis_space != "mni":
        return [step for step in steps if step.name != "T1-to-MNI registration"]
    return steps


def execute_preproc(
    cfg: DecnefConfig,
    *,
    dry_run: bool = False,
    force: bool = False,
) -> PreprocExecutionProducts:
    anatomy = None
    if cfg.paths.t1 is not None:
        anatomy = prepare_anatomy(
            t1=cfg.paths.t1,
            anat_dir=cfg.subject_session_dir / "anat",
            subject_id=cfg.subject,
            mni_template=_mni_template_for_preproc(cfg),
            dry_run=dry_run,
            force=force,
        )

    offline_motion = None
    if cfg.paths.epi is not None:
        offline_motion = motion_correct_epi_subset_and_make_reference(
            epi_4d=cfg.paths.epi,
            trans_dir=cfg.trans_dir,
            dry_run=dry_run,
            force=force,
        )
    elif not dry_run and not Path(cfg.rt_ref_epi).exists():
        raise ConfigError(
            "preproc execution needs paths.epi unless func/trans/rt_ref_epi.nii already exists"
        )

    fieldmap = None
    if cfg.preproc.fieldmap_method == "pyhysco":
        if cfg.paths.ap is None or cfg.paths.pa is None:
            raise ConfigError("paths.ap and paths.pa are required for PyHySCO fieldmap prep")
        fieldmap = prepare_pyhysco_fieldmap(
            ap=cfg.paths.ap,
            pa=cfg.paths.pa,
            epi_ref=cfg.rt_ref_epi,
            fmap_dir=cfg.fmap_dir,
            epi_phase_encoding=cfg.scanner.epi_phase_encoding,
            pyhysco_src=cfg.paths.pyhysco_src,
            dry_run=dry_run,
            force=force,
        )

    offline_epi = None
    if offline_motion is not None and fieldmap is not None:
        offline_epi = prepare_offline_unwarped_epi(
            epi_mc=offline_motion.epi_mc,
            trans_dir=cfg.trans_dir,
            fmap_dir=cfg.fmap_dir,
            epi_phase_encoding=cfg.scanner.epi_phase_encoding,
            rt_ref_epi=cfg.rt_ref_epi,
            fieldmap_method=cfg.preproc.fieldmap_method,
            dry_run=dry_run,
            force=force,
        )

    epi_to_t1 = None
    if anatomy is not None and offline_epi is not None:
        epi_to_t1 = register_epi_to_t1(
            epi_mean=offline_epi.epi_unwarped_mean,
            epi_mask_mean=offline_epi.epi_mask_mean,
            t1_n4=anatomy.t1_n4,
            t1_mask=anatomy.t1_combined_mask,
            trans_dir=cfg.trans_dir,
            dry_run=dry_run,
            force=force,
        )

    nuisance_masks = None
    if anatomy is not None and epi_to_t1 is not None:
        nuisance_masks = prepare_nuisance_masks(
            anat_dir=cfg.subject_session_dir / "anat",
            trans_dir=cfg.trans_dir,
            subject_id=cfg.subject,
            dry_run=dry_run,
            force=force,
        )

    decoder_space = None
    if anatomy is not None and offline_epi is not None and _wants_mni_helpers(cfg):
        decoder_space = prepare_decoder_space_outputs(
            epi_mean=offline_epi.epi_unwarped_mean,
            run_dir=offline_epi.epi_unwarped.parent,
            trans_dir=cfg.trans_dir,
            anat_dir=cfg.subject_session_dir / "anat",
            decoder_template=cfg.paths.decoder,
            dry_run=dry_run,
            force=force,
        )

    return PreprocExecutionProducts(
        anatomy=anatomy,
        offline_motion=offline_motion,
        fieldmap=fieldmap,
        offline_epi=offline_epi,
        epi_to_t1=epi_to_t1,
        nuisance_masks=nuisance_masks,
        decoder_space=decoder_space,
    )


def run_preproc(
    cfg: DecnefConfig,
    *,
    dry_run: bool = True,
    force: bool = False,
) -> list[PipelineStep]:
    steps = build_preproc_plan(cfg)
    if dry_run:
        return steps
    execute_preproc(cfg, dry_run=False, force=force)
    return steps


def _mni_template_for_preproc(cfg: DecnefConfig) -> Path | None:
    if not _wants_mni_helpers(cfg):
        return None
    if cfg.paths.mni_template is None:
        raise ConfigError("paths.mni_template is required for MNI preprocessing")
    return cfg.paths.mni_template


def _wants_mni_helpers(cfg: DecnefConfig) -> bool:
    return cfg.preproc.use_mni or cfg.preproc.analysis_space == "mni"
