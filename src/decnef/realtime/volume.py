from __future__ import annotations

import shutil
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from decnef.config import DecnefConfig
from decnef.decoder import DecoderScorer
from decnef.preproc.fieldmap import pyhysco_phase_encoding_direction, pyhysco_polarity
from decnef.realtime.events import EventSchedule
from decnef.realtime.fieldmap import apply_fieldmap_file, resolve_pyhysco_fieldmap
from decnef.realtime.motion import (
    create_motion_corrector,
    motion_correct_volume_to_reference,
)
from decnef.realtime.normalization import RTPStyleVoxelNormalizer
from decnef.realtime.nuisance import MotionRegressor
from decnef.realtime.paths import RealtimeRunPaths, realtime_run_paths
from decnef.realtime.pyhysco_apply import PreloadedPyHyscoApplier
from decnef.realtime.qc import (
    RealtimeQcState,
    append_regression_status,
    append_regressors,
    append_score,
    append_score_z,
)
from decnef.realtime.transforms import apply_analysis_transform


@dataclass(frozen=True)
class RealtimeVolumeSettings:
    run: str = "001"
    analysis_space: str | None = None
    fieldmap_method: str | None = None
    enable_scoring: bool = True
    enable_original_score: bool = False
    decoder_roi_txt: Path | None = None
    reference_score_stats: dict | None = None
    norm_ref_volumes: int = 1
    enable_motion_regression: bool = False
    mot_reg: str = "mot6"
    max_poly_order: float = np.inf
    use_gs: bool = False
    use_wm: bool = False
    use_vent: bool = False
    skip_first_trs: int = 0
    enable_fd_censor: bool = False
    fd_threshold: float = 0.3
    enable_dvars_censor: bool = False
    dvars_threshold: float = 3.0
    dvars_warmup: int = 20
    censor_plus1: bool = True
    pyhysco_device: str | None = None
    use_preloaded_pyhysco: bool = True
    save_intermediate_unwarped: bool = True
    event_schedule: EventSchedule | None = None


@dataclass(frozen=True)
class RealtimeVolumeResult:
    volume_idx: int
    raw_nii: Path
    mc_nii: Path
    unwarped_nii: Path
    reg_nii: Path
    score_input_nii: Path
    score_input_orig_nii: Path | None
    fd: float | None = None
    fd_censor: int = 0
    dvars_censor: int = 0
    reg_ready: bool = False
    score_raw: float | None = None
    score_z: float | None = None
    event_type: str | None = None


