from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


class ConfigError(ValueError):
    """Raised when a DecNef config is missing required values or is inconsistent."""


@dataclass(frozen=True)
class PathsConfig:
    data_root: Path
    incoming_root: Path
    output_root: Path
    decoder: Path
    t1: Path | None = None
    ap: Path | None = None
    pa: Path | None = None
    pyhysco_src: Path | None = None


@dataclass(frozen=True)
class ScannerConfig:
    tr: float
    epi_phase_encoding: str = "PA"

    def __post_init__(self) -> None:
        pe = self.epi_phase_encoding.upper()
        if pe not in {"AP", "PA"}:
            raise ConfigError("scanner.epi_phase_encoding must be AP or PA")
        object.__setattr__(self, "epi_phase_encoding", pe)


@dataclass(frozen=True)
class PreprocConfig:
    fieldmap_method: str = "pyhysco"
    motion_reference: str = "first_run_mean"
    analysis_space: str = "t1"
    use_mni: bool = False

    def __post_init__(self) -> None:
        method = self.fieldmap_method.lower()
        if method not in {"pyhysco", "ants"}:
            raise ConfigError("preproc.fieldmap_method must be pyhysco or ants")
        space = self.analysis_space.lower()
        if space not in {"epi", "t1", "mni"}:
            raise ConfigError("preproc.analysis_space must be epi, t1, or mni")
        object.__setattr__(self, "fieldmap_method", method)
        object.__setattr__(self, "analysis_space", space)


@dataclass(frozen=True)
class RealtimeConfig:
    skip_first_trs: int = 0
    use_preloaded_pyhysco: bool = True
    save_intermediate_unwarped: bool = True
    event_schedule: Path | None = None
    pipeline_engine: str = "parallel_ordered"
    voxel_norm_ref_volumes: int = 1
    enable_motion_regression: bool = False
    enable_fd_censor: bool = False
    fd_threshold: float = 0.3
    enable_dvars_censor: bool = False
    dvars_threshold: float = 3.0
    dvars_warmup: int = 20

    def __post_init__(self) -> None:
        object.__setattr__(self, "skip_first_trs", max(0, int(self.skip_first_trs)))
        object.__setattr__(
            self,
            "voxel_norm_ref_volumes",
            max(1, int(self.voxel_norm_ref_volumes)),
        )
        object.__setattr__(self, "dvars_warmup", max(1, int(self.dvars_warmup)))


@dataclass(frozen=True)
class DecoderConfig:
    kind: str = "dot_product"
    mask: Path | None = None
    roi_txt: Path | None = None

    def __post_init__(self) -> None:
        kind = self.kind.lower()
        if kind != "dot_product":
            raise ConfigError("Only decoder.kind=dot_product is supported in this scaffold")
        object.__setattr__(self, "kind", kind)


@dataclass(frozen=True)
class DecnefConfig:
    subject: str
    session: str
    paths: PathsConfig
    scanner: ScannerConfig
    preproc: PreprocConfig = field(default_factory=PreprocConfig)
    realtime: RealtimeConfig = field(default_factory=RealtimeConfig)
    decoder: DecoderConfig = field(default_factory=DecoderConfig)

    @property
    def subject_session_dir(self) -> Path:
        return self.paths.output_root / self.subject / self.session

    @property
    def trans_dir(self) -> Path:
        return self.subject_session_dir / "func" / "trans"

    @property
    def fmap_dir(self) -> Path:
        return self.subject_session_dir / "fmap"

    @property
    def rt_ref_epi(self) -> Path:
        return self.trans_dir / "rt_ref_epi.nii"

    @property
    def pyhysco_fieldmap(self) -> Path:
        return self.fmap_dir / "pyhysco_epi-EstFieldMap.nii"


def _path(value: Any, base: Path | None = None) -> Path:
    if value is None:
        raise ConfigError("Path value cannot be null")
    path = Path(str(value)).expanduser()
    if base is not None and not path.is_absolute():
        path = base / path
    return path


def _optional_path(value: Any, base: Path | None = None) -> Path | None:
    if value in (None, ""):
        return None
    return _path(value, base=base)


