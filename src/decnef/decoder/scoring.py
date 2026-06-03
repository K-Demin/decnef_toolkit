from __future__ import annotations

from pathlib import Path

import numpy as np


def dot_product_score(
    epi_pattern: np.ndarray,
    target_mvp: np.ndarray,
    mask: np.ndarray | None = None,
) -> float:
    """Score an EPI pattern against a target MVP with a simple dot product."""
    epi = np.asarray(epi_pattern, dtype=np.float32)
    target = np.asarray(target_mvp, dtype=np.float32)
    if epi.shape != target.shape:
        raise ValueError(f"EPI and target shapes differ: {epi.shape} vs {target.shape}")
    if mask is not None:
        mask_arr = np.asarray(mask).astype(bool)
        if mask_arr.shape != epi.shape:
            raise ValueError(f"Mask and EPI shapes differ: {mask_arr.shape} vs {epi.shape}")
        epi = epi[mask_arr]
        target = target[mask_arr]
    return float(np.dot(epi.reshape(-1), target.reshape(-1)))


class DecoderScorer:
    """
    Real-time decoder scorer.

    Supports either:
    - a decoder NIfTI, using non-zero / finite voxels as the mask
    - an ATR-style ROI_DECODER.txt file with coordinates, weights, and bias
    """

    def __init__(
        self,
        decoder_path: str | Path,
        roi_txt: str | Path | None = None,
        n_baseline: int = 20,
    ) -> None:
        self.decoder_path = Path(decoder_path)
        self.roi_txt = Path(roi_txt) if roi_txt is not None else None
        self.n_baseline = max(1, int(n_baseline))

        self.mask: np.ndarray | None = None
        self.w: np.ndarray | None = None
        self.bias = 0.0
        self.template: np.ndarray | None = None
        self.dims: tuple[int, int, int] | None = None

        self.baseline_count = 0
        self.baseline_sum: np.ndarray | None = None
        self.baseline_sum_sq: np.ndarray | None = None
        self.baseline_mean: np.ndarray | None = None
        self.baseline_std: np.ndarray | None = None

        if self.roi_txt is not None and self.roi_txt.exists():
            self._load_from_roi()
        else:
            self._load_from_decoder_nii()

    def _load_from_roi(self) -> None:
        lines = []
        with self.roi_txt.open("r", encoding="utf-8") as f:
            for line in f:
                stripped = line.strip()
                if stripped:
                    lines.append(stripped)

        if len(lines) < 3:
            raise ValueError(f"ROI file seems too short: {self.roi_txt}")

        nx, ny, nz = map(int, lines[0].split()[:3])
        self.dims = (nx, ny, nz)
        n_vox = int(lines[1].split()[0])
        if len(lines) < 2 + n_vox + 1:
            raise ValueError(
                f"ROI file {self.roi_txt} inconsistent: expected {n_vox} voxel lines "
                f"but found {len(lines) - 2}"
            )

        coords: list[tuple[int, int, int]] = []
        weights: list[float] = []
        template_vals: list[float] = []
        for line in lines[2 : 2 + n_vox]:
            parts = line.split()
            if len(parts) < 5:
                continue
            coords.append((int(parts[0]) - 1, int(parts[1]) - 1, int(parts[2]) - 1))
            weights.append(float(parts[3]))
            template_vals.append(float(parts[4]))

        mask = np.zeros(self.dims, dtype=bool)
        for x, y, z in coords:
            mask[x, y, z] = True

        bias_line = lines[2 + n_vox].split()
        if len(bias_line) >= 4:
            try:
                self.bias = float(bias_line[3])
            except ValueError:
                self.bias = 0.0

        self.mask = mask
        self.w = np.asarray(weights, dtype=np.float32)
        self.template = np.asarray(template_vals, dtype=np.float32)

    def _load_from_decoder_nii(self) -> None:
        import nibabel as nib

        dec_img = nib.load(str(self.decoder_path))
        dec_data = np.asanyarray(dec_img.dataobj).astype(np.float32)
        if dec_data.ndim != 3:
            raise ValueError(f"Decoder must be 3D, got shape {dec_data.shape}")
        self.dims = tuple(int(v) for v in dec_data.shape)
        self.mask = (np.abs(dec_data) > 0) & np.isfinite(dec_data)
        self.w = dec_data[self.mask].ravel()
        self.bias = 0.0

    def _check_ready(self) -> tuple[np.ndarray, np.ndarray]:
        if self.mask is None or self.w is None:
            raise RuntimeError("DecoderScorer is not initialized")
        return self.mask, self.w

    def _roi_voxels(self, vol_arr: np.ndarray) -> np.ndarray:
        mask, _ = self._check_ready()
        data = np.asanyarray(vol_arr, dtype=np.float32)
        if data.shape[:3] != mask.shape:
            raise ValueError(f"Volume shape {data.shape[:3]} does not match decoder {mask.shape}")
        return data[mask].ravel()

    def accumulate_baseline(self, vol_arr: np.ndarray) -> None:
        vox = self._roi_voxels(vol_arr)
        if self.baseline_sum is None:
            self.baseline_sum = np.zeros_like(vox, dtype=np.float64)
            self.baseline_sum_sq = np.zeros_like(vox, dtype=np.float64)
        self.baseline_sum += vox
        self.baseline_sum_sq += vox * vox
        self.baseline_count += 1

    def finalize_baseline(self) -> None:
        if self.baseline_count == 0 or self.baseline_sum is None or self.baseline_sum_sq is None:
            return
        n = float(self.baseline_count)
        mean = self.baseline_sum / n
        var = self.baseline_sum_sq / n - mean * mean
        var[var < 1e-6] = 1e-6
        self.baseline_mean = mean.astype(np.float32)
        self.baseline_std = np.sqrt(var).astype(np.float32)

    @property
    def baseline_ready(self) -> bool:
        return (
            self.baseline_count >= self.n_baseline
            and self.baseline_mean is not None
            and self.baseline_std is not None
        )

    def score_from_array(self, vol_arr: np.ndarray) -> float:
        _, weights = self._check_ready()
        vox = self._roi_voxels(vol_arr)
        return float(np.dot(vox, weights) + self.bias)

    def score_volume(self, vol_path: str | Path) -> float:
        import nibabel as nib

        img = nib.load(str(vol_path))
        return self.score_from_array(np.asanyarray(img.dataobj))
