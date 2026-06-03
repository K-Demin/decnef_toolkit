from __future__ import annotations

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
