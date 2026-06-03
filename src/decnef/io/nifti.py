from __future__ import annotations

import gzip
import shutil
from pathlib import Path

import numpy as np


def ensure_dir(path: Path) -> Path:
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    return path


def gunzip_if_needed(gz_path: Path) -> Path:
    gz_path = Path(gz_path)
    out_path = gz_path.with_suffix("")
    if out_path.exists() and out_path.stat().st_mtime >= gz_path.stat().st_mtime:
        return out_path
    with gzip.open(gz_path, "rb") as f_in, out_path.open("wb") as f_out:
        shutil.copyfileobj(f_in, f_out)
    return out_path


def prefer_uncompressed_nifti(path_nii: Path) -> Path:
    path_nii = Path(path_nii)
    if path_nii.exists():
        return path_nii
    gz = path_nii.with_suffix(path_nii.suffix + ".gz")
    if gz.exists():
        return gz
    return path_nii


def same_grid(a_path: Path, b_path: Path, *, atol: float = 1e-3) -> bool:
    import nibabel as nib

    try:
        a_img = nib.load(str(a_path))
        b_img = nib.load(str(b_path))
    except Exception:
        return False
    return a_img.shape[:3] == b_img.shape[:3] and np.allclose(a_img.affine, b_img.affine, atol=atol)


def require_same_grid(a_path: Path, b_path: Path, label: str) -> None:
    if not same_grid(a_path, b_path):
        raise RuntimeError(f"{label} is not in the same grid as reference: {a_path} vs {b_path}")


def is_current_output(out_path: Path, inputs: list[Path]) -> bool:
    out_path = Path(out_path)
    if not out_path.exists():
        return False
    try:
        out_mtime = out_path.stat().st_mtime
        return all(out_mtime >= Path(p).stat().st_mtime for p in inputs if Path(p).exists())
    except OSError:
        return False


def is_current_grid_output(out_path: Path, ref_path: Path, inputs: list[Path]) -> bool:
    return is_current_output(out_path, inputs) and same_grid(out_path, ref_path)


def save_first_volume(epi_4d: Path, out_path: Path) -> Path:
    import nibabel as nib

    epi_4d = Path(epi_4d)
    out_path = Path(out_path)
    if out_path.exists():
        return out_path
    img = nib.load(str(epi_4d))
    data = np.asanyarray(img.dataobj)
    first = data[..., 0] if data.ndim == 4 else data
    nib.save(nib.Nifti1Image(first.astype(np.float32), img.affine, img.header), str(out_path))
    return out_path
