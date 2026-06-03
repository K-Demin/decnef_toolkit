# DecNef Toolkit

Config-driven realtime DecNef fMRI preprocessing and feedback toolkit.

This repo is the modular package target for the current DecNef scripts. The first
version gives us:

- a package layout
- YAML config loading
- environment checks
- data checks
- explicit offline/realtime pipeline plans
- a CLI entry point

Heavy execution is intentionally not enabled yet. The current working scripts
should be ported into the module boundaries here step by step.

## Intended Use

```bash
conda env create -f environment_rt.yml
conda activate decnef-rt
decnef init my_experiment
decnef check-env
decnef check-data --config my_experiment/decnef_config.yml
decnef inspect --config my_experiment/decnef_config.yml
decnef preproc --config my_experiment/decnef_config.yml
decnef rt --config my_experiment/decnef_config.yml
```

`preproc` and `rt` currently print the plan. Execution adapters need to be ported
from the existing project before `--execute` should be used.

## Repository Shape

```text
src/decnef/
  config/      config schema, templates, validation
  external/    checks for FSL, ANTs, dcm2niix, FreeSurfer, Python packages
  io/          data/file checks and future DICOM/NIfTI staging
  preproc/     offline preprocessing plan and future execution
  realtime/    realtime plan and future execution
  decoder/     decoder scoring helpers
  cli.py       decnef command
```

## Offline Pipeline

`fmri_rt_preproc/pipeline.py` equivalent:

DICOM conversion (dcm2niix)  
Anatomical preprocessing / masks (FastSurfer, N4)  
T1->MNI registration (SynthMorph)  
Motion correction (altered AFNI script from RTPSpy)  
Creation of RT motion reference (`rt_ref_epi.nii`)  
AP/PA motion correction to RT EPI reference (FSL MCFLIRT)  
PyHySCO fieldmap construction (akin to TOPUP)  
Fieldmap application to offline EPI (altered PyHySCO script)  
EPI->T1 registration on unwarped EPI (ANTs)  
Preparation of nuisance masks / decoder-space files

## Realtime Pipeline

`rt_pipeline.py` equivalent:

DICOM conversion for each incoming volume (dcm2niix / incoming NIfTI handling)  
Motion correction to `rt_ref_epi.nii` (altered AFNI script from RTPSpy)  
Applying fieldmaps to motion-corrected EPI (altered PyHySCO script)  
Motion / FD / DVARS bookkeeping  
Nuisance regression  
Voxel normalization  
Optional EPI->T1 or EPI->T1->MNI transform (ANTs or GPU precomputed resampler)  
Decoder scoring: dot product of processed EPI pattern and target MVP  
Sending / saving realtime feedback score

## Environments

`environment_rt.yml` is the main Python environment.

External neuroimaging tools still need to be installed or loaded separately:

- dcm2niix
- FSL: `mcflirt`, `fslmaths`, `flirt`, `fslcpgeom`
- ANTs: `antsRegistration`, `antsApplyTransforms`
- FreeSurfer tools: `mri_binarize`, `mri_synthstrip`, `mri_synthmorph`
- FastSurfer in its own environment
- bash/Linux shell utilities

## Porting Roadmap

1. Port AP/PA fieldmap prep into `decnef.preproc.fieldmap`.
2. Port RTPSpy motion correction wrappers into `decnef.preproc.motion` and `decnef.realtime.motion`.
3. Port PyHySCO apply into `decnef.realtime.unwarp`.
4. Port nuisance regression into `decnef.realtime.nuisance`.
5. Port spatial transform code into `decnef.realtime.transforms`.
6. Replace script globals with config values.
7. Add tests around file selection and fieldmap/motion-reference consistency.
8. Enable `--execute`.
