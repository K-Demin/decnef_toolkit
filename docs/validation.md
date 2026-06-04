# Validation On Existing 7T DICOM Sessions

The recommended validation is to run the old and new pipelines on the same
session and compare outputs from matching folders.

Use the old pipeline for DICOM staging first, then point the new package at the
same converted T1/AP/PA/EPI NIfTIs. This avoids confusing preprocessing changes
with dcm2niix conversion differences.

## What To Test

1. DICOM staging: old code should collect the intended T1, AP, PA, and EPI
   blocks.
2. Offline fieldmaps: AP/PA motion-corrected means and the PyHySCO fieldmap
   should live on the realtime EPI reference grid.
3. Offline EPI preprocessing: unwarped mean EPI, EPI mask, WM mask, and ventricle
   mask should live on the unwarped EPI grid.
4. Offline registration: EPI-to-T1 and optional EPI-to-MNI outputs should be
   anatomically plausible.
5. Realtime replay: selected incoming volumes should go through raw, motion
   correction, unwarping, and optional analysis-space registration in the same
   order as expected.
6. Scoring: once image-space validation looks sane, replay with scoring enabled
   and compare score files.

## 1. Define Session Variables

```bash
export OLD_REPO=/SSD2/DecNef_py
export NEW_REPO=/SSD2/decnef_toolkit
export VALIDATION_ROOT=/SSD2/decnef_validation

export SUB=00085
export DAY=4
export RUN=11
export INCOMING=/path/to/session/dicoms

export STRUCT_BLOCK=3
export AP_BLOCK=7
export PA_BLOCK=8
export EPI_BLOCK=11

export DECODER=$OLD_REPO/decoders/rweights_NSF_grouppred_cvpcrTMP_nonzeros.nii
export MNI_TEMPLATE=/path/to/MNI152_T1_1mm.nii.gz
```

## 2. Run Old Offline Preprocessing

```bash
cd $OLD_REPO
conda activate rt_pipe
python run_preproc.py \
  --sub $SUB \
  --day $DAY \
  --base-data $VALIDATION_ROOT/old_data \
  --incoming-root "$INCOMING" \
  --struct-block $STRUCT_BLOCK \
  --ap-block $AP_BLOCK \
  --pa-block $PA_BLOCK \
  --epi-block $EPI_BLOCK
```

The old subject/day folder is:

```bash
export OLD_DAY=$VALIDATION_ROOT/old_data/sub-$SUB/$DAY
```

## 3. Configure New Package From The Same NIfTIs

```bash
cd $NEW_REPO
conda activate decnef-rt
mkdir -p $VALIDATION_ROOT/new_config
cat > $VALIDATION_ROOT/new_config/decnef_config.yml <<EOF
subject: sub-$SUB
session: day-$DAY

paths:
  data_root: $INCOMING
  incoming_root: $INCOMING
  output_root: $VALIDATION_ROOT/new_data
  decoder: $DECODER
  t1: $OLD_DAY/../anat/T1.nii.gz
  epi: $OLD_DAY/func/trans/epi_4d.nii.gz
  ap: $OLD_DAY/fmap/AP.nii.gz
  pa: $OLD_DAY/fmap/PA.nii.gz
  mni_template: $MNI_TEMPLATE
  pyhysco_src: $OLD_REPO/fmri_rt_preproc/PyHySCO-main/src

scanner:
  tr: 1.0
  epi_phase_encoding: PA

preproc:
  fieldmap_method: pyhysco
  motion_reference: first_run_mean
  analysis_space: t1
  use_mni: false

realtime:
  skip_first_trs: 0
  use_preloaded_pyhysco: true
  save_intermediate_unwarped: true
  event_schedule:
  pipeline_engine: parallel_ordered
  voxel_norm_ref_volumes: 1
  enable_motion_regression: false
  enable_fd_censor: false
  fd_threshold: 0.3
  enable_dvars_censor: false
  dvars_threshold: 3.0
  dvars_warmup: 20

decoder:
  kind: dot_product
  mask:
  roi_txt:
EOF
```

