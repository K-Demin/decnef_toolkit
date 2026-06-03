# Architecture

The package should keep experiment policy separate from processing mechanics.

## Config

Config describes the experiment:

- subject/session
- input/output paths
- scanner phase encoding
- fieldmap method
- realtime settings
- decoder settings

No user should edit package source to run a new subject.

## External Tools

External commands are isolated behind wrappers/checks:

- FSL
- ANTs
- dcm2niix
- FreeSurfer/FastSurfer
- PyHySCO
- RTPSpy-derived tools

This lets `decnef check-env` fail early with useful messages.

## Offline Modules

Offline preprocessing produces reusable realtime assets:

- distorted motion reference
- fieldmap
- unwarped analysis reference
- masks
- EPI-to-T1/MNI transforms

Current concrete adapters:

- `decnef.preproc.motion.motion_correct_epi_subset_and_make_reference`
- `decnef.preproc.fieldmap.prepare_pyhysco_fieldmap`
- `decnef.preproc.fieldmap.motion_correct_fieldmaps_to_reference`

## Realtime Modules

Realtime modules should operate one volume at a time:

- convert/load volume
- motion correct
- unwarp
- censor bookkeeping
- nuisance regression
- normalize
- spatial transform
- score
- publish feedback

Current concrete adapters:

- `decnef.realtime.motion.motion_correct_volume_to_reference`
- `decnef.realtime.fieldmap.apply_fieldmap_file`
- `decnef.realtime.pyhysco_apply.PreloadedPyHyscoApplier`
- `decnef.realtime.volume.RealtimeVolumeProcessor`
- `decnef.realtime.session.RealtimeSessionRunner`
- `decnef.realtime.watch.RealtimeOnlineRunner`
- `decnef.realtime.feedback.JsonlFeedbackPublisher`
- `decnef.realtime.reference.load_reference_score_stats`
- `decnef.realtime.transforms.apply_analysis_transform`
- `decnef.realtime.qc.RealtimeQcState`

## Compatibility

The old DecNef file names should remain supported where possible:

- `func/trans/rt_ref_epi.nii`
- `fmap/AP_mc.nii.gz`
- `fmap/PA_mc.nii.gz`
- `fmap/AP_mean.nii`
- `fmap/PA_mean.nii`
- `fmap/pyhysco_epi-EstFieldMap.nii`

Internally we can improve behavior while preserving these paths.

The intended fieldmap/motion logic is:

- Create `func/trans/rt_ref_epi.nii` from motion-corrected distorted EPI.
- Motion-correct AP and PA series to that same distorted RT reference.
- Average AP and PA after that correction.
- Build the PyHySCO fieldmap from those aligned AP/PA means.
- In realtime, motion-correct each incoming EPI to `rt_ref_epi.nii`.
- Apply the fieldmap to that motion-corrected incoming EPI.

The reusable realtime core currently starts from a single-volume NIfTI:

- optionally parse `001_000004_000003.dcm` and convert it with `dcm2niix`
- stage/copy to `func/<run>/raw/vol_XXXXX.nii`
- motion-correct to `func/<run>/mc/vol_XXXXX_mc.nii`
- write `motion_rt.1D`, `fd_rt.csv`, optional `dvars_rt.csv`
- unwarp to `func/<run>/unwarped/vol_XXXXX_mc_uw.nii`
- regress or normalize to `func/<run>/reg/vol_XXXXX_reg.nii`
- optionally transform to `func/<run>/t1` or `func/<run>/mni`
- score with a decoder NIfTI or ROI_DECODER.txt
- write `scores.csv` and optional `scores_z.csv`

`RealtimeSessionRunner` keeps one `RealtimeVolumeProcessor` alive across all
existing DICOMs in a run, so motion, FD, DVARS, normalization, and optional
regression state persist across volumes.

`RealtimeOnlineRunner` wraps that runner with an ordered incoming-DICOM queue.
It can be driven by watchdog events and only processes the expected scan, so
late/out-of-order filesystem events do not corrupt motion or regression state.
Feedback publishers can write every processed result to JSONL and/or a latest
JSON snapshot for behavior/display code.
