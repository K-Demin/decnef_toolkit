from __future__ import annotations

from decnef.config import DecnefConfig
from decnef.pipeline_steps import PipelineStep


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
            outputs=("func/trans/epi_mask_mean.nii", "decoder-space references"),
        ),
    ]
    if not cfg.preproc.use_mni and cfg.preproc.analysis_space != "mni":
        return [step for step in steps if step.name != "T1-to-MNI registration"]
    return steps


def run_preproc(cfg: DecnefConfig, *, dry_run: bool = True) -> list[PipelineStep]:
    steps = build_preproc_plan(cfg)
    if dry_run:
        return steps
    raise NotImplementedError(
        "Execution adapters are intentionally not wired in this scaffold yet. "
        "Port current DecNef_py steps module-by-module before enabling execution."
    )
