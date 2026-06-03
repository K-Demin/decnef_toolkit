from __future__ import annotations

from pathlib import Path
from uuid import uuid4


def _inverse_permutation(perm: list[int]) -> list[int]:
    inv = [0] * len(perm)
    for i, p in enumerate(perm):
        inv[p] = i
    return inv


def _select_device(device: str | None) -> str:
    import torch

    requested = "cuda" if device is None else str(device)
    return requested if (requested != "cuda" or torch.cuda.is_available()) else "cpu"


class PreloadedPyHyscoApplier:
    """Reusable fixed-geometry PyHySCO fieldmap applier."""

    def __init__(
        self,
        *,
        prototype_vol_path: Path,
        fieldmap_path: Path,
        phase_encoding_direction: int,
        polarity: int,
        device: str | None = None,
        interpolation_backend: str = "grid_sample",
    ) -> None:
        import nibabel as nib
        import numpy as np
        import torch
        import torch.nn.functional as F
        from EPI_MRI.EPIMRIDistortionCorrection import DataObject, EPIMRIDistortionCorrection
        from EPI_MRI.utils import m_plus

        if interpolation_backend != "grid_sample":
            raise ValueError("Only grid_sample backend is currently ported")

        self._np = np
        self._torch = torch
        self._F = F
        self._m_plus = m_plus
        self.fieldmap_path = Path(fieldmap_path)
        self.prototype_vol_path = Path(prototype_vol_path)
        self.polarity = int(polarity)

        requested_device = _select_device(device)
        self.data_obj = DataObject(
            str(self.prototype_vol_path),
            str(self.prototype_vol_path),
            phase_encoding_direction=int(phase_encoding_direction),
            do_normalize=False,
            dtype=torch.float32,
            device=requested_device,
        )
        self.corr_obj = EPIMRIDistortionCorrection(self.data_obj, alpha=1.0, beta=0.0)

        proto_img = nib.load(str(self.prototype_vol_path))
        field_img = nib.load(str(self.fieldmap_path))
        self.prototype_image_shape = tuple(int(v) for v in proto_img.shape[:3])
        self.fieldmap_image_shape = tuple(int(v) for v in field_img.shape[:3])

        field = torch.tensor(
            np.asarray(field_img.dataobj),
            dtype=torch.float32,
            device=self.data_obj.device,
        )
        expected = tuple(m_plus(self.data_obj.m).cpu().numpy()[self.data_obj.p])
        if tuple(field.shape) != expected:
            raise ValueError(
                f"PyHySCO fieldmap shape mismatch. Expected {expected}, "
                f"got {tuple(field.shape)}."
            )
        internal_perm = _inverse_permutation(self.data_obj.p)
        field_internal = field.permute(internal_perm).contiguous()
        self.fieldmap_internal = -field_internal if self.polarity < 0 else field_internal

        self.external_input_shape = tuple(
            int(v) for v in self.data_obj.m.cpu().numpy()[self.data_obj.p]
        )
        self.internal_shape = tuple(int(v) for v in self.data_obj.m.tolist())
        self._internal_perm = internal_perm
        self._external_perm = list(self.data_obj.p)
        self._init_grid()

    def _init_grid(self) -> None:
        torch = self._torch
        m = self.internal_shape
        if len(m) != 3:
            raise ValueError(f"PyHySCO apply expects 3D volumes, got rank={len(m)}")
        bc = self.corr_obj.A.mat_mul(self.fieldmap_internal)
        dbc = self.corr_obj.D.mat_mul(self.fieldmap_internal)
        self.jac = (1.0 + dbc).reshape(m).float().contiguous().to(self.data_obj.device)
        xt = (self.corr_obj.xc + bc).reshape(m)

        x_idx = (xt - self.data_obj.omega[-2]) / self.data_obj.h[-1] - 0.5
        x_idx = torch.clamp(x_idx, 0, m[2] - 1)
        z_idx = (
            torch.arange(m[0], device=self.data_obj.device, dtype=self.data_obj.dtype)
            .view(m[0], 1, 1)
            .expand(m)
        )
        y_idx = (
            torch.arange(m[1], device=self.data_obj.device, dtype=self.data_obj.dtype)
            .view(1, m[1], 1)
            .expand(m)
        )
        x_norm = 2.0 * x_idx / float(m[2] - 1) - 1.0 if m[2] > 1 else torch.zeros_like(x_idx)
        y_norm = 2.0 * y_idx / float(m[1] - 1) - 1.0 if m[1] > 1 else torch.zeros_like(y_idx)
        z_norm = 2.0 * z_idx / float(m[0] - 1) - 1.0 if m[0] > 1 else torch.zeros_like(z_idx)
        self.grid = (
            torch.stack([x_norm.float(), y_norm.float(), z_norm.float()], dim=-1)
            .unsqueeze(0)
            .contiguous()
        )

    def apply_volume(self, volume_xyz) -> object:
        torch = self._torch
        F = self._F
        shape = tuple(volume_xyz.shape)
        if shape != self.external_input_shape:
            raise ValueError(
                f"Input volume shape mismatch. Expected {self.external_input_shape}, got {shape}."
            )
        with torch.inference_mode():
            vol_t = torch.as_tensor(volume_xyz, dtype=torch.float32, device=self.data_obj.device)
            vol_internal = vol_t.permute(self._internal_perm).contiguous()
            sampled = F.grid_sample(
                vol_internal.unsqueeze(0).unsqueeze(0),
                self.grid.to(self.data_obj.device),
                mode="bilinear",
                padding_mode="border",
                align_corners=True,
            )[0, 0]
            corrected = (sampled * self.jac).contiguous()
            return corrected.permute(self._external_perm).cpu().numpy()


def apply_pyhysco_fieldmap(
    *,
    epi_path: Path,
    fieldmap_path: Path,
    out_path: Path,
    phase_encoding_direction: int,
    polarity: int,
    device: str | None = None,
) -> Path:
    import nibabel as nib
    import numpy as np

    epi_path = Path(epi_path)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    epi_img = nib.load(str(epi_path))
    epi = np.asarray(epi_img.dataobj)
    if epi.ndim == 3:
        epi_work = epi[..., np.newaxis]
        squeeze_output = True
    elif epi.ndim == 4:
        epi_work = epi
        squeeze_output = False
    else:
        raise ValueError(f"Expected 3D or 4D EPI, got shape {epi.shape}")

    corrected = np.zeros_like(epi_work, dtype=np.float32)
    proto_path = epi_path.parent / f".__pyhysco_tmp_{epi_path.stem}_{uuid4().hex}_proto.nii.gz"
    try:
        nib.save(nib.Nifti1Image(epi_work[..., 0], epi_img.affine, epi_img.header), str(proto_path))
        applier = PreloadedPyHyscoApplier(
            prototype_vol_path=proto_path,
            fieldmap_path=fieldmap_path,
            phase_encoding_direction=phase_encoding_direction,
            polarity=polarity,
            device=device,
        )
        for t in range(epi_work.shape[-1]):
            corrected[..., t] = applier.apply_volume(epi_work[..., t])
    finally:
        proto_path.unlink(missing_ok=True)

    out_data = corrected[..., 0] if squeeze_output else corrected
    nib.save(nib.Nifti1Image(out_data, epi_img.affine, epi_img.header), str(out_path))
    return out_path
