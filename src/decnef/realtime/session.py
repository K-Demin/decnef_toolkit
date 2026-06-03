from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from decnef.config import DecnefConfig
from decnef.io import ParsedDICOMName, parse_dicom_name, prepare_realtime_volume_input
from decnef.realtime.feedback import FeedbackPublisher
from decnef.realtime.metadata import merge_session_metadata, realtime_session_metadata
from decnef.realtime.volume import (
    RealtimeVolumeProcessor,
    RealtimeVolumeResult,
    RealtimeVolumeSettings,
)


@dataclass(frozen=True)
class DICOMVolume:
    dicom_path: Path
    parsed_name: ParsedDICOMName

    @property
    def volume_idx(self) -> int:
        return self.parsed_name.scan


@dataclass(frozen=True)
class RealtimeSessionResult:
    run: str
    volumes: list[RealtimeVolumeResult]


def discover_existing_dicoms(
    incoming_dir: Path,
    *,
    run: str | int | None = None,
) -> list[DICOMVolume]:
    run_id = _coerce_run_id(run)
    volumes: list[DICOMVolume] = []
    for path in sorted(Path(incoming_dir).glob("*.dcm")):
        parsed = parse_dicom_name(path.name)
        if parsed is None:
            continue
        if run_id is not None and parsed.run_id != run_id:
            continue
        volumes.append(DICOMVolume(dicom_path=path, parsed_name=parsed))
    return sorted(volumes, key=lambda item: item.parsed_name.scan)


class RealtimeSessionRunner:
    """
    Process existing DICOM files for one run in scan order.

    This keeps stateful pieces such as RTPSpy volreg, FD, DVARS, normalization,
    and optional regression alive across volumes.
    """

    def __init__(
        self,
        cfg: DecnefConfig,
        settings: RealtimeVolumeSettings,
        *,
        incoming_dir: Path | None = None,
        publisher: FeedbackPublisher | None = None,
    ) -> None:
        self.cfg = cfg
        self.settings = settings
        self.incoming_dir = Path(incoming_dir or cfg.paths.incoming_root)
        self.publisher = publisher
        self.processor = RealtimeVolumeProcessor(cfg, settings)
        self._metadata_written = False

    def discover(self, *, limit: int | None = None) -> list[DICOMVolume]:
        items = discover_existing_dicoms(self.incoming_dir, run=self.settings.run)
        return items[:limit] if limit is not None else items

    def dry_run_existing(self, *, limit: int | None = None) -> RealtimeSessionResult:
        outputs = [
            self.processor.dry_run_outputs(item.volume_idx)
            for item in self.discover(limit=limit)
        ]
        return RealtimeSessionResult(run=self.settings.run, volumes=outputs)

    def process_existing(self, *, limit: int | None = None) -> RealtimeSessionResult:
        self.write_session_metadata(mode="existing")
        outputs: list[RealtimeVolumeResult] = []
        for item in self.discover(limit=limit):
            outputs.append(self.process_dicom(item.dicom_path))
        return RealtimeSessionResult(run=self.settings.run, volumes=outputs)

    def process_dicom(self, dicom_path: Path) -> RealtimeVolumeResult:
        if not self._metadata_written:
            self.write_session_metadata(mode="online")
        parsed = parse_dicom_name(Path(dicom_path).name)
        if parsed is None:
            raise ValueError(f"DICOM filename is not parseable: {dicom_path}")
        expected_run = _coerce_run_id(self.settings.run)
        if expected_run is not None and parsed.run_id != expected_run:
            raise ValueError(
                f"DICOM run_id={parsed.run_id} does not match runner run={self.settings.run}"
            )
        prepared = prepare_realtime_volume_input(
            dicom_path=Path(dicom_path),
            raw_dir=self.processor.paths.raw_dir,
            volume_idx=parsed.scan,
        )
        result = self.processor.process_nifti(prepared.raw_nii, parsed.scan)
        if self.publisher is not None:
            self.publisher.publish(result)
        return result

    def write_session_metadata(self, *, mode: str) -> None:
        merge_session_metadata(
            self.processor.paths.session_metadata_file,
            realtime_session_metadata(
                cfg=self.cfg,
                settings=self.settings,
                incoming_dir=self.incoming_dir,
                mode=mode,
            ),
        )
        self._metadata_written = True


def _coerce_run_id(run: str | int | None) -> int | None:
    if run is None:
        return None
    try:
        return int(run)
    except (TypeError, ValueError):
        return None
