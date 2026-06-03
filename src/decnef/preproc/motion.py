from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from decnef.io.nifti import ensure_dir
from decnef.preproc.motion_reference import RTReferencePaths, set_rt_reference_if_missing
from decnef.realtime.motion import _load_rtp_volreg


@dataclass(frozen=True)
class OfflineMotionProducts:
    epi_mc: Path
    motion_1d: Path
    epi_mean: Path
    epi_mask_mean: Path | None
    rt_reference: RTReferencePaths


def motion_correct_epi_subset_and_make_reference(
    *,
    epi_4d: Path,
    trans_dir: Path,
    epi_mask: Path | None = None,
    n_vols_for_mean: int | None = 20,
    overwrite_rt_reference: bool = False,
    dry_run: bool = False,
    force: bool = False,
) -> OfflineMotionProducts:
    """
    Offline RTPSpy motion correction matching the current DecNef logic:
    EPI is corrected to its first volume, then the MC mean becomes rt_ref_epi.nii.
    """
    epi_4d = Path(epi_4d)
    run_dir = epi_4d.parent
    trans_dir = Path(trans_dir) if dry_run else ensure_dir(Path(trans_dir))
    epi_mc = run_dir / "epi_mc.nii"
    motion_1d = run_dir / "motion.1D"
    epi_mean = run_dir / "epi_mc_mean.nii"
    epi_mask_mean = run_dir / "epi_mc_mask_mean.nii" if epi_mask is not None else None
    existing = epi_mc.exists() and motion_1d.exists() and epi_mean.exists()
    if epi_mask_mean is not None:
        existing = existing and epi_mask_mean.exists()
    if dry_run or (existing and not force):
        rt_ref = set_rt_reference_if_missing(
            epi_mean,
            epi_mask_mean,
            trans_dir,
            overwrite=overwrite_rt_reference,
            dry_run=dry_run,
        )
        return OfflineMotionProducts(epi_mc, motion_1d, epi_mean, epi_mask_mean, rt_ref)

    import nibabel as nib
    import numpy as np

    img = nib.load(str(epi_4d))
    data = np.asanyarray(img.dataobj)
    n_total = data.shape[-1]
    n_use = min(n_vols_for_mean, n_total) if n_vols_for_mean is not None else n_total
    mc_data = np.zeros((*data.shape[:3], n_use), dtype=np.float32)
    motion = np.zeros((n_use, 6), dtype=np.float32)

    RtpVolreg = _load_rtp_volreg()
    volreg = RtpVolreg(regmode="heptic")
    volreg.ignore_init = 0
    volreg.save_proc = False
    volreg.set_ref_vol(f"{epi_4d}[0]")

    for t in range(n_use):
        fmri_img = nib.Nifti1Image(data[..., t], img.affine)
        fmri_img.set_filename(f"vol_{t:04d}.nii")
        volreg.do_proc(fmri_img, vol_idx=t)
        mc_data[..., t] = np.asanyarray(fmri_img.dataobj).astype(np.float32)
        motion[t] = volreg._motion[t]

    nib.save(nib.Nifti1Image(mc_data, img.affine, img.header), str(epi_mc))
    np.savetxt(str(motion_1d), motion)
    nib.save(nib.Nifti1Image(mc_data.mean(axis=-1), img.affine, img.header), str(epi_mean))

    if epi_mask is not None:
        mask_img = nib.load(str(epi_mask))
        mask_data = np.asanyarray(mask_img.dataobj)
        if mask_data.ndim == 3:
            nib.save(mask_img, str(epi_mask_mean))
        else:
            nib.save(
                nib.Nifti1Image(
                    mask_data[..., :n_use].mean(axis=-1),
                    mask_img.affine,
                    mask_img.header,
                ),
                str(epi_mask_mean),
            )

    rt_ref = set_rt_reference_if_missing(
        epi_mean,
        epi_mask_mean,
        trans_dir,
        overwrite=overwrite_rt_reference,
    )
    return OfflineMotionProducts(
        epi_mc=epi_mc,
        motion_1d=motion_1d,
        epi_mean=epi_mean,
        epi_mask_mean=epi_mask_mean,
        rt_reference=rt_ref,
    )
