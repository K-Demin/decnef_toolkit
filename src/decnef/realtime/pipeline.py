from __future__ import annotations

from decnef.config import DecnefConfig
from decnef.pipeline_steps import PipelineStep


def build_realtime_plan(cfg: DecnefConfig) -> list[PipelineStep]:
    """Return the realtime processing plan for this experiment config."""
    transform_name = "Optional EPI-to-T1 or EPI-to-T1-to-MNI transform"
    if cfg.preproc.analysis_space == "epi":
        transform_name = "EPI-space passthrough"
    elif cfg.preproc.analysis_space == "t1":
        transform_name = "Optional EPI-to-T1 transform"
    elif cfg.preproc.analysis_space == "mni":
        transform_name = "Optional EPI-to-T1-to-MNI transform"

    return [
        PipelineStep(
            "Incoming DICOM conversion",
            "dcm2niix / incoming NIfTI handling",
            "Convert each incoming scanner volume into raw NIfTI.",
            outputs=("raw/vol_XXXXX.nii",),
        ),
        PipelineStep(
            "Realtime motion correction",
            "altered RTPSpy / AFNI-style volreg",
            "Motion-correct each incoming EPI to func/trans/rt_ref_epi.nii.",
            inputs=("raw/vol_XXXXX.nii", "func/trans/rt_ref_epi.nii"),
            outputs=("mc/vol_XXXXX_mc.nii", "motion_rt.1D"),
        ),
        PipelineStep(
            "Realtime fieldmap application",
            "altered PyHySCO apply script",
            "Apply prepared fieldmap to the motion-corrected EPI.",
            inputs=("mc/vol_XXXXX_mc.nii", "fmap/pyhysco_epi-EstFieldMap.nii"),
            outputs=("unwarped/vol_XXXXX_mc_uw.nii",),
        ),
        PipelineStep(
            "Motion / FD / DVARS bookkeeping",
            "numpy",
            "Track motion and censor-related values in scan order.",
            outputs=("motion_rt.1D", "fd_rt.csv", "dvars_rt.csv"),
        ),
        PipelineStep(
            "Nuisance regression",
            "altered RTPSpy regression tools",
            "Remove nuisance signal from the unwarped EPI stream.",
            inputs=("unwarped EPI", "offline masks"),
            outputs=("regressed/vol_XXXXX_reg.nii",),
        ),
        PipelineStep(
            "Voxel normalization",
            "numpy",
            "Normalize voxels before decoder scoring.",
            inputs=("regressed EPI",),
            outputs=("normalized decoder input",),
        ),
        PipelineStep(
            transform_name,
            "ANTs or GPU precomputed resampler",
            "Move EPI data to requested decoder space when needed.",
            inputs=("unwarped/regressed EPI", "offline transforms"),
            outputs=("decoder-space EPI",),
        ),
        PipelineStep(
            "Decoder scoring",
            "dot product",
            "Compute target score from processed EPI pattern and target MVP.",
            inputs=("decoder-space EPI", "target MVP"),
            outputs=("score_raw", "score_z"),
        ),
        PipelineStep(
            "Event labeling",
            "CSV/JSON schedule lookup",
            "Attach optional baseline/trial/stage labels to score rows.",
            inputs=("event schedule", "volume index"),
            outputs=("event_type",),
        ),
        PipelineStep(
            "Feedback output",
            "file/socket/queue adapter",
            "Save or send realtime feedback score to the behavioral/display computer.",
            outputs=("scores.csv", "feedback payload"),
        ),
    ]


def run_realtime(cfg: DecnefConfig, *, dry_run: bool = True) -> list[PipelineStep]:
    """Return the realtime plan.

    Execution lives in RealtimeSessionRunner / RealtimeOnlineRunner because it
    needs run id, incoming folder, feedback adapters, and stateful volume objects.
    """
    return build_realtime_plan(cfg)
