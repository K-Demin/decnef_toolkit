from __future__ import annotations

from pathlib import Path

import numpy as np


class ProcSrc:
    """Container used by RTPSpy to read the current source volume for mask regressors."""

    def __init__(self) -> None:
        self.proc_data = None


def _load_rtp_regress():
    try:
        from fmri_rt_preproc.RTPSpy_tools.rtp_regress import RtpRegress
    except ModuleNotFoundError as exc:
        raise RuntimeError(
            "RTPSpy RtpRegress is not available. Install/vendor RTPSpy tools or "
            "put the original DecNef_py repo on PYTHONPATH."
        ) from exc
    return RtpRegress


class MotionRegressor:
    def __init__(
        self,
        *,
        volreg,
        reg_mask: Path | None = None,
        gs_mask: Path | None = None,
        wm_mask: Path | None = None,
        vent_mask: Path | None = None,
        mot_reg: str = "mot6",
        max_poly_order: float = np.inf,
        tr: float = 1.0,
        max_scan_length: int = 1000,
        norm_ref_volumes: int = 1,
        phys_reg: str = "None",
        rtp_physio: object | None = None,
    ) -> None:
        RtpRegress = _load_rtp_regress()
        wait_num = max(0, int(norm_ref_volumes) - 1)
        self._regress = RtpRegress(
            mot_reg=mot_reg,
            volreg=volreg,
            mask_file=str(reg_mask) if reg_mask is not None else 0,
            TR=tr,
            wait_num=wait_num,
            max_poly_order=max_poly_order,
            save_proc=False,
            online_saving=False,
            reg_retro_proc=False,
            max_scan_length=max_scan_length,
            spike_reg_num=200,
            phys_reg=phys_reg,
            rtp_physio=rtp_physio,
        )
        if gs_mask is not None:
            self._regress.set_param("GS_reg", True)
            self._regress.set_param("GS_mask", str(gs_mask))
        if wm_mask is not None:
            self._regress.set_param("WM_reg", True)
            self._regress.set_param("WM_mask", str(wm_mask))
        if vent_mask is not None:
            self._regress.set_param("Vent_reg", True)
            self._regress.set_param("Vent_mask", str(vent_mask))
        self.proc_src = ProcSrc()
        self._regress.mask_src_proc = self.proc_src
        self._ready = False

    def apply(
        self,
        fmri_img,
        *,
        source_data: np.ndarray,
        volume_idx: int,
        fd_censor: int = 0,
        dvars_censor: int = 0,
    ) -> tuple[np.ndarray, bool]:
        if not self._ready:
            try:
                self._ready = bool(self._regress.ready_proc())
            except Exception:
                return np.asanyarray(fmri_img.dataobj), False
        if not self._ready:
            return np.asanyarray(fmri_img.dataobj), False

        self.proc_src.proc_data = np.asarray(source_data, dtype=np.float32)
        try:
            previous_count = getattr(self._regress, "_vol_num", 0)
            self._regress.do_proc(
                fmri_img,
                vol_idx=volume_idx - 1,
                fd_censor=fd_censor,
                dvars_censor=dvars_censor,
            )
            current_count = getattr(self._regress, "_vol_num", previous_count + 1)
            regressed = current_count > getattr(self._regress, "wait_num", 0)
            return np.asarray(fmri_img.dataobj, dtype=np.float32), bool(regressed)
        except Exception:
            return np.asanyarray(fmri_img.dataobj), False

    def get_regressors(self, volume_idx: int) -> tuple[list[str] | None, np.ndarray | None]:
        des_mtx = getattr(self._regress, "desMtx", None)
        if des_mtx is None:
            return None, None
        try:
            row = des_mtx[volume_idx - 1]
        except Exception:
            return None, None
        if hasattr(row, "detach"):
            row = row.detach().cpu().numpy()
        row = np.asarray(row, dtype=float)
        names = list(getattr(self._regress, "reg_names", []))
        if len(names) < row.shape[0]:
            names.extend([f"poly_{idx:02d}" for idx in range(row.shape[0] - len(names))])
        return names, row
