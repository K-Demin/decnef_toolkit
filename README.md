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
- concrete wrappers for AP/PA fieldmap prep, PyHySCO apply, and RTPSpy-style volume motion correction
- a reusable per-volume realtime processor for NIfTI inputs
- existing-DICOM and online-watch runners that keep realtime state across volumes
- checked-in example configs for basic, neurofeedback, and resting-state runs

## Intended Use

```bash
conda env create -f environment_rt.yml
conda activate decnef-rt
decnef templates
decnef init my_experiment --template nf-basic --with-schedule
decnef workflow --template nf-basic --config my_experiment/decnef_config.yml --run 1
decnef check-env
decnef check-data --config my_experiment/decnef_config.yml
decnef inspect --config my_experiment/decnef_config.yml
decnef preproc --config my_experiment/decnef_config.yml
decnef prepare-fieldmap --config my_experiment/decnef_config.yml
decnef convert-dicom --config my_experiment/decnef_config.yml --input incoming/001_000001_000001.dcm
decnef apply-fieldmap --config my_experiment/decnef_config.yml --input mc/vol_00001.nii --output unwarped/vol_00001.nii
decnef mc-volume --config my_experiment/decnef_config.yml --input raw/vol_00001.nii --output mc/vol_00001.nii
decnef process-volume --config my_experiment/decnef_config.yml --run 001 --input raw/vol_00001.nii --volume-idx 1
decnef process-existing --config my_experiment/decnef_config.yml --run 1 --reference-scores func/ref/scores.csv --feedback-latest-json feedback/latest.json
decnef watch --config my_experiment/decnef_config.yml --run 1 --feedback-jsonl feedback/events.jsonl --feedback-udp 127.0.0.1:5555
decnef rt --config my_experiment/decnef_config.yml --run 1 --mode watch
decnef make-event-schedule --output events.csv --n-trials 20 --baseline-trs 10 --iti-trs 2 --cue-trs 1 --scans-trs 5 --delay-trs 1 --feedback-trs 3
decnef trial-scores --scores func/1/scores.csv --event-schedule events.csv --output func/1/trial_scores.csv
```

For a more guided setup, see [docs/quickstart.md](docs/quickstart.md). For
old-vs-new testing on existing DICOM sessions, see
[docs/validation.md](docs/validation.md). Copy `examples/nf_basic`,
`examples/basic`, or `examples/resting_state` when starting a new experiment.

`preproc` prints the full offline plan by default. With `--execute`, it now runs
the configured anatomy adapters, offline RTPSpy motion-reference creation, and
PyHySCO AP/PA fieldmap prep, then applies the fieldmap to the offline EPI and
builds the EPI-to-T1 transform, realtime nuisance masks, and optional MNI/
decoder helper outputs. `prepare-fieldmap`, `convert-dicom`,
`apply-fieldmap`, `mc-volume`, `process-volume`, and `process-existing` dry-run
by default and run their concrete processing block when `--execute` is added.
`watch` also dry-runs by default; with `--execute` it starts a watchdog loop for
incoming DICOM files. `rt` prints the full realtime plan by default and, with
`--execute`, wraps the same existing-DICOM or online watch runners:

```bash
decnef rt --config my_experiment/decnef_config.yml --run 1 --mode existing --execute
decnef rt --config my_experiment/decnef_config.yml --run 1 --mode watch --execute
```

## Repository Shape

```text
src/decnef/
  config/      config schema, templates, validation
  external/    checks for FSL, ANTs, dcm2niix, FreeSurfer, Python packages
  io/          data/file checks and future DICOM/NIfTI staging
  preproc/     offline preprocessing plan, fieldmap prep, RT reference creation
  realtime/    realtime plan, PyHySCO apply, motion, QC, transforms, one-volume core
  decoder/     decoder scoring helpers and ROI_DECODER.txt support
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

The packaged `process-existing` runner can convert and process already-present
DICOM files for one run in scan order. `watch` wraps the same runner for online
incoming files. Feedback can be written as JSONL events, a latest-score JSON
snapshot, or UDP JSON packets for a display/behavior process to read.
Each executed run also writes `func/<run>/session_metadata.json` with the
analysis space, fieldmap method, reference files, censor settings, and schedule.

For PyHySCO, realtime processing preloads the fixed reference geometry and
fieldmap once per run by default (`realtime.use_preloaded_pyhysco: true`). Each
new volume still follows the same logic: motion-correct to `rt_ref_epi.nii`,
apply the prepared fieldmap to that motion-corrected EPI, then regress/normalize
and score. Default output keeps the old-compatible unwarped files under
`func/<run>/unwarped/`.

`--reference-scores` points to a previous `scores.csv` and enables writing
`scores_z.csv`. When `reg_ready` is available, the package uses ready scores and
skips the first ready sample, matching the current script policy.

`--event-schedule` or `realtime.event_schedule` can point to a CSV/JSON schedule
that labels score rows and feedback payloads by current run state. Minimal CSV:

```csv
start_volume,end_volume,event_type,trial
1,10,baseline,
11,13,cue,1
14,18,scans,1
19,21,feedback,1
```

`make-event-schedule` generates that CSV for the common NF timing pattern:
optional skipped TRs, optional baseline, then repeated ITI/cue/scans/delay/
feedback windows.

`init --template nf-basic --with-schedule` creates both `decnef_config.yml` and
an initial `events.csv`. `basic` is the generic no-schedule template, and
`resting-state` is a lighter EPI-space template for reference/QC runs.

`workflow --template ...` prints the recommended command sequence for that
template, including fieldmap prep, realtime watching, feedback output, and trial
score aggregation when the template has trial timing.

After a run, `trial-scores` can average the selected event windows per trial.
By default it averages `event_type=scans` rows and uses only `reg_ready=1`
scores when that column exists. Add `--reference-scores` to write trial z-scores
and percentiles using the same reference-stat policy as realtime score z-scoring.

## Environments

`environment_rt.yml` is the main Python environment.

External neuroimaging tools still need to be installed or loaded separately:

- dcm2niix
- FSL: `mcflirt`, `flirt`, `fslmaths`
- ANTs: `antsRegistration`, `antsApplyTransforms`
- FreeSurfer tools: `mri_binarize`, `mri_synthstrip`, `mri_synthmorph`
- N4: `N4BiasFieldCorrection`
- FastSurfer: `run_fastsurfer.sh`
- bash/Linux shell utilities

## Porting Roadmap

1. Run the fixture tests in a full neuroimaging environment and add larger
   end-to-end data checks when sample data can be shared.
