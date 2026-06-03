from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

from decnef.io import parse_dicom_name
from decnef.realtime.session import DICOMVolume, RealtimeSessionRunner, _coerce_run_id
from decnef.realtime.volume import RealtimeVolumeResult


@dataclass
class OnlineDrainResult:
    processed: list[RealtimeVolumeResult] = field(default_factory=list)
    pending_scans: list[int] = field(default_factory=list)
    expected_scan: int | None = None


class RealtimeOnlineRunner:
    """
    Ordered online queue for incoming DICOM files.

    The queue accepts events in any order but only processes the current expected
    scan. This protects stateful motion/QC/regression from out-of-order updates.
    """

    def __init__(
        self,
        runner: RealtimeSessionRunner,
        *,
        start_scan: int | None = 1,
    ) -> None:
        self.runner = runner
        self.expected_scan = start_scan
        self.pending: dict[int, DICOMVolume] = {}
        self.processed_scans: set[int] = set()

    def enqueue(self, dicom_path: Path) -> bool:
        parsed = parse_dicom_name(Path(dicom_path).name)
        if parsed is None:
            return False
        run_id = _coerce_run_id(self.runner.settings.run)
        if run_id is not None and parsed.run_id != run_id:
            return False
        if parsed.scan in self.processed_scans:
            return False
        if self.expected_scan is not None and parsed.scan < self.expected_scan:
            return False
        self.pending[parsed.scan] = DICOMVolume(Path(dicom_path), parsed)
        return True

    def drain_ready(self, *, max_count: int | None = None) -> OnlineDrainResult:
        processed: list[RealtimeVolumeResult] = []
        while self.pending and (max_count is None or len(processed) < max_count):
            if self.expected_scan is None:
                self.expected_scan = min(self.pending)
            item = self.pending.pop(self.expected_scan, None)
            if item is None:
                break
            result = self.runner.process_dicom(item.dicom_path)
            processed.append(result)
            self.processed_scans.add(item.volume_idx)
            self.expected_scan = item.volume_idx + 1
        return OnlineDrainResult(
            processed=processed,
            pending_scans=sorted(self.pending),
            expected_scan=self.expected_scan,
        )

    def enqueue_existing(self, *, limit: int | None = None) -> int:
        count = 0
        for item in self.runner.discover(limit=limit):
            if self.enqueue(item.dicom_path):
                count += 1
        return count

    def watch_forever(
        self,
        *,
        poll_interval_s: float = 0.1,
        process_existing_first: bool = False,
        limit_existing: int | None = None,
    ) -> None:
        try:
            from watchdog.events import FileSystemEventHandler
            from watchdog.observers import Observer
        except ModuleNotFoundError as exc:
            raise RuntimeError(
                "watchdog is required for online watching. Install the realtime environment."
            ) from exc

        online_runner = self

        class Handler(FileSystemEventHandler):
            def on_closed(self, event) -> None:
                if not event.is_directory:
                    online_runner.enqueue(Path(event.src_path))

            def on_created(self, event) -> None:
                if not event.is_directory:
                    online_runner.enqueue(Path(event.src_path))

        if process_existing_first:
            self.enqueue_existing(limit=limit_existing)
            self.drain_ready()

        observer = Observer()
        observer.schedule(Handler(), str(self.runner.incoming_dir), recursive=False)
        observer.start()
        try:
            while True:
                self.drain_ready()
                time.sleep(poll_interval_s)
        finally:
            observer.stop()
            observer.join()
