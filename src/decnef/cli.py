from __future__ import annotations

import argparse
from pathlib import Path

from decnef.config import ConfigError, load_config, template_config_text
from decnef.external import check_external_tools, check_python_packages, format_checks
from decnef.io import (
    check_configured_data,
    format_data_checks,
    parse_dicom_name,
    prepare_realtime_volume_input,
)
from decnef.pipeline_steps import format_steps
from decnef.preproc import prepare_pyhysco_fieldmap, run_preproc
from decnef.templates import get_template, list_templates, render_template_config
from decnef.workflows import build_workflow_commands, format_workflow_commands
from decnef.realtime import (
    CompositeFeedbackPublisher,
    JsonlFeedbackPublisher,
    LatestJsonFeedbackPublisher,
    RealtimeOnlineRunner,
    RealtimeSessionRunner,
    RealtimeVolumeProcessor,
    RealtimeVolumeResult,
    RealtimeVolumeSettings,
    UdpFeedbackPublisher,
    EventSchedule,
    aggregate_trial_scores,
    apply_fieldmap_file,
    build_trial_event_schedule,
    load_reference_score_stats,
    motion_correct_volume_to_reference,
    realtime_run_paths,
    run_realtime,
    write_event_schedule_csv,
    write_trial_scores,
)
from decnef.validation import (
    compare_validation_outputs,
    format_validation_rows,
    write_validation_csv,
    write_validation_json,
)


def _add_config_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--config", required=True, type=Path, help="Path to DecNef YAML config.")


def _require_config_path(value: Path | None, name: str) -> Path:
    if value is None:
        raise ConfigError(f"Missing required config path: {name}")
    return value


def cmd_init(args: argparse.Namespace) -> int:
    target = Path(args.path)
    target.mkdir(parents=True, exist_ok=True)
    try:
        template = get_template(args.template)
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc
    config_path = target / "decnef_config.yml"
    if config_path.exists() and not args.force:
        print(f"Config already exists: {config_path}")
        print("Use --force to overwrite.")
        return 1
    if args.with_schedule and template.schedule_defaults is None:
        raise ConfigError(f"Template {template.name} does not define a schedule")
    config_text = (
        template_config_text()
        if args.template == "basic"
        else render_template_config(args.template)
    )
    config_path.write_text(config_text, encoding="utf-8")
    print(f"Created {config_path} from template {template.name}")
    if args.with_schedule:
        schedule_path = target / "events.csv"
        schedule = build_trial_event_schedule(**vars(template.schedule_defaults))
        write_event_schedule_csv(schedule_path, schedule)
        print(f"Created {schedule_path}")
    return 0


def cmd_templates(args: argparse.Namespace) -> int:
    if args.name is not None:
        try:
            template = get_template(args.name)
        except ValueError as exc:
            raise ConfigError(str(exc)) from exc
        print(render_template_config(template.name))
        return 0

    print("Available templates:")
    for template in list_templates():
        schedule = "yes" if template.schedule_defaults is not None else "no"
        print(f"- {template.name}: {template.summary} schedule={schedule}")
        for note in template.notes:
            print(f"  {note}")
    return 0


def cmd_workflow(args: argparse.Namespace) -> int:
    try:
        commands = build_workflow_commands(
            template_name=args.template,
            config_path=args.config,
            run=args.run,
            event_schedule=args.event_schedule,
            feedback_dir=args.feedback_dir,
        )
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc
    print(format_workflow_commands(commands))
    return 0


def cmd_check_env(args: argparse.Namespace) -> int:
    checks = check_python_packages()
    checks.extend(check_external_tools(scope=args.scope))
    print(format_checks(checks))
    return 0 if all(check.ok for check in checks) else 2


