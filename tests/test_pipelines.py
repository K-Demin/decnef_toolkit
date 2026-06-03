from pathlib import Path

from decnef.config.schema import config_from_mapping
from decnef.preproc import build_preproc_plan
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
