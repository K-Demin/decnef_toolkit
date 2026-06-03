from pathlib import Path

from decnef.config.schema import config_from_mapping
from decnef.preproc import (
    build_preproc_plan,
    execute_preproc,
    nuisance_mask_products,
    prepare_pyhysco_fieldmap,
    pyhysco_phase_encoding_direction,
    pyhysco_polarity,
)
from decnef.realtime.fieldmap import resolve_ants_unwarp_inputs
from decnef.realtime import build_realtime_plan


def _cfg():
    return config_from_mapping(
        {
            "subject": "sub-001",
            "session": "day-01",
            "paths": {
                "data_root": "/raw",
                "incoming_root": "/incoming",
                "output_root": "/derivatives",
                "decoder": "/decoder.nii",
            },
            "scanner": {"tr": 1.0, "epi_phase_encoding": "PA"},
        }
    )


def test_preproc_plan_contains_fieldmap_mc_to_rt_reference() -> None:
    names = [step.name for step in build_preproc_plan(_cfg())]
    assert "AP/PA motion correction to RT EPI reference" in names
    assert "PyHySCO fieldmap construction" in names


def test_realtime_plan_motion_before_unwarp() -> None:
    names = [step.name for step in build_realtime_plan(_cfg())]
    assert names.index("Realtime motion correction") < names.index("Realtime fieldmap application")


def test_pyhysco_phase_encoding_mapping() -> None:
    assert pyhysco_phase_encoding_direction("AP") == 1
    assert pyhysco_phase_encoding_direction("PA") == 2
    assert pyhysco_polarity("AP") == 1
    assert pyhysco_polarity("PA") == -1


def test_prepare_pyhysco_fieldmap_dry_run_keeps_legacy_paths(tmp_path: Path) -> None:
    products = prepare_pyhysco_fieldmap(
        ap=tmp_path / "AP.nii.gz",
        pa=tmp_path / "PA.nii.gz",
        epi_ref=tmp_path / "func" / "trans" / "rt_ref_epi.nii",
        fmap_dir=tmp_path / "fmap",
        epi_phase_encoding="PA",
        pyhysco_src=tmp_path / "PyHySCO-main" / "src",
        dry_run=True,
    )
    assert products.ap_mc == tmp_path / "fmap" / "AP_mc.nii.gz"
    assert products.pa_mc == tmp_path / "fmap" / "PA_mc.nii.gz"
    assert products.ap_mean == tmp_path / "fmap" / "AP_mean.nii"
    assert products.pa_mean == tmp_path / "fmap" / "PA_mean.nii"
    assert products.pyhysco_fieldmap == tmp_path / "fmap" / "pyhysco_epi-EstFieldMap.nii"


def test_resolve_ants_unwarp_inputs_prefers_epi_aligned_outputs(tmp_path: Path) -> None:
    fmap_dir = tmp_path / "fmap"
    fmap_dir.mkdir()
    warp = fmap_dir / "AP2PA_epi_1InverseWarp.nii"
    affine = fmap_dir / "AP2PA_epi_0GenericAffine.mat"
    warp.touch()
    affine.touch()
    rt_ref = tmp_path / "func" / "trans" / "rt_ref_epi.nii"

    inputs = resolve_ants_unwarp_inputs(fmap_dir, "PA", rt_ref)

    assert inputs.warp == warp
    assert inputs.affine == affine
    assert inputs.reference == rt_ref


def test_execute_preproc_dry_run_resolves_core_products(tmp_path: Path) -> None:
    cfg = config_from_mapping(
        {
            "subject": "sub-001",
            "session": "day-01",
            "paths": {
                "data_root": str(tmp_path / "raw"),
                "incoming_root": str(tmp_path / "incoming"),
                "output_root": str(tmp_path / "derivatives"),
                "decoder": str(tmp_path / "decoder.nii"),
                "t1": str(tmp_path / "anat" / "T1.nii.gz"),
                "epi": str(tmp_path / "func" / "trans" / "epi_4d.nii"),
                "ap": str(tmp_path / "fmap" / "AP.nii.gz"),
                "pa": str(tmp_path / "fmap" / "PA.nii.gz"),
                "pyhysco_src": str(tmp_path / "PyHySCO-main" / "src"),
            },
            "scanner": {"tr": 1.0, "epi_phase_encoding": "PA"},
        }
    )

    products = execute_preproc(cfg, dry_run=True)

    assert products.anatomy.t1_n4 == cfg.subject_session_dir / "anat" / "T1_N4.nii"
    assert products.offline_motion.epi_mc == cfg.paths.epi.parent / "epi_mc.nii"
    assert products.offline_motion.rt_reference.epi == cfg.rt_ref_epi
    assert products.fieldmap.pyhysco_fieldmap == cfg.pyhysco_fieldmap
    assert products.offline_epi.epi_unwarped == cfg.paths.epi.parent / "epi_unwarped.nii"
    assert products.offline_epi.trans_epi_unwarped_mean == (
        cfg.trans_dir / "epi_unwarped_mean.nii"
    )
    assert products.epi_to_t1.composite == cfg.trans_dir / "epi2t1_Composite.h5"
    assert products.nuisance_masks.gs_mask == cfg.trans_dir / "epi_mask_mean.nii"
    assert products.nuisance_masks.slice_slab == cfg.trans_dir / "rt_slice_slab.nii"
    assert products.nuisance_masks.wm_epi == cfg.trans_dir / "rt_WM_mask.nii"
    assert products.nuisance_masks.vent_epi == cfg.trans_dir / "rt_Vent_mask.nii"


def test_nuisance_mask_products_keep_legacy_trans_paths(tmp_path: Path) -> None:
    products = nuisance_mask_products(tmp_path / "anat", tmp_path / "func" / "trans")
    assert products.gs_mask == tmp_path / "func" / "trans" / "epi_mask_mean.nii"
    assert products.slice_slab == tmp_path / "func" / "trans" / "rt_slice_slab.nii"
    assert products.wm_t1 == tmp_path / "func" / "trans" / "WM_T1.nii"
    assert products.vent_t1 == tmp_path / "func" / "trans" / "Vent_T1.nii"
    assert products.wm_epi == tmp_path / "func" / "trans" / "rt_WM_mask.nii"
    assert products.vent_epi == tmp_path / "func" / "trans" / "rt_Vent_mask.nii"
