from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

from decnef.external import run_command
from decnef.io.nifti import ensure_dir, prefer_uncompressed_nifti


@dataclass(frozen=True)
class ParsedDICOMName:
    series_id: int
    run_id: int
    scan: int


@dataclass(frozen=True)
class PreparedVolumeInput:
    raw_nii: Path
    timestamp: float
    parsed_name: ParsedDICOMName | None = None


def parse_dicom_name(name: str) -> ParsedDICOMName | None:
    """
    Parse Siemens-like DICOM names such as 001_000004_000003.dcm.

    Returns series_id=1, run_id=4, scan=3 for that example.
    """
    stem = Path(name).stem
    parts = stem.split("_")
    if len(parts) != 3:
        return None
    try:
        return ParsedDICOMName(
            series_id=int(parts[0]),
            run_id=int(parts[1]),
            scan=int(parts[2]),
        )
    except ValueError:
        return None


def convert_dicom_to_nifti(
    *,
    dicom_path: Path,
    output_dir: Path,
    output_stem: str,
    attempts: int = 3,
    retry_delay_s: float = 0.2,
    dry_run: bool = False,
) -> Path:
    output_dir = Path(output_dir) if dry_run else ensure_dir(Path(output_dir))
    expected = prefer_uncompressed_nifti(output_dir / f"{output_stem}.nii")
    if expected.exists() or dry_run:
        return expected

    for attempt in range(max(1, int(attempts))):
        run_command(
            [
                "dcm2niix",
                "-z",
                "n",
                "-s",
                "y",
                "-a",
                "y",
                "-b",
                "n",
                "-v",
                "0",
                "-f",
                output_stem,
                "-o",
                str(output_dir),
                str(dicom_path),
            ]
        )
        produced = sorted(output_dir.glob(f"{output_stem}*.nii*"))
        if produced:
            exact = prefer_uncompressed_nifti(output_dir / f"{output_stem}.nii")
            return exact if exact.exists() else produced[0]
        if attempt < attempts - 1:
            time.sleep(retry_delay_s)

    raise FileNotFoundError(
        f"dcm2niix did not produce {output_stem}.nii in {output_dir} from {dicom_path}"
    )


def prepare_realtime_volume_input(
    *,
    dicom_path: Path,
    raw_dir: Path,
    volume_idx: int,
    dry_run: bool = False,
) -> PreparedVolumeInput:
    timestamp = time.time()
    raw_nii = convert_dicom_to_nifti(
        dicom_path=dicom_path,
        output_dir=raw_dir,
        output_stem=f"vol_{volume_idx:05d}",
        dry_run=dry_run,
    )
    return PreparedVolumeInput(
        raw_nii=raw_nii,
        timestamp=timestamp,
        parsed_name=parse_dicom_name(Path(dicom_path).name),
    )