Check and run:

```bash
decnef check-env --scope preproc
decnef check-data --config $VALIDATION_ROOT/new_config/decnef_config.yml
decnef inspect --config $VALIDATION_ROOT/new_config/decnef_config.yml
decnef preproc --config $VALIDATION_ROOT/new_config/decnef_config.yml --execute
```

The new subject/day folder is:

```bash
export NEW_DAY=$VALIDATION_ROOT/new_data/sub-$SUB/day-$DAY
```

## 4. Compare Offline Outputs

```bash
decnef validate-outputs \
  --old-root $OLD_DAY \
  --new-root $NEW_DAY \
  --output-csv $VALIDATION_ROOT/offline_validation.csv \
  --output-json $VALIDATION_ROOT/offline_validation.json
```

Basic geometry checks:

```bash
3dinfo -same_grid \
  $NEW_DAY/func/trans/rt_ref_epi.nii \
  $NEW_DAY/fmap/AP_mean.nii \
  $NEW_DAY/fmap/PA_mean.nii \
  $NEW_DAY/fmap/pyhysco_epi-EstFieldMap.nii

3dinfo -same_grid \
  $NEW_DAY/func/trans/epi_unwarped_mean.nii \
  $NEW_DAY/func/trans/epi_mask_mean.nii \
  $NEW_DAY/func/trans/rt_WM_mask.nii \
  $NEW_DAY/func/trans/rt_Vent_mask.nii
```

Visual QC:

```bash
fsleyes \
  $NEW_DAY/func/trans/rt_ref_epi.nii \
  $NEW_DAY/fmap/AP_mean.nii -cm red-yellow -a 45 \
  $NEW_DAY/fmap/PA_mean.nii -cm blue-lightblue -a 45

fsleyes \
  $NEW_DAY/func/trans/epi_unwarped_mean.nii \
  $NEW_DAY/func/trans/epi_mask_mean.nii -cm red-yellow -a 35 \
  $NEW_DAY/func/trans/rt_WM_mask.nii -cm green -a 55 \
  $NEW_DAY/func/trans/rt_Vent_mask.nii -cm blue-lightblue -a 55

fsleyes \
  $OLD_DAY/../anat/T1.nii.gz \
  $NEW_DAY/func/trans/epi2t1_Warped.nii -cm red-yellow -a 45
```

## 5. Replay One Realtime DICOM Run

Old:

```bash
cd $OLD_REPO
conda activate rt_pipe
python rt_pipeline.py \
  --sub $SUB \
  --day $DAY \
  --run $RUN \
  --incoming-root "$INCOMING" \
  --base-data $VALIDATION_ROOT/old_data \
  --analysis-space t1 \
  --no-score
```

New:

```bash
cd $NEW_REPO
conda activate decnef-rt
decnef rt \
  --config $VALIDATION_ROOT/new_config/decnef_config.yml \
  --run $RUN \
  --mode existing \
  --incoming "$INCOMING" \
  --analysis-space t1 \
  --no-score \
  --execute
```

## 6. Compare Realtime Outputs

```bash
decnef validate-outputs \
  --old-root $OLD_DAY \
  --new-root $NEW_DAY \
  --run $RUN \
  --volume 1 \
  --volume 5 \
  --volume 10 \
  --output-csv $VALIDATION_ROOT/realtime_validation.csv \
  --output-json $VALIDATION_ROOT/realtime_validation.json
```

For scoring validation, rerun both realtime commands without `--no-score`, then
compare `scores.csv` and selected scoring volumes with the same command.

If you want to compare an extra file, add:

```bash
decnef validate-outputs \
  --old-root $OLD_DAY \
  --new-root $NEW_DAY \
  --extra my_file=relative/path/from/day/folder.nii.gz
```
