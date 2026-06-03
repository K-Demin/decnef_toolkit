from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class MotionCorrectionResult:
    mc_path: Path
    motion: object
    affine: object


def _load_rtp_volreg():
    try:
        from fmri_rt_preproc.RTPSpy_tools.rtp_volreg import RtpVolreg
    except ModuleNotFoundError as exc:
        raise RuntimeError(
            "RTPSpy RtpVolreg is not available. Install/vendor RTPSpy tools or "
            "put the original DecNef_py repo on PYTHONPATH."
        ) from exc
    return RtpVolreg


def create_motion_corrector(ref_epi: Path):
    RtpVolreg = _load_rtp_volreg()
    volreg = RtpVolreg(regmode="heptic")
    volreg.ignore_init = 0
    volreg.save_proc = False
    volreg.set_ref_vol(str(ref_epi))
    return volreg


def motion_correct_volume_to_reference(
    *,
    ref_epi: Path,
    raw_nii: Path,
    out_nii: Path,
    volume_idx: int,
    volreg=None,
) -> MotionCorrectionResult:
    """Motion-correct one incoming EPI volume to the distorted RT reference."""
    import nibabel as nib
    import numpy as np

    if volreg is None:
        volreg = create_motion_corrector(ref_epi)

    img = nib.load(str(raw_nii))
    data = np.asanyarray(img.dataobj).astype(np.float32)
    tmp_img = nib.Nifti1Image(data, img.affine, img.header.copy())
    tmp_img.set_filename(str(out_nii))
    volreg.do_proc(tmp_img, vol_idx=volume_idx - 1)
    mc_data = np.asanyarray(tmp_img.dataobj).astype(np.float32)
    nib.save(nib.Nifti1Image(mc_data, img.affine), str(out_nii))
    try:
        motion = np.asarray(volreg._motion[volume_idx - 1]).astype(float)
    except Exception:
        motion = np.zeros(6, dtype=float)
    return MotionCorrectionResult(mc_path=Path(out_nii), motion=motion, affine=img.affine)