class RealtimeVolumeProcessor:
    """
    Stateful per-volume processor for already converted single-volume NIfTIs.

    This is the reusable core that a future DICOM watcher/session runner should call.
    """

    def __init__(self, cfg: DecnefConfig, settings: RealtimeVolumeSettings | None = None) -> None:
        self.cfg = cfg
        self.settings = settings or RealtimeVolumeSettings()
        self.paths = realtime_run_paths(cfg, self.settings.run)
        self._volreg = None
        self._qc_state: RealtimeQcState | None = None
        self._normalizer: RTPStyleVoxelNormalizer | None = None
        self._motion_regressor: MotionRegressor | None = None
        self._scorer: DecoderScorer | None = None
        self._dvars_mask = None
        self._pyhysco_applier: PreloadedPyHyscoApplier | None = None

    def dry_run_outputs(self, volume_idx: int) -> RealtimeVolumeResult:
        score_input = self._score_output_path(volume_idx)
        score_input_orig = self._score_original_output_path(volume_idx)
        return RealtimeVolumeResult(
            volume_idx=volume_idx,
            raw_nii=self.paths.raw_volume(volume_idx),
            mc_nii=self.paths.mc_volume(volume_idx),
            unwarped_nii=self.paths.unwarped_volume(volume_idx),
            reg_nii=self.paths.reg_volume(volume_idx),
            score_input_nii=score_input,
            score_input_orig_nii=score_input_orig,
        )

    def process_nifti(self, input_nii: Path, volume_idx: int) -> RealtimeVolumeResult:
        import nibabel as nib

        self._ensure_initialized()
        raw_nii = self._stage_raw(input_nii, volume_idx)
        mc_nii = self.paths.mc_volume(volume_idx)
        motion_result = motion_correct_volume_to_reference(
            ref_epi=self.cfg.rt_ref_epi,
            raw_nii=raw_nii,
            out_nii=mc_nii,
            volume_idx=volume_idx,
            volreg=self._volreg,
        )
        mc_img = nib.load(str(mc_nii))
        mc_data = self._single_volume_data(np.asarray(mc_img.dataobj, dtype=np.float32))
        fd, fd_censor, dvars_censor = self._qc_state.update(
            volume_idx=volume_idx,
            motion_vec=np.asarray(motion_result.motion, dtype=float),
            mc_data=mc_data,
            dvars_mask=self._dvars_mask,
        )

        unwarped_nii = self.paths.unwarped_volume(volume_idx)
        unwarped_img, unwarped_data = self._apply_fieldmap_to_mc(
            mc_nii=mc_nii,
            mc_img=mc_img,
            mc_data=mc_data,
            out_nii=unwarped_nii,
        )

        reg_nii, reg_ready = self._regress_or_normalize(
            unwarped_img=unwarped_img,
            unwarped_data=unwarped_data,
            volume_idx=volume_idx,
            fd_censor=fd_censor,
            dvars_censor=dvars_censor,
        )
        append_regression_status(
            self.paths.regression_status_file,
            volume_idx,
            fd,
            self._qc_state.last_dvars,
            self._qc_state.last_dvars_z,
            fd_censor,
            dvars_censor,
            reg_ready,
        )

        score_input_nii, score_input_orig_nii = self._transform_for_scoring(
            reg_nii,
            unwarped_nii,
            volume_idx,
        )
        score_raw, score_z = self._score_volume(
            score_input_nii=score_input_nii,
            score_input_orig_nii=score_input_orig_nii,
            volume_idx=volume_idx,
            reg_ready=reg_ready,
        )
        return RealtimeVolumeResult(
            volume_idx=volume_idx,
            raw_nii=raw_nii,
            mc_nii=mc_nii,
            unwarped_nii=unwarped_nii,
            reg_nii=reg_nii,
            score_input_nii=score_input_nii,
            score_input_orig_nii=score_input_orig_nii,
            fd=fd,
            fd_censor=fd_censor,
            dvars_censor=dvars_censor,
            reg_ready=reg_ready,
            score_raw=score_raw,
            score_z=score_z,
            event_type=self._event_type(volume_idx),
        )

    def _ensure_initialized(self) -> None:
        if self._volreg is not None:
            return
        self.paths.ensure_dirs()
        self._volreg = create_motion_corrector(self.cfg.rt_ref_epi)
        self._qc_state = RealtimeQcState(
            motion_path=self.paths.motion_file,
            fd_path=self.paths.fd_file,
            dvars_path=self.paths.dvars_file,
            regression_status_path=self.paths.regression_status_file,
            skip_first_trs=self.settings.skip_first_trs,
            enable_fd_censor=self.settings.enable_fd_censor,
            fd_threshold=self.settings.fd_threshold,
            enable_dvars_censor=self.settings.enable_dvars_censor,
            dvars_threshold=self.settings.dvars_threshold,
            dvars_warmup=self.settings.dvars_warmup,
            censor_plus1=self.settings.censor_plus1,
        )
        self._dvars_mask = self._load_mask(self.cfg.trans_dir / "rt_ref_epi_mask.nii")
        norm_mask = self._load_mask(self.cfg.trans_dir / "epi_mask_mean.nii")
        self._normalizer = RTPStyleVoxelNormalizer(
            ref_volumes=self.settings.norm_ref_volumes,
            brain_mask=norm_mask,
        )
        if self.settings.enable_motion_regression:
            self._motion_regressor = self._build_motion_regressor()
        if self.settings.enable_scoring:
            self._scorer = DecoderScorer(
                self.cfg.paths.decoder,
                roi_txt=self.settings.decoder_roi_txt,
                n_baseline=self.settings.norm_ref_volumes,
            )
        if self._use_preloaded_pyhysco():
            self._pyhysco_applier = PreloadedPyHyscoApplier(
                prototype_vol_path=self.cfg.rt_ref_epi,
                fieldmap_path=resolve_pyhysco_fieldmap(self.cfg.fmap_dir),
                phase_encoding_direction=pyhysco_phase_encoding_direction(
                    self.cfg.scanner.epi_phase_encoding
                ),
                polarity=pyhysco_polarity(self.cfg.scanner.epi_phase_encoding),
                device=self.settings.pyhysco_device,
            )

    def _stage_raw(self, input_nii: Path, volume_idx: int) -> Path:
        raw_nii = self.paths.raw_volume(volume_idx)
        raw_nii.parent.mkdir(parents=True, exist_ok=True)
        src = Path(input_nii)
        if not raw_nii.exists() or src.resolve() != raw_nii.resolve():
            if src.resolve() != raw_nii.resolve():
                shutil.copy2(src, raw_nii)
        return raw_nii

    def _regress_or_normalize(
        self,
        *,
        unwarped_img,
        unwarped_data: np.ndarray,
        volume_idx: int,
        fd_censor: int,
        dvars_censor: int,
    ) -> tuple[Path, bool]:
        import nibabel as nib

        reg_nii = self.paths.reg_volume(volume_idx)
        reg_nii.parent.mkdir(parents=True, exist_ok=True)
        if self._motion_regressor is not None:
            unwarped_img.set_filename(str(reg_nii))
            cleaned, reg_ready = self._motion_regressor.apply(
                unwarped_img,
                source_data=unwarped_data,
                volume_idx=volume_idx,
                fd_censor=fd_censor,
                dvars_censor=dvars_censor,
            )
            names, row = self._motion_regressor.get_regressors(volume_idx)
            if names and row is not None:
                append_regressors(self.paths.regressors_file, volume_idx, names, row)
        else:
            cleaned = self._normalizer.apply(unwarped_data)
            reg_ready = True
        nib.save(nib.Nifti1Image(cleaned, unwarped_img.affine, unwarped_img.header), str(reg_nii))
        return reg_nii, reg_ready

    def _apply_fieldmap_to_mc(
        self,
        *,
        mc_nii: Path,
        mc_img,
        mc_data: np.ndarray,
        out_nii: Path,
    ):
        import nibabel as nib

        if self._pyhysco_applier is not None:
            unwarped_data = self._pyhysco_applier.apply_volume(mc_data).astype(np.float32)
            unwarped_img = nib.Nifti1Image(unwarped_data, mc_img.affine, mc_img.header.copy())
            if self.settings.save_intermediate_unwarped or self.settings.enable_original_score:
                out_nii.parent.mkdir(parents=True, exist_ok=True)
                nib.save(unwarped_img, str(out_nii))
            return unwarped_img, unwarped_data

        apply_fieldmap_file(
            method=self._fieldmap_method(),
            epi_path=mc_nii,
            out_path=out_nii,
            fmap_dir=self.cfg.fmap_dir,
            epi_phase_encoding=self.cfg.scanner.epi_phase_encoding,
            rt_ref_epi=self.cfg.rt_ref_epi,
            device=self.settings.pyhysco_device,
        )
        unwarped_img = nib.load(str(out_nii))
        unwarped_data = self._single_volume_data(
            np.asarray(unwarped_img.dataobj, dtype=np.float32)
        )
        return unwarped_img, unwarped_data

    def _fieldmap_method(self) -> str:
        return (self.settings.fieldmap_method or self.cfg.preproc.fieldmap_method).lower()

    def _use_preloaded_pyhysco(self) -> bool:
        return self.settings.use_preloaded_pyhysco and self._fieldmap_method() == "pyhysco"

    def _transform_for_scoring(
        self,
        reg_nii: Path,
        unwarped_nii: Path,
        volume_idx: int,
    ) -> tuple[Path, Path | None]:
        space = (self.settings.analysis_space or self.cfg.preproc.analysis_space).lower()
        output_nii = self._score_output_path(volume_idx)
        original_output = self._score_original_output_path(volume_idx)
        result = apply_analysis_transform(
            cfg=self.cfg,
            input_nii=reg_nii,
            output_nii=output_nii,
            analysis_space=space,
            reference_nii=self.cfg.paths.decoder,
            original_input_nii=unwarped_nii if self.settings.enable_original_score else None,
            original_output_nii=original_output if self.settings.enable_original_score else None,
        )
        if result.analysis_space == "epi":
            return result.path, unwarped_nii if self.settings.enable_original_score else None
        return result.path, original_output if self.settings.enable_original_score else None

    def _score_volume(
        self,
        *,
        score_input_nii: Path,
        score_input_orig_nii: Path | None,
        volume_idx: int,
        reg_ready: bool,
    ) -> tuple[float | None, float | None]:
        if self._scorer is None:
            return None, None
        score_raw = self._scorer.score_volume(score_input_nii)
        original_score = (
            self._scorer.score_volume(score_input_orig_nii)
            if score_input_orig_nii is not None
            else None
        )
        timestamp = time.time()
        event_type = self._event_type(volume_idx)
        append_score(
            self.paths.scores_file,
            volume_idx,
            score_raw,
            original_score=original_score,
            reg_ready=reg_ready,
            timestamp=timestamp,
            event_type=event_type,
        )
        score_z = None
        if self.settings.reference_score_stats is not None:
            stats = self.settings.reference_score_stats
            score_z = (score_raw - stats["mean"]) / stats["std"]
            append_score_z(
                self.paths.scores_z_file,
                volume_idx,
                timestamp,
                score_raw,
                score_z,
                stats,
                reg_ready=reg_ready,
                event_type=event_type,
            )
        return score_raw, score_z

    def _event_type(self, volume_idx: int) -> str | None:
        if self.settings.event_schedule is None:
            return None
        return self.settings.event_schedule.event_type_for_volume(volume_idx)

    def _score_output_path(self, volume_idx: int) -> Path:
        space = (self.settings.analysis_space or self.cfg.preproc.analysis_space).lower()
        if space == "t1":
            return self.paths.t1_volume(volume_idx)
        if space == "mni":
            return self.paths.mni_volume(volume_idx)
        return self.paths.reg_volume(volume_idx)

    def _score_original_output_path(self, volume_idx: int) -> Path | None:
        if not self.settings.enable_original_score:
            return None
        space = (self.settings.analysis_space or self.cfg.preproc.analysis_space).lower()
        if space == "t1":
            return self.paths.t1_original_volume(volume_idx)
        if space == "mni":
            return self.paths.mni_original_volume(volume_idx)
        return self.paths.unwarped_volume(volume_idx)

    def _build_motion_regressor(self) -> MotionRegressor:
        return MotionRegressor(
            volreg=self._volreg,
            reg_mask=self._existing(self.cfg.trans_dir / "epi_mask_mean.nii"),
            gs_mask=self._existing(self.cfg.trans_dir / "epi_mask_mean.nii")
            if self.settings.use_gs
            else None,
            wm_mask=self._existing(self.cfg.trans_dir / "rt_WM_mask.nii")
            if self.settings.use_wm
            else None,
            vent_mask=self._existing(self.cfg.trans_dir / "rt_Vent_mask.nii")
            if self.settings.use_vent
            else None,
            mot_reg=self.settings.mot_reg,
            max_poly_order=self.settings.max_poly_order,
            tr=self.cfg.scanner.tr,
            norm_ref_volumes=self.settings.norm_ref_volumes,
        )

    @staticmethod
    def _existing(path: Path) -> Path | None:
        return path if path.exists() else None

    @staticmethod
    def _load_mask(path: Path):
        if not path.exists():
            return None
        import nibabel as nib

        return np.asarray(nib.load(str(path)).dataobj) > 0.5

    @staticmethod
    def _single_volume_data(data: np.ndarray) -> np.ndarray:
        if data.ndim == 4 and data.shape[-1] == 1:
            return data[..., 0]
        return data
