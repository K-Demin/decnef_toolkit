from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

import numpy as np


DEFAULT_SPECS: tuple[tuple[str, str], ...] = (
    ("rt_ref_epi", "func/trans/rt_ref_epi.nii"),
    ("rt_ref_epi_mask", "func/trans/rt_ref_epi_mask.nii"),
    ("ap_mc", "fmap/AP_mc.nii.gz"),
    ("pa_mc", "fmap/PA_mc.nii.gz"),
    ("ap_mean", "fmap/AP_mean.nii"),
    ("pa_mean", "fmap/PA_mean.nii"),
    ("pyhysco_fieldmap", "fmap/pyhysco_epi-EstFieldMap.nii"),
    ("epi_unwarped_mean", "func/trans/epi_unwarped_mean.nii"),
    ("epi_mask_mean", "func/trans/epi_mask_mean.nii"),
    ("wm_mask", "func/trans/rt_WM_mask.nii"),
    ("vent_mask", "func/trans/rt_Vent_mask.nii"),
    ("epi2t1_warped", "func/trans/epi2t1_Warped.nii"),
    ("epi2t1_inverse_warped", "func/trans/epi2t1_InverseWarped.nii"),
    ("epi_in_mni", "func/trans/epi_in_MNI.nii"),
)

RUN_SPECS: tuple[tuple[str, str], ...] = (
    ("scores", "func/{run}/scores.csv"),
    ("scores_z", "func/{run}/scores_z.csv"),
    ("motion_rt", "func/{run}/motion_rt.1D"),
    ("fd_rt", "func/{run}/fd_rt.csv"),
    ("dvars_rt", "func/{run}/dvars_rt.csv"),
    ("regression_status_rt", "func/{run}/regression_status_rt.csv"),
    ("session_metadata", "func/{run}/session_metadata.json"),
)

VOLUME_SPECS: tuple[tuple[str, str], ...] = (
    ("raw", "func/{run}/raw/vol_{volume:05d}.nii"),
    ("mc", "func/{run}/mc/vol_{volume:05d}_mc.nii"),
    ("unwarped", "func/{run}/unwarped/vol_{volume:05d}_mc_uw.nii"),
    ("reg", "func/{run}/reg/vol_{volume:05d}_reg.nii"),
    ("t1", "func/{run}/t1/vol_{volume:05d}_t1.nii"),
    ("mni", "func/{run}/mni/vol_{volume:05d}_mni.nii"),
)


@dataclass(frozen=True)
class ComparisonRow:
    label: str
    relative_path: str
    old_exists: bool
    new_exists: bool
    status: str
    old_shape: str = ""
    new_shape: str = ""
    affine_max_abs_diff: float | None = None
    data_mean_abs_diff: float | None = None
    data_rmse: float | None = None
    data_corr: float | None = None
    numeric_max_abs_diff: float | None = None
    old_size: int | None = None
    new_size: int | None = None
    old_sha256: str = ""
    new_sha256: str = ""
    note: str = ""


def compare_validation_outputs(
    *,
    old_root: Path,
    new_root: Path,
    run: str | None = None,
    volumes: Iterable[int] = (),
    extra: Iterable[tuple[str, str]] = (),
) -> list[ComparisonRow]:
    specs = list(DEFAULT_SPECS)
    if run is not None:
        specs.extend((label, rel.format(run=run)) for label, rel in RUN_SPECS)
        for volume in volumes:
            specs.extend(
                (
                    f"vol{volume:05d}_{label}",
                    rel.format(run=run, volume=int(volume)),
                )
                for label, rel in VOLUME_SPECS
            )
    specs.extend(extra)
    return [
        compare_pair(label, relative_path, old_root=old_root, new_root=new_root)
        for label, relative_path in specs
    ]


def compare_pair(
    label: str,
    relative_path: str,
    *,
    old_root: Path,
    new_root: Path,
) -> ComparisonRow:
    old_path = Path(old_root) / relative_path
    new_path = Path(new_root) / relative_path
    old_exists = old_path.exists()
    new_exists = new_path.exists()
    if not old_exists or not new_exists:
        return ComparisonRow(
            label=label,
            relative_path=relative_path,
            old_exists=old_exists,
            new_exists=new_exists,
            status="missing",
        )
    if _is_nifti(relative_path):
        return _compare_nifti(label, relative_path, old_path, new_path)
    if relative_path.endswith(".csv"):
        return _compare_csv(label, relative_path, old_path, new_path)
    if relative_path.endswith(".1D") or relative_path.endswith(".txt"):
        return _compare_numeric_text(label, relative_path, old_path, new_path)
    return _compare_bytes(label, relative_path, old_path, new_path)


