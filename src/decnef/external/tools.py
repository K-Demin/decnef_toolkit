from __future__ import annotations

from dataclasses import dataclass
from importlib import util
from shutil import which


@dataclass(frozen=True)
class ToolSpec:
    name: str
    command: str
    purpose: str
    required_for: tuple[str, ...] = ("preproc", "realtime")


@dataclass(frozen=True)
class ToolCheck:
    name: str
    ok: bool
    location: str | None
    purpose: str


EXTERNAL_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec("dcm2niix", "dcm2niix", "DICOM to NIfTI conversion", ("preproc", "realtime")),
    ToolSpec("N4 bias correction", "N4BiasFieldCorrection", "T1 bias correction", ("preproc",)),
    ToolSpec("FastSurfer", "run_fastsurfer.sh", "T1 segmentation", ("preproc",)),
    ToolSpec("FSL MCFLIRT", "mcflirt", "AP/PA and EPI motion correction helper", ("preproc",)),
    ToolSpec("FSL FLIRT", "flirt", "Anatomical mask resampling", ("preproc",)),
    ToolSpec(
        "FSL copy geometry",
        "fslcpgeom",
        "Copy NIfTI geometry after registration",
        ("preproc",),
    ),
    ToolSpec("FSL fslmaths", "fslmaths", "Temporal means and image math", ("preproc",)),
    ToolSpec("ANTs registration", "antsRegistration", "EPI-to-T1 registration", ("preproc",)),
    ToolSpec(
        "ANTs apply",
        "antsApplyTransforms",
        "Apply EPI-to-T1/MNI transforms",
        ("preproc", "realtime"),
    ),
    ToolSpec("FreeSurfer binarize", "mri_binarize", "Anatomical masks", ("preproc",)),
    ToolSpec("SynthStrip", "mri_synthstrip", "Brain extraction", ("preproc",)),
    ToolSpec("SynthMorph", "mri_synthmorph", "T1-to-MNI registration", ("preproc",)),
    ToolSpec(
        "bash",
        "bash",
        "Shell wrapper for external neuroimaging tools",
        ("preproc", "realtime"),
    ),
)


PYTHON_PACKAGES: tuple[tuple[str, str], ...] = (
    ("numpy", "Numerical arrays"),
    ("scipy", "Statistics and signal helpers"),
    ("nibabel", "NIfTI I/O"),
    ("nilearn", "Resampling and QC plotting"),
    ("torch", "PyHySCO runtime and GPU helpers"),
    ("matplotlib", "QC plots"),
    ("watchdog", "Realtime incoming-file watcher"),
    ("yaml", "YAML config loading"),
)


def check_external_tools(scope: str | None = None) -> list[ToolCheck]:
    checks: list[ToolCheck] = []
    for spec in EXTERNAL_TOOLS:
        if scope is not None and scope not in spec.required_for:
            continue
        location = which(spec.command)
        checks.append(ToolCheck(spec.name, location is not None, location, spec.purpose))
    return checks


def check_python_packages() -> list[ToolCheck]:
    checks: list[ToolCheck] = []
    for module_name, purpose in PYTHON_PACKAGES:
        found = util.find_spec(module_name) is not None
        checks.append(ToolCheck(module_name, found, module_name if found else None, purpose))
    return checks


def format_checks(checks: list[ToolCheck]) -> str:
    lines = []
    for check in checks:
        status = "OK" if check.ok else "MISSING"
        loc = f" [{check.location}]" if check.location and check.location != check.name else ""
        lines.append(f"{status}: {check.name}{loc} - {check.purpose}")
    return "\n".join(lines)
