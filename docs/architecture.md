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

## Compatibility

The old DecNef file names should remain supported where possible:

- `func/trans/rt_ref_epi.nii`
- `fmap/AP_mc.nii.gz`
- `fmap/PA_mc.nii.gz`
- `fmap/AP_mean.nii`
- `fmap/PA_mean.nii`
- `fmap/pyhysco_epi-EstFieldMap.nii`

Internally we can improve behavior while preserving these paths.