def _section(data: dict[str, Any], name: str) -> dict[str, Any]:
    section = data.get(name)
    if not isinstance(section, dict):
        raise ConfigError(f"Missing required section: {name}")
    return section


def config_from_mapping(data: dict[str, Any], *, base_dir: Path | None = None) -> DecnefConfig:
    subject = str(data.get("subject", "")).strip()
    session = str(data.get("session", "")).strip()
    if not subject:
        raise ConfigError("Missing required value: subject")
    if not session:
        raise ConfigError("Missing required value: session")

    paths_data = _section(data, "paths")
    scanner_data = _section(data, "scanner")
    paths = PathsConfig(
        data_root=_path(paths_data.get("data_root"), base_dir),
        incoming_root=_path(paths_data.get("incoming_root"), base_dir),
        output_root=_path(paths_data.get("output_root"), base_dir),
        decoder=_path(paths_data.get("decoder"), base_dir),
        t1=_optional_path(paths_data.get("t1"), base_dir),
        ap=_optional_path(paths_data.get("ap"), base_dir),
        pa=_optional_path(paths_data.get("pa"), base_dir),
        pyhysco_src=_optional_path(paths_data.get("pyhysco_src"), base_dir),
    )

    preproc_data = data.get("preproc", {}) or {}
    realtime_data = data.get("realtime", {}) or {}
    decoder_data = data.get("decoder", {}) or {}

    return DecnefConfig(
        subject=subject,
        session=session,
        paths=paths,
        scanner=ScannerConfig(
            tr=float(scanner_data.get("tr")),
            epi_phase_encoding=str(scanner_data.get("epi_phase_encoding", "PA")),
        ),
        preproc=PreprocConfig(
            fieldmap_method=str(preproc_data.get("fieldmap_method", "pyhysco")),
            motion_reference=str(preproc_data.get("motion_reference", "first_run_mean")),
            analysis_space=str(preproc_data.get("analysis_space", "t1")),
            use_mni=bool(preproc_data.get("use_mni", False)),
        ),
        realtime=RealtimeConfig(
            skip_first_trs=int(realtime_data.get("skip_first_trs", 0)),
            use_preloaded_pyhysco=bool(realtime_data.get("use_preloaded_pyhysco", True)),
            save_intermediate_unwarped=bool(
                realtime_data.get("save_intermediate_unwarped", True)
            ),
            event_schedule=_optional_path(realtime_data.get("event_schedule"), base_dir),
            pipeline_engine=str(realtime_data.get("pipeline_engine", "parallel_ordered")),
            voxel_norm_ref_volumes=int(realtime_data.get("voxel_norm_ref_volumes", 1)),
            enable_motion_regression=bool(
                realtime_data.get("enable_motion_regression", False)
            ),
            enable_fd_censor=bool(realtime_data.get("enable_fd_censor", False)),
            fd_threshold=float(realtime_data.get("fd_threshold", 0.3)),
            enable_dvars_censor=bool(realtime_data.get("enable_dvars_censor", False)),
            dvars_threshold=float(realtime_data.get("dvars_threshold", 3.0)),
            dvars_warmup=int(realtime_data.get("dvars_warmup", 20)),
        ),
        decoder=DecoderConfig(
            kind=str(decoder_data.get("kind", "dot_product")),
            mask=_optional_path(decoder_data.get("mask"), base_dir),
            roi_txt=_optional_path(decoder_data.get("roi_txt"), base_dir),
        ),
    )


def load_config(path: Path) -> DecnefConfig:
    try:
        import yaml
    except ModuleNotFoundError as exc:
        raise ConfigError(
            "PyYAML is required to read config files. Install with `pip install PyYAML`."
        ) from exc

    path = Path(path)
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        raise ConfigError(f"Config file did not contain a mapping: {path}")
    return config_from_mapping(data, base_dir=path.parent)


def template_config_text() -> str:
    return """subject: sub-001
session: day-01

paths:
  data_root: /data/decnef/raw
  incoming_root: /scanner/incoming
  output_root: /data/decnef/derivatives
  decoder: /data/decnef/decoders/target_mvp.nii
  t1: anat/T1.nii.gz
  ap: fmap/AP.nii.gz
  pa: fmap/PA.nii.gz
  pyhysco_src: /opt/PyHySCO-main/src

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
"""
