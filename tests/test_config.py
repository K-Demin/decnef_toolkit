from pathlib import Path

from decnef.config.schema import config_from_mapping


def test_config_from_mapping_normalizes_phase_encoding() -> None:
    cfg = config_from_mapping(
        {
            "subject": "sub-001",
            "session": "day-01",
            "paths": {
                "data_root": "raw",
                "incoming_root": "incoming",
                "output_root": "derivatives",
                "decoder": "decoder.nii",
                "epi": "func/trans/epi_4d.nii",
                "mni_template": "templates/MNI.nii.gz",
            },
            "scanner": {"tr": 1.0, "epi_phase_encoding": "pa"},
        },
        base_dir=Path("/tmp/decnef"),
    )
    assert cfg.scanner.epi_phase_encoding == "PA"
    assert cfg.realtime.voxel_norm_ref_volumes == 1
    assert cfg.decoder.roi_txt is None
    assert cfg.rt_ref_epi == Path(
        "/tmp/decnef/derivatives/sub-001/day-01/func/trans/rt_ref_epi.nii"
    )
    assert cfg.paths.epi == Path("/tmp/decnef/func/trans/epi_4d.nii")
    assert cfg.paths.mni_template == Path("/tmp/decnef/templates/MNI.nii.gz")


def test_default_pyhysco_fieldmap_path_keeps_legacy_name() -> None:
    cfg = config_from_mapping(
        {
            "subject": "sub-001",
            "session": "day-01",
            "paths": {
                "data_root": "/raw",
                "incoming_root": "/incoming",
                "output_root": "/derivatives",
                "decoder": "/decoder.nii",
            },
            "scanner": {"tr": 1.0},
        }
    )
    assert cfg.pyhysco_fieldmap == Path(
        "/derivatives/sub-001/day-01/fmap/pyhysco_epi-EstFieldMap.nii"
    )