def write_validation_csv(path: Path, rows: list[ComparisonRow]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = list(asdict(rows[0]).keys()) if rows else list(ComparisonRow.__annotations__)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow(asdict(row))


def write_validation_json(path: Path, rows: list[ComparisonRow]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = [asdict(row) for row in rows]
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def format_validation_rows(rows: list[ComparisonRow]) -> str:
    lines = [
        "label\tstatus\tmean_abs_diff\trmse\tcorr\tnumeric_max_abs_diff\tnote",
    ]
    for row in rows:
        lines.append(
            "\t".join(
                [
                    row.label,
                    row.status,
                    _fmt(row.data_mean_abs_diff),
                    _fmt(row.data_rmse),
                    _fmt(row.data_corr),
                    _fmt(row.numeric_max_abs_diff),
                    row.note,
                ]
            )
        )
    return "\n".join(lines)


def _compare_nifti(
    label: str,
    relative_path: str,
    old_path: Path,
    new_path: Path,
) -> ComparisonRow:
    try:
        import nibabel as nib
    except ModuleNotFoundError:
        return _compare_bytes(label, relative_path, old_path, new_path, note="nibabel unavailable")

    old_img = nib.load(str(old_path))
    new_img = nib.load(str(new_path))
    old_data = np.asanyarray(old_img.dataobj, dtype=np.float64)
    new_data = np.asanyarray(new_img.dataobj, dtype=np.float64)
    old_shape = str(tuple(int(v) for v in old_img.shape))
    new_shape = str(tuple(int(v) for v in new_img.shape))
    affine_diff = float(np.max(np.abs(old_img.affine - new_img.affine)))
    if old_data.shape != new_data.shape:
        return ComparisonRow(
            label=label,
            relative_path=relative_path,
            old_exists=True,
            new_exists=True,
            status="shape_mismatch",
            old_shape=old_shape,
            new_shape=new_shape,
            affine_max_abs_diff=affine_diff,
            old_size=old_path.stat().st_size,
            new_size=new_path.stat().st_size,
            old_sha256=_sha256(old_path),
            new_sha256=_sha256(new_path),
        )
    diff = old_data - new_data
    corr = _corr(old_data, new_data)
    status = (
        "ok"
        if np.allclose(old_data, new_data, equal_nan=True) and affine_diff < 1e-6
        else "diff"
    )
    return ComparisonRow(
        label=label,
        relative_path=relative_path,
        old_exists=True,
        new_exists=True,
        status=status,
        old_shape=old_shape,
        new_shape=new_shape,
        affine_max_abs_diff=affine_diff,
        data_mean_abs_diff=float(np.nanmean(np.abs(diff))),
        data_rmse=float(np.sqrt(np.nanmean(diff * diff))),
        data_corr=corr,
        old_size=old_path.stat().st_size,
        new_size=new_path.stat().st_size,
        old_sha256=_sha256(old_path),
        new_sha256=_sha256(new_path),
    )


def _compare_csv(label: str, relative_path: str, old_path: Path, new_path: Path) -> ComparisonRow:
    old_rows = _read_csv_numeric(old_path)
    new_rows = _read_csv_numeric(new_path)
    numeric_diff = None
    note = ""
    if old_rows and new_rows:
        numeric_diff = _max_common_numeric_diff(old_rows, new_rows)
        if len(old_rows) != len(new_rows):
            note = f"row_count old={len(old_rows)} new={len(new_rows)}"
    row = _compare_bytes(label, relative_path, old_path, new_path, note=note)
    return ComparisonRow(**{**asdict(row), "numeric_max_abs_diff": numeric_diff})


def _compare_numeric_text(
    label: str,
    relative_path: str,
    old_path: Path,
    new_path: Path,
) -> ComparisonRow:
    numeric_diff = None
    note = ""
    try:
        old_arr = np.loadtxt(old_path)
        new_arr = np.loadtxt(new_path)
        if old_arr.shape == new_arr.shape:
            numeric_diff = float(np.nanmax(np.abs(old_arr - new_arr)))
        else:
            note = f"shape old={old_arr.shape} new={new_arr.shape}"
    except Exception as exc:
        note = f"numeric parse failed: {exc}"
    row = _compare_bytes(label, relative_path, old_path, new_path, note=note)
    return ComparisonRow(**{**asdict(row), "numeric_max_abs_diff": numeric_diff})


def _compare_bytes(
    label: str,
    relative_path: str,
    old_path: Path,
    new_path: Path,
    *,
    note: str = "",
) -> ComparisonRow:
    old_hash = _sha256(old_path)
    new_hash = _sha256(new_path)
    return ComparisonRow(
        label=label,
        relative_path=relative_path,
        old_exists=True,
        new_exists=True,
        status="ok" if old_hash == new_hash else "diff",
        old_size=old_path.stat().st_size,
        new_size=new_path.stat().st_size,
        old_sha256=old_hash,
        new_sha256=new_hash,
        note=note,
    )


def _read_csv_numeric(path: Path) -> list[dict[str, float]]:
    rows: list[dict[str, float]] = []
    with Path(path).open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            numeric = {}
            for key, value in row.items():
                if value in (None, ""):
                    continue
                try:
                    numeric[key] = float(value)
                except ValueError:
                    continue
            rows.append(numeric)
    return rows


def _max_common_numeric_diff(
    old_rows: list[dict[str, float]],
    new_rows: list[dict[str, float]],
) -> float | None:
    max_diff = None
    for old_row, new_row in zip(old_rows, new_rows):
        for key in old_row.keys() & new_row.keys():
            diff = abs(old_row[key] - new_row[key])
            max_diff = diff if max_diff is None else max(max_diff, diff)
    return float(max_diff) if max_diff is not None else None


def _is_nifti(path: str) -> bool:
    return path.endswith(".nii") or path.endswith(".nii.gz")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _corr(a: np.ndarray, b: np.ndarray) -> float | None:
    a_flat = np.ravel(a)
    b_flat = np.ravel(b)
    valid = np.isfinite(a_flat) & np.isfinite(b_flat)
    if valid.sum() < 2:
        return None
    a_valid = a_flat[valid]
    b_valid = b_flat[valid]
    if np.std(a_valid) == 0 or np.std(b_valid) == 0:
        return None
    return float(np.corrcoef(a_valid, b_valid)[0, 1])


def _fmt(value: float | None) -> str:
    if value is None:
        return ""
    return f"{value:.6g}"
