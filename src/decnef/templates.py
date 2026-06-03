from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ScheduleDefaults:
    n_trials: int
    baseline_trs: int = 0
    iti_trs: int = 0
    cue_trs: int = 0
    scans_trs: int = 0
    delay_trs: int = 0
    feedback_trs: int = 0
    skip_first_trs: int = 0
    start_volume: int = 1


@dataclass(frozen=True)
class ExperimentTemplate:
    name: str
    summary: str
    analysis_space: str = "t1"
    event_schedule: str = ""
    voxel_norm_ref_volumes: int = 1
    enable_motion_regression: bool = False
    enable_fd_censor: bool = False
    enable_dvars_censor: bool = False
    notes: tuple[str, ...] = ()
    schedule_defaults: ScheduleDefaults | None = None


TEMPLATES: dict[str, ExperimentTemplate] = {
    "basic": ExperimentTemplate(
        name="basic",
        summary="Generic realtime decoder run with no behavioral schedule.",
        notes=(
            "Use this when the behavior script handles timing externally.",
            "Add --event-schedule later if you want labels in score rows.",
        ),
    ),
    "nf-basic": ExperimentTemplate(
        name="nf-basic",
        summary="Neurofeedback run with baseline and repeated trial windows.",
        event_schedule="events.csv",
        voxel_norm_ref_volumes=10,
        enable_motion_regression=True,
        enable_fd_censor=True,
        enable_dvars_censor=True,
        notes=(
            "Scores are labeled by baseline/iti/cue/scans/delay/feedback.",
            "trial-scores averages scans windows by trial after the run.",
        ),
        schedule_defaults=ScheduleDefaults(
            n_trials=20,
            baseline_trs=10,
            iti_trs=2,
            cue_trs=1,
            scans_trs=5,
            delay_trs=1,
            feedback_trs=3,
        ),
    ),
    "resting-state": ExperimentTemplate(
        name="resting-state",
        summary="Resting-state/reference scoring run with no trial schedule.",
        analysis_space="epi",
        voxel_norm_ref_volumes=10,
        enable_motion_regression=False,
        enable_fd_censor=True,
        enable_dvars_censor=True,
        notes=(
            "Useful for collecting reference scores or QC-only runs.",
            "Keeps analysis in EPI space unless a decoder-space transform is needed.",
        ),
    ),
}


def list_templates() -> list[ExperimentTemplate]:
    return [TEMPLATES[name] for name in sorted(TEMPLATES)]


def get_template(name: str) -> ExperimentTemplate:
    try:
        return TEMPLATES[name]
    except KeyError as exc:
        available = ", ".join(sorted(TEMPLATES))
        raise ValueError(f"Unknown template {name!r}. Available templates: {available}") from exc


def render_template_config(name: str) -> str:
    template = get_template(name)
    return f"""subject: sub-001
session: day-01

paths:
  data_root: /data/decnef/raw
  incoming_root: /scanner/incoming
  output_root: /data/decnef/derivatives
  decoder: /data/decnef/decoders/target_mvp.nii
  t1: anat/T1.nii.gz
  epi: func/trans/epi_4d.nii
  ap: fmap/AP.nii.gz
  pa: fmap/PA.nii.gz
  mni_template: /data/templates/MNI152_T1_1mm.nii.gz
  pyhysco_src: /opt/PyHySCO-main/src

scanner:
  tr: 1.0
  epi_phase_encoding: PA

preproc:
  fieldmap_method: pyhysco
  motion_reference: first_run_mean
  analysis_space: {template.analysis_space}
  use_mni: false

realtime:
  skip_first_trs: 0
  use_preloaded_pyhysco: true
  save_intermediate_unwarped: true
  event_schedule: {template.event_schedule}
  pipeline_engine: parallel_ordered
  voxel_norm_ref_volumes: {template.voxel_norm_ref_volumes}
  enable_motion_regression: {_yaml_bool(template.enable_motion_regression)}
  enable_fd_censor: {_yaml_bool(template.enable_fd_censor)}
  fd_threshold: 0.3
  enable_dvars_censor: {_yaml_bool(template.enable_dvars_censor)}
  dvars_threshold: 3.0
  dvars_warmup: 20

decoder:
  kind: dot_product
  mask:
  roi_txt:
"""


def _yaml_bool(value: bool) -> str:
    return "true" if value else "false"
