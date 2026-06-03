# Examples

These examples are meant to be copied and edited for a real scanner session.
They use placeholder paths, so run `decnef check-data` after editing.

## basic

Generic realtime decoder run without a behavioral schedule. Use this when the
behavior script controls timing and only needs a latest score or UDP feedback.

```bash
decnef inspect --config examples/basic/decnef_config.yml
decnef rt --config examples/basic/decnef_config.yml --run 1 --mode watch --execute
```

## nf_basic

Neurofeedback run with a baseline and repeated trial windows. This example
includes `events.csv`, enables motion regression and censor bookkeeping, and
publishes feedback to JSON and optional UDP.

```bash
decnef inspect --config examples/nf_basic/decnef_config.yml
decnef rt --config examples/nf_basic/decnef_config.yml --run 1 --mode watch \
  --event-schedule examples/nf_basic/events.csv \
  --feedback-latest-json feedback/latest.json \
  --feedback-udp 127.0.0.1:5555 \
  --execute
```

## resting_state

Reference/QC run that keeps analysis in EPI space and does not use trial timing.
This is useful for collecting baseline scores or checking the realtime stream.

```bash
decnef inspect --config examples/resting_state/decnef_config.yml
decnef rt --config examples/resting_state/decnef_config.yml --run ref --mode watch --execute
```
