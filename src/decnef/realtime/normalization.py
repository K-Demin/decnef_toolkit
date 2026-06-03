from __future__ import annotations

import numpy as np


class RTPStyleVoxelNormalizer:
    """
    Lightweight voxel-wise intensity scaling that matches RTPSpy Y_mean scaling.

    It estimates a fixed per-voxel reference mean from the first N input volumes,
    then outputs percent-signal-style values: volume / reference_mean * 100.
    """

    def __init__(self, ref_volumes: int = 1, brain_mask: np.ndarray | None = None) -> None:
        self.ref_volumes = max(1, int(ref_volumes))
        self._sum: np.ndarray | None = None
        self._count = 0
        self._y_mean: np.ndarray | None = None
        self._y_mean_mask: np.ndarray | None = None
        self._brain_mask = brain_mask.astype(bool, copy=False) if brain_mask is not None else None

    @property
    def ready(self) -> bool:
        return self._y_mean is not None and self._y_mean_mask is not None

    @property
    def count(self) -> int:
        return self._count

    def apply(self, volume: np.ndarray) -> np.ndarray:
        data = np.asarray(volume, dtype=np.float32)
        if self._count < self.ref_volumes:
            self._accumulate(data)

        out = np.zeros_like(data, dtype=np.float32)
        if self._y_mean is None or self._y_mean_mask is None:
            return out
        mask = self._y_mean_mask
        out[mask] = data[mask] / self._y_mean[mask] * 100.0
        out[out > 200.0] = 200.0
        return out

    def _accumulate(self, data: np.ndarray) -> None:
        if self._sum is None:
            self._sum = np.zeros_like(data, dtype=np.float64)
        self._sum += data
        self._count += 1
        self._y_mean = (self._sum / float(self._count)).astype(np.float32)
        self._y_mean_mask = np.abs(self._y_mean) > 1e-6
        if self._brain_mask is not None:
            self._y_mean_mask &= self._brain_mask
        if self._count >= self.ref_volumes:
            self._sum = None