def cmd_check_data(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    checks = check_configured_data(cfg)
    print(format_data_checks(checks))
    return 0 if all(check.ok or not check.required for check in checks) else 2


def cmd_inspect(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    print(f"subject: {cfg.subject}")
    print(f"session: {cfg.session}")
    print(f"output:  {cfg.subject_session_dir}")
    print(f"RT ref:  {cfg.rt_ref_epi}")
    print(f"fieldmap:{cfg.pyhysco_fieldmap}")
    print()
    print("Offline pipeline:")
    print(format_steps(run_preproc(cfg, dry_run=True)))
    print()
    print("Realtime pipeline:")
    print(format_steps(run_realtime(cfg, dry_run=True)))
    return 0


def cmd_preproc(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    steps = run_preproc(cfg, dry_run=not args.execute, force=args.force)
    print(format_steps(steps))
    if not args.execute:
        print("\nDry run only. Add --execute to run configured preprocessing adapters.")
    return 0


def cmd_prepare_fieldmap(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    if cfg.preproc.fieldmap_method != "pyhysco":
        raise ConfigError("prepare-fieldmap currently supports preproc.fieldmap_method=pyhysco")
    products = prepare_pyhysco_fieldmap(
        ap=_require_config_path(cfg.paths.ap, "paths.ap"),
        pa=_require_config_path(cfg.paths.pa, "paths.pa"),
        epi_ref=cfg.rt_ref_epi,
        fmap_dir=cfg.fmap_dir,
        epi_phase_encoding=cfg.scanner.epi_phase_encoding,
        pyhysco_src=cfg.paths.pyhysco_src,
        force=args.force,
        dry_run=not args.execute,
    )
    print("Fieldmap outputs:")
    print(f"AP MC:    {products.ap_mc}")
    print(f"PA MC:    {products.pa_mc}")
    print(f"AP mean:  {products.ap_mean}")
    print(f"PA mean:  {products.pa_mean}")
    print(f"PyHySCO:  {products.pyhysco_fieldmap}")
    if not args.execute:
        print("\nDry run only. Add --execute to run MCFLIRT, fslmaths, and PyHySCO.")
    return 0


def cmd_apply_fieldmap(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    method = args.method or cfg.preproc.fieldmap_method
    out_path = apply_fieldmap_file(
        method=method,
        epi_path=args.input,
        out_path=args.output,
        fmap_dir=cfg.fmap_dir,
        epi_phase_encoding=cfg.scanner.epi_phase_encoding,
        rt_ref_epi=cfg.rt_ref_epi,
        device=args.device,
        dry_run=not args.execute,
    )
    print(f"Fieldmap-applied EPI: {out_path}")
    if not args.execute:
        print("\nDry run only. Add --execute to apply the fieldmap.")
    return 0


def cmd_mc_volume(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    if args.volume_idx < 1:
        raise ConfigError("--volume-idx must be 1 or greater")
    ref_epi = args.ref or cfg.rt_ref_epi
    if not args.execute:
        print("Motion correction:")
        print(f"input:      {args.input}")
        print(f"reference:  {ref_epi}")
        print(f"output:     {args.output}")
        print(f"volume idx: {args.volume_idx}")
        print("\nDry run only. Add --execute to run RTPSpy volreg.")
        return 0
    result = motion_correct_volume_to_reference(
        ref_epi=ref_epi,
        raw_nii=args.input,
        out_nii=args.output,
        volume_idx=args.volume_idx,
    )
    print(f"Motion-corrected EPI: {result.mc_path}")
    print(f"Motion params: {result.motion}")
    return 0


def _volume_settings_from_args(cfg, args: argparse.Namespace) -> RealtimeVolumeSettings:
    reference_stats = None
    if getattr(args, "reference_scores", None) is not None:
        reference_scores = Path(args.reference_scores)
        reference_stats = load_reference_score_stats(
            reference_scores,
            regression_status_csv=reference_scores.parent / "regression_status_rt.csv",
        )
    event_schedule_path = getattr(args, "event_schedule", None) or cfg.realtime.event_schedule
    event_schedule = (
        EventSchedule.from_path(event_schedule_path)
        if event_schedule_path is not None
        else None
    )
    return RealtimeVolumeSettings(
        run=args.run,
        analysis_space=args.analysis_space or cfg.preproc.analysis_space,
        fieldmap_method=args.method or cfg.preproc.fieldmap_method,
        enable_scoring=not args.no_score,
        enable_original_score=args.enable_original_score,
        decoder_roi_txt=args.decoder_roi_txt or cfg.decoder.roi_txt,
        reference_score_stats=reference_stats,
        norm_ref_volumes=cfg.realtime.voxel_norm_ref_volumes,
        enable_motion_regression=args.enable_motion_regression
        or cfg.realtime.enable_motion_regression,
        skip_first_trs=cfg.realtime.skip_first_trs,
        enable_fd_censor=cfg.realtime.enable_fd_censor,
        fd_threshold=cfg.realtime.fd_threshold,
        enable_dvars_censor=cfg.realtime.enable_dvars_censor,
        dvars_threshold=cfg.realtime.dvars_threshold,
        dvars_warmup=cfg.realtime.dvars_warmup,
        pyhysco_device=args.device,
        use_preloaded_pyhysco=cfg.realtime.use_preloaded_pyhysco,
        save_intermediate_unwarped=cfg.realtime.save_intermediate_unwarped,
        event_schedule=event_schedule,
    )


def _publisher_from_args(args: argparse.Namespace):
    publishers = []
    if getattr(args, "feedback_jsonl", None) is not None:
        publishers.append(JsonlFeedbackPublisher(args.feedback_jsonl))
    if getattr(args, "feedback_latest_json", None) is not None:
        publishers.append(LatestJsonFeedbackPublisher(args.feedback_latest_json))
    if getattr(args, "feedback_udp", None) is not None:
        host, port = _parse_feedback_udp(args.feedback_udp)
        publishers.append(UdpFeedbackPublisher(host, port))
    if not publishers:
        return None
    return CompositeFeedbackPublisher(publishers)


def _parse_feedback_udp(value: str) -> tuple[str, int]:
    if ":" not in value:
        raise ConfigError("--feedback-udp must be HOST:PORT")
    host, port_text = value.rsplit(":", 1)
    host = host.strip()
    if not host:
        raise ConfigError("--feedback-udp host cannot be empty")
    try:
        port = int(port_text)
    except ValueError as exc:
        raise ConfigError("--feedback-udp port must be an integer") from exc
    if port < 1 or port > 65535:
        raise ConfigError("--feedback-udp port must be between 1 and 65535")
    return host, port


def _session_runner_from_args(cfg, args: argparse.Namespace) -> RealtimeSessionRunner:
    return RealtimeSessionRunner(
        cfg,
        _volume_settings_from_args(cfg, args),
        incoming_dir=args.incoming or cfg.paths.incoming_root,
        publisher=_publisher_from_args(args),
    )


def _print_volume_result(result: RealtimeVolumeResult) -> None:
    print("Realtime volume outputs:")
    print(f"raw:       {result.raw_nii}")
    print(f"mc:        {result.mc_nii}")
    print(f"unwarped:  {result.unwarped_nii}")
    print(f"reg:       {result.reg_nii}")
    print(f"score in:  {result.score_input_nii}")
    if result.score_input_orig_nii is not None:
        print(f"orig in:   {result.score_input_orig_nii}")
    if result.fd is not None:
        print(f"FD:        {result.fd}")
        print(f"censor:    FD={result.fd_censor} DVARS={result.dvars_censor}")
        print(f"reg ready: {result.reg_ready}")
    if result.score_raw is not None:
        print(f"score raw: {result.score_raw}")
    if result.score_z is not None:
        print(f"score z:   {result.score_z}")
    if result.event_type is not None:
        print(f"event:     {result.event_type}")


def _print_session_result(result) -> None:
    print(f"Realtime session run: {result.run}")
    print(f"volumes: {len(result.volumes)}")
    for volume in result.volumes:
        print(
            f"vol {volume.volume_idx:05d}: "
            f"raw={volume.raw_nii} mc={volume.mc_nii} "
            f"score_input={volume.score_input_nii}"
        )


def cmd_process_volume(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    if args.volume_idx < 1:
        raise ConfigError("--volume-idx must be 1 or greater")
    processor = RealtimeVolumeProcessor(cfg, _volume_settings_from_args(cfg, args))
    if args.execute:
        result = processor.process_nifti(args.input, args.volume_idx)
    else:
        result = processor.dry_run_outputs(args.volume_idx)
    _print_volume_result(result)
    if not args.execute:
        print("\nDry run only. Add --execute to process the NIfTI volume.")
    return 0


def cmd_process_existing(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    runner = _session_runner_from_args(cfg, args)
    if args.execute:
        result = runner.process_existing(limit=args.limit)
    else:
        result = runner.dry_run_existing(limit=args.limit)
    _print_session_result(result)
    if not args.execute:
        print("\nDry run only. Add --execute to convert/process existing DICOMs.")
    return 0


def cmd_watch(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    runner = _session_runner_from_args(cfg, args)
    settings = runner.settings
    online = RealtimeOnlineRunner(runner, start_scan=args.start_scan)
    if not args.execute:
        count = online.enqueue_existing(limit=args.limit_existing)
        dry = online.drain_ready(max_count=0)
        print("Online watch:")
        print(f"incoming:       {runner.incoming_dir}")
        print(f"run:            {settings.run}")
        print(f"queued existing:{count}")
        print(f"expected scan:  {dry.expected_scan}")
        print(f"pending scans:  {dry.pending_scans}")
        print("\nDry run only. Add --execute to start watchdog.")
        return 0

    print(f"Watching {runner.incoming_dir} for run {settings.run}. Press Ctrl+C to stop.")
    online.watch_forever(
        poll_interval_s=args.poll_interval,
        process_existing_first=args.process_existing_first,
        limit_existing=args.limit_existing,
    )
    return 0


def cmd_convert_dicom(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    parsed = parse_dicom_name(args.input.name)
    if args.run is None:
        if parsed is None:
            raise ConfigError("--run is required when the DICOM name is not parseable")
        run = str(parsed.run_id)
    else:
        run = args.run

    if args.volume_idx is None:
        if parsed is None:
            raise ConfigError("--volume-idx is required when the DICOM name is not parseable")
        volume_idx = parsed.scan
    else:
        volume_idx = args.volume_idx
    if volume_idx < 1:
        raise ConfigError("--volume-idx must be 1 or greater")

    if parsed is not None:
        try:
            requested_run = int(run)
        except ValueError:
            requested_run = None
        if requested_run is not None and parsed.run_id != requested_run:
            raise ConfigError(
                f"DICOM run_id={parsed.run_id} does not match requested --run {run}"
            )

    paths = realtime_run_paths(cfg, run)
    prepared = prepare_realtime_volume_input(
        dicom_path=args.input,
        raw_dir=paths.raw_dir,
        volume_idx=volume_idx,
        dry_run=not args.execute,
    )
    print("DICOM conversion:")
    print(f"dicom:     {args.input}")
    if prepared.parsed_name is not None:
        print(
            "parsed:    "
            f"series={prepared.parsed_name.series_id} "
            f"run={prepared.parsed_name.run_id} "
            f"scan={prepared.parsed_name.scan}"
        )
    print(f"raw NIfTI: {prepared.raw_nii}")
    if not args.execute:
        print("\nDry run only. Add --execute to run dcm2niix.")
    return 0


def cmd_rt(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    steps = run_realtime(cfg, dry_run=True)
    print(format_steps(steps))
    if not args.execute:
        print("\nDry run only. Add --execute to process existing DICOMs or start watching.")
        return 0

    if args.run is None:
        raise ConfigError("--run is required with rt --execute")

    runner = _session_runner_from_args(cfg, args)
    if args.mode == "existing":
        result = runner.process_existing(limit=args.limit)
        print()
        _print_session_result(result)
        return 0

    online = RealtimeOnlineRunner(runner, start_scan=args.start_scan)
    print()
    print(f"Watching {runner.incoming_dir} for run {runner.settings.run}. Press Ctrl+C to stop.")
    online.watch_forever(
        poll_interval_s=args.poll_interval,
        process_existing_first=args.process_existing_first,
        limit_existing=args.limit,
    )
    return 0


def cmd_trial_scores(args: argparse.Namespace) -> int:
    reference_stats = None
    if args.reference_scores is not None:
        reference_stats = load_reference_score_stats(args.reference_scores)
    rows = aggregate_trial_scores(
        scores_csv=args.scores,
        event_schedule=EventSchedule.from_path(args.event_schedule),
        event_types=tuple(args.event_type or ["scans"]),
        score_column=args.score_column,
        reference_stats=reference_stats,
        require_reg_ready=not args.include_not_ready,
    )
    write_trial_scores(args.output, rows)
    print(f"Wrote {len(rows)} trial scores to {args.output}")
    return 0


def cmd_make_event_schedule(args: argparse.Namespace) -> int:
    if args.n_trials < 1:
        raise ConfigError("--n-trials must be 1 or greater")
    if args.iti_trs + args.cue_trs + args.scans_trs + args.delay_trs + args.feedback_trs <= 0:
        raise ConfigError("At least one per-trial duration must be greater than zero")
    schedule = build_trial_event_schedule(
        n_trials=args.n_trials,
        baseline_trs=args.baseline_trs,
        iti_trs=args.iti_trs,
        cue_trs=args.cue_trs,
        scans_trs=args.scans_trs,
        delay_trs=args.delay_trs,
        feedback_trs=args.feedback_trs,
        skip_first_trs=args.skip_first_trs,
        start_volume=args.start_volume,
    )
    write_event_schedule_csv(args.output, schedule)
    print(f"Wrote {len(schedule.windows)} event windows to {args.output}")
    return 0


def cmd_validate_outputs(args: argparse.Namespace) -> int:
    extras = []
    for item in args.extra:
        if "=" not in item:
            raise ConfigError("--extra must be LABEL=relative/path")
        label, relative_path = item.split("=", 1)
        label = label.strip()
        relative_path = relative_path.strip()
        if not label or not relative_path:
            raise ConfigError("--extra must be LABEL=relative/path")
        extras.append((label, relative_path))
    rows = compare_validation_outputs(
        old_root=args.old_root,
        new_root=args.new_root,
        run=args.run,
        volumes=args.volume,
        extra=extras,
    )
    if args.output_csv is not None:
        write_validation_csv(args.output_csv, rows)
    if args.output_json is not None:
        write_validation_json(args.output_json, rows)
    print(format_validation_rows(rows))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="decnef", description="DecNef realtime fMRI toolkit")
    sub = parser.add_subparsers(dest="cmd", required=True)

    init_p = sub.add_parser("init", help="Create a starter config.")
    init_p.add_argument(
        "path",
        nargs="?",
        default=".",
        help="Folder where config should be created.",
    )
    init_p.add_argument("--force", action="store_true", help="Overwrite existing config.")
    init_p.add_argument(
        "--template",
        default="basic",
        help="Experiment template name. Run `decnef templates` to list options.",
    )
    init_p.add_argument(
        "--with-schedule",
        action="store_true",
        help="Also create events.csv when the selected template defines one.",
    )
    init_p.set_defaults(func=cmd_init)

    templates_p = sub.add_parser("templates", help="List or print experiment templates.")
    templates_p.add_argument("--name", default=None, help="Print config for one template.")
    templates_p.set_defaults(func=cmd_templates)

    workflow_p = sub.add_parser("workflow", help="Print command workflow for a template.")
    workflow_p.add_argument("--template", default="basic")
    workflow_p.add_argument("--config", type=Path, default=Path("decnef_config.yml"))
    workflow_p.add_argument("--run", default="1")
    workflow_p.add_argument("--event-schedule", type=Path, default=None)
    workflow_p.add_argument("--feedback-dir", type=Path, default=Path("feedback"))
    workflow_p.set_defaults(func=cmd_workflow)

    env_p = sub.add_parser("check-env", help="Check Python packages and external tools.")
    env_p.add_argument(
        "--scope",
        choices=["preproc", "realtime"],
        default=None,
        help="Only check tools needed for one scope.",
    )
    env_p.set_defaults(func=cmd_check_env)

    data_p = sub.add_parser("check-data", help="Check files referenced by config.")
    _add_config_arg(data_p)
    data_p.set_defaults(func=cmd_check_data)

    inspect_p = sub.add_parser("inspect", help="Print resolved paths and pipeline steps.")
    _add_config_arg(inspect_p)
    inspect_p.set_defaults(func=cmd_inspect)

    preproc_p = sub.add_parser("preproc", help="Run or print offline preprocessing plan.")
    _add_config_arg(preproc_p)
    preproc_p.add_argument("--execute", action="store_true", help="Run execution adapters.")
    preproc_p.add_argument("--force", action="store_true", help="Rebuild existing outputs.")
    preproc_p.set_defaults(func=cmd_preproc)

    fmap_p = sub.add_parser("prepare-fieldmap", help="Prepare AP/PA fieldmap assets.")
    _add_config_arg(fmap_p)
    fmap_p.add_argument(
        "--execute",
        action="store_true",
        help="Run MCFLIRT, fslmaths, and PyHySCO.",
    )
    fmap_p.add_argument(
        "--force",
        action="store_true",
        help="Rebuild outputs even if they look current.",
    )
    fmap_p.set_defaults(func=cmd_prepare_fieldmap)

    apply_fmap_p = sub.add_parser("apply-fieldmap", help="Apply prepared fieldmap to one EPI file.")
    _add_config_arg(apply_fmap_p)
    apply_fmap_p.add_argument(
        "--input",
        required=True,
        type=Path,
        help="Motion-corrected EPI NIfTI.",
    )
    apply_fmap_p.add_argument(
        "--output",
        required=True,
        type=Path,
        help="Output unwarped EPI NIfTI.",
    )
    apply_fmap_p.add_argument("--method", choices=["pyhysco", "ants"], default=None)
    apply_fmap_p.add_argument("--device", default=None, help="PyTorch device for PyHySCO apply.")
    apply_fmap_p.add_argument("--execute", action="store_true", help="Apply the fieldmap.")
    apply_fmap_p.set_defaults(func=cmd_apply_fieldmap)

    mc_p = sub.add_parser("mc-volume", help="Motion-correct one EPI volume to the RT reference.")
    _add_config_arg(mc_p)
    mc_p.add_argument("--input", required=True, type=Path, help="Raw incoming EPI NIfTI.")
    mc_p.add_argument(
        "--output",
        required=True,
        type=Path,
        help="Output motion-corrected EPI NIfTI.",
    )
    mc_p.add_argument("--ref", type=Path, default=None, help="Override RT reference EPI.")
    mc_p.add_argument(
        "--volume-idx",
        type=int,
        default=1,
        help="1-based volume index for motion logs.",
    )
    mc_p.add_argument("--execute", action="store_true", help="Run RTPSpy volreg.")
    mc_p.set_defaults(func=cmd_mc_volume)

    proc_vol_p = sub.add_parser(
        "process-volume",
        help="Run or print one full realtime volume processing step.",
    )
    _add_config_arg(proc_vol_p)
    proc_vol_p.add_argument("--input", required=True, type=Path, help="Raw single-volume NIfTI.")
    proc_vol_p.add_argument("--run", default="001", help="Run folder under func/.")
    proc_vol_p.add_argument("--volume-idx", type=int, default=1, help="1-based volume index.")
    proc_vol_p.add_argument("--analysis-space", choices=["epi", "t1", "mni"], default=None)
    proc_vol_p.add_argument("--method", choices=["pyhysco", "ants"], default=None)
    proc_vol_p.add_argument("--device", default=None, help="PyTorch device for PyHySCO apply.")
    proc_vol_p.add_argument("--decoder-roi-txt", type=Path, default=None)
    proc_vol_p.add_argument("--reference-scores", type=Path, default=None)
    proc_vol_p.add_argument("--event-schedule", type=Path, default=None)
    proc_vol_p.add_argument("--enable-original-score", action="store_true")
    proc_vol_p.add_argument("--enable-motion-regression", action="store_true")
    proc_vol_p.add_argument("--no-score", action="store_true")
    proc_vol_p.add_argument("--execute", action="store_true", help="Process the NIfTI volume.")
    proc_vol_p.set_defaults(func=cmd_process_volume)

    existing_p = sub.add_parser(
        "process-existing",
        help="Process existing DICOMs for one run in scan order.",
    )
    _add_config_arg(existing_p)
    existing_p.add_argument("--run", required=True, help="DICOM run/block id to process.")
    existing_p.add_argument(
        "--incoming",
        type=Path,
        default=None,
        help="Override incoming DICOM dir.",
    )
    existing_p.add_argument("--limit", type=int, default=None, help="Limit number of scans.")
    existing_p.add_argument("--analysis-space", choices=["epi", "t1", "mni"], default=None)
    existing_p.add_argument("--method", choices=["pyhysco", "ants"], default=None)
    existing_p.add_argument("--device", default=None, help="PyTorch device for PyHySCO apply.")
    existing_p.add_argument("--decoder-roi-txt", type=Path, default=None)
    existing_p.add_argument("--reference-scores", type=Path, default=None)
    existing_p.add_argument("--event-schedule", type=Path, default=None)
    existing_p.add_argument("--enable-original-score", action="store_true")
    existing_p.add_argument("--enable-motion-regression", action="store_true")
    existing_p.add_argument("--no-score", action="store_true")
    existing_p.add_argument("--feedback-jsonl", type=Path, default=None)
    existing_p.add_argument("--feedback-latest-json", type=Path, default=None)
    existing_p.add_argument("--feedback-udp", default=None, help="Send feedback JSON to HOST:PORT.")
    existing_p.add_argument("--execute", action="store_true", help="Run conversion and processing.")
    existing_p.set_defaults(func=cmd_process_existing)

    watch_p = sub.add_parser(
        "watch",
        help="Watch incoming DICOMs for one run and process them in order.",
    )
    _add_config_arg(watch_p)
    watch_p.add_argument("--run", required=True, help="DICOM run/block id to process.")
    watch_p.add_argument("--incoming", type=Path, default=None, help="Override incoming DICOM dir.")
    watch_p.add_argument("--start-scan", type=int, default=1, help="First expected scan number.")
    watch_p.add_argument("--limit-existing", type=int, default=None)
    watch_p.add_argument("--process-existing-first", action="store_true")
    watch_p.add_argument("--poll-interval", type=float, default=0.1)
    watch_p.add_argument("--analysis-space", choices=["epi", "t1", "mni"], default=None)
    watch_p.add_argument("--method", choices=["pyhysco", "ants"], default=None)
    watch_p.add_argument("--device", default=None, help="PyTorch device for PyHySCO apply.")
    watch_p.add_argument("--decoder-roi-txt", type=Path, default=None)
    watch_p.add_argument("--reference-scores", type=Path, default=None)
    watch_p.add_argument("--event-schedule", type=Path, default=None)
    watch_p.add_argument("--enable-original-score", action="store_true")
    watch_p.add_argument("--enable-motion-regression", action="store_true")
    watch_p.add_argument("--no-score", action="store_true")
    watch_p.add_argument("--feedback-jsonl", type=Path, default=None)
    watch_p.add_argument("--feedback-latest-json", type=Path, default=None)
    watch_p.add_argument("--feedback-udp", default=None, help="Send feedback JSON to HOST:PORT.")
    watch_p.add_argument("--execute", action="store_true", help="Start online watchdog.")
    watch_p.set_defaults(func=cmd_watch)

    dicom_p = sub.add_parser("convert-dicom", help="Convert one incoming DICOM to raw NIfTI.")
    _add_config_arg(dicom_p)
    dicom_p.add_argument("--input", required=True, type=Path, help="Incoming DICOM path.")
    dicom_p.add_argument("--run", default=None, help="Run folder under func/.")
    dicom_p.add_argument(
        "--volume-idx",
        type=int,
        default=None,
        help="1-based volume index; defaults to parsed DICOM scan.",
    )
    dicom_p.add_argument("--execute", action="store_true", help="Run dcm2niix.")
    dicom_p.set_defaults(func=cmd_convert_dicom)

    rt_p = sub.add_parser("rt", help="Run or print realtime processing plan.")
    _add_config_arg(rt_p)
    rt_p.add_argument(
        "--mode",
        choices=["watch", "existing"],
        default="watch",
        help="Run online watching or process existing DICOMs once.",
    )
    rt_p.add_argument("--run", default=None, help="DICOM run/block id to process.")
    rt_p.add_argument("--incoming", type=Path, default=None, help="Override incoming DICOM dir.")
    rt_p.add_argument("--limit", type=int, default=None, help="Limit existing scans.")
    rt_p.add_argument("--start-scan", type=int, default=1, help="First expected scan number.")
    rt_p.add_argument("--process-existing-first", action="store_true")
    rt_p.add_argument("--poll-interval", type=float, default=0.1)
    rt_p.add_argument("--analysis-space", choices=["epi", "t1", "mni"], default=None)
    rt_p.add_argument("--method", choices=["pyhysco", "ants"], default=None)
    rt_p.add_argument("--device", default=None, help="PyTorch device for PyHySCO apply.")
    rt_p.add_argument("--decoder-roi-txt", type=Path, default=None)
    rt_p.add_argument("--reference-scores", type=Path, default=None)
    rt_p.add_argument("--event-schedule", type=Path, default=None)
    rt_p.add_argument("--enable-original-score", action="store_true")
    rt_p.add_argument("--enable-motion-regression", action="store_true")
    rt_p.add_argument("--no-score", action="store_true")
    rt_p.add_argument("--feedback-jsonl", type=Path, default=None)
    rt_p.add_argument("--feedback-latest-json", type=Path, default=None)
    rt_p.add_argument("--feedback-udp", default=None, help="Send feedback JSON to HOST:PORT.")
    rt_p.add_argument("--execute", action="store_true", help="Run execution adapters.")
    rt_p.set_defaults(func=cmd_rt)

    trial_p = sub.add_parser("trial-scores", help="Aggregate per-volume scores by trial.")
    trial_p.add_argument("--scores", required=True, type=Path, help="Run scores.csv path.")
    trial_p.add_argument(
        "--event-schedule",
        required=True,
        type=Path,
        help="CSV/JSON schedule with trial windows.",
    )
    trial_p.add_argument("--output", required=True, type=Path, help="Output trial_scores.csv.")
    trial_p.add_argument(
        "--event-type",
        action="append",
        default=None,
        help="Event type to average; repeat to combine types.",
    )
    trial_p.add_argument("--score-column", default="score_raw")
    trial_p.add_argument("--reference-scores", type=Path, default=None)
    trial_p.add_argument(
        "--include-not-ready",
        action="store_true",
        help="Use score rows even when reg_ready is false or missing.",
    )
    trial_p.set_defaults(func=cmd_trial_scores)

    schedule_p = sub.add_parser(
        "make-event-schedule",
        help="Create an NF-style event schedule CSV from timing parameters.",
    )
    schedule_p.add_argument("--output", required=True, type=Path)
    schedule_p.add_argument("--n-trials", required=True, type=int)
    schedule_p.add_argument("--baseline-trs", type=int, default=0)
    schedule_p.add_argument("--iti-trs", type=int, default=0)
    schedule_p.add_argument("--cue-trs", type=int, default=0)
    schedule_p.add_argument("--scans-trs", type=int, default=0)
    schedule_p.add_argument("--delay-trs", type=int, default=0)
    schedule_p.add_argument("--feedback-trs", type=int, default=0)
    schedule_p.add_argument("--skip-first-trs", type=int, default=0)
    schedule_p.add_argument("--start-volume", type=int, default=1)
    schedule_p.set_defaults(func=cmd_make_event_schedule)

    validate_p = sub.add_parser(
        "validate-outputs",
        help="Compare old and new DecNef output folders for validation.",
    )
    validate_p.add_argument("--old-root", required=True, type=Path)
    validate_p.add_argument("--new-root", required=True, type=Path)
    validate_p.add_argument("--run", default=None, help="Realtime run folder to compare.")
    validate_p.add_argument(
        "--volume",
        action="append",
        type=int,
        default=[],
        help="Realtime volume number to compare; repeat for multiple volumes.",
    )
    validate_p.add_argument(
        "--extra",
        action="append",
        default=[],
        help="Additional comparison as LABEL=relative/path.",
    )
    validate_p.add_argument("--output-csv", type=Path, default=None)
    validate_p.add_argument("--output-json", type=Path, default=None)
    validate_p.set_defaults(func=cmd_validate_outputs)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except ConfigError as exc:
        print(f"Config error: {exc}")
        return 2
