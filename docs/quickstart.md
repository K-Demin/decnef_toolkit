# Quickstart

The intended first pass is dry-run only. It should tell you what will happen
without touching scanner data or running external neuroimaging tools. Package
tests also assert that dry-run command wrappers do not execute missing binaries.

## 1. Create Or Copy A Config

Use a template:

```bash
decnef init my_experiment --template nf-basic --with-schedule
```

Or copy one of the checked-in examples:

```bash
cp -r examples/nf_basic my_experiment
```

Edit `paths.*`, `subject`, `session`, scanner phase encoding, and decoder paths.

## 2. Check The Setup

```bash
decnef check-env --scope realtime
decnef check-data --config my_experiment/decnef_config.yml
decnef inspect --config my_experiment/decnef_config.yml
```

`inspect` prints both the offline and realtime pipeline plans.

## 3. Prepare Offline Assets

Dry run:

```bash
decnef preproc --config my_experiment/decnef_config.yml
```

Execute:

```bash
decnef preproc --config my_experiment/decnef_config.yml --execute
```

This prepares the motion reference, AP/PA fieldmap, unwarped EPI reference,
EPI-to-T1 transform, nuisance masks, and optional decoder-space helper files.

## 4. Run Realtime Processing

For incoming scanner DICOMs:

```bash
decnef rt --config my_experiment/decnef_config.yml --run 1 --mode watch \
  --event-schedule my_experiment/events.csv \
  --feedback-latest-json feedback/latest.json \
  --feedback-udp 127.0.0.1:5555 \
  --execute
```

For already-present DICOMs:

```bash
decnef rt --config my_experiment/decnef_config.yml --run 1 --mode existing --execute
```

The output keeps the old-compatible layout under
`derivatives/<subject>/<session>/func/<run>/`.
