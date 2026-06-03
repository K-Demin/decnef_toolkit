from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from decnef.external import run_command
from decnef.io.nifti import ensure_dir, is_current_output


BRAIN_NO_CSF_LABELS: tuple[str, ...] = (
    "2", "3", "7", "8", "10", "11", "12", "13", "16", "17", "18", "26", "28",
    "41", "42", "46", "47", "49", "50", "51", "52", "53", "54", "58", "60",
    "77",
    "1002", "1003", "1005", "1006", "1007", "1008", "1009", "1010", "1011",
    "1012", "1013", "1014", "1015", "1016", "1017", "1018", "1019", "1020",
    "1021", "1022", "1023", "1024", "1025", "1026", "1027", "1028", "1029",
    "1030", "1031", "1034", "1035",
    "2002", "2003", "2005", "2006", "2007", "2008", "2009", "2010", "2011",
    "2012", "2013", "2014", "2015", "2016", "2017", "2018", "2019", "2020",
    "2021", "2022", "2023", "2024", "2025", "2026", "2027", "2028", "2029",
    "2030", "2031", "2034", "2035",
)


@dataclass(frozen=True)
class AnatomyProducts:
    t1_n4: Path
    fastsurfer_dir: Path
    aparc_aseg: Path
    brainmask_no_csf: Path
    brainmask_filled: Path
    t1_brain: Path
    t1_skullstrip_mask: Path
    t1_combined_mask: Path
    t1_to_mni_warp: Path | None = None
    t1_warped_to_mni: Path | None = None


def prepare_anatomy(
    *,
    t1: Path,
    anat_dir: Path,
    subject_id: str,
    mni_template: Path | None = None,
    dry_run: bool = False,
    force: bool = False,
    fastsurfer_device: str = "cuda",
) -> AnatomyProducts:
    anat_dir = Path(anat_dir) if dry_run else ensure_dir(Path(anat_dir))
    products = anatomy_products(anat_dir, subject_id, mni_template=mni_template)
    t1 = Path(t1)

    if force or not is_current_output(products.t1_n4, [t1]):
        run_command(
            ["N4BiasFieldCorrection", "-d", "3", "-i", str(t1), "-o", str(products.t1_n4)],
            dry_run=dry_run,
        )

    if force or not products.aparc_aseg.exists():
        run_command(
            [
                "run_fastsurfer.sh",
                "--t1",
                str(products.t1_n4),
                "--sid",
                subject_id,
                "--sd",
                str(products.fastsurfer_dir),
                "--threads",
                "max",
                "--seg_only",
                "--3T",
                "--device",
                fastsurfer_device,
            ],
            dry_run=dry_run,
        )

    _make_brain_masks(products, dry_run=dry_run, force=force)
    if mni_template is not None:
        _run_synthmorph(
            products.t1_n4,
            Path(mni_template),
            products.t1_to_mni_warp,
            products.t1_warped_to_mni,
            dry_run=dry_run,
            force=force,
        )
    return products


def anatomy_products(
    anat_dir: Path,
    subject_id: str,
    *,
    mni_template: Path | None = None,
) -> AnatomyProducts:
    anat_dir = Path(anat_dir)
    fastsurfer_dir = anat_dir / "fastsurfer"
    fs_mri_dir = fastsurfer_dir / subject_id / "mri"
    t1_to_mni_warp = anat_dir / "warp_T1_to_MNI_synth.nii" if mni_template else None
    t1_warped_to_mni = anat_dir / "T1_warped_to_MNI_synth.nii" if mni_template else None
    return AnatomyProducts(
        t1_n4=anat_dir / "T1_N4.nii",
        fastsurfer_dir=fastsurfer_dir,
        aparc_aseg=fs_mri_dir / "aparc.DKTatlas+aseg.deep.mgz",
        brainmask_no_csf=anat_dir / "brainmask_noCSF.nii",
        brainmask_filled=anat_dir / "brainmask_noCSF_filled.nii",
        t1_brain=anat_dir / "T1_brain.nii",
        t1_skullstrip_mask=anat_dir / "T1_mask_skull.nii",
        t1_combined_mask=anat_dir / "T1_combined_mask.nii",
        t1_to_mni_warp=t1_to_mni_warp,
        t1_warped_to_mni=t1_warped_to_mni,
    )


def _make_brain_masks(products: AnatomyProducts, *, dry_run: bool, force: bool) -> None:
    if force or not products.brainmask_no_csf.exists():
        run_command(
            [
                "mri_binarize",
                "--i",
                str(products.aparc_aseg),
                "--match",
                *BRAIN_NO_CSF_LABELS,
                "--o",
                str(products.brainmask_no_csf),
            ],
            dry_run=dry_run,
        )
    if force or not products.brainmask_filled.exists():
        run_command(
            ["fslmaths", str(products.brainmask_no_csf), "-fillh", str(products.brainmask_filled)],
            dry_run=dry_run,
        )
    if force or not (products.t1_brain.exists() and products.t1_skullstrip_mask.exists()):
        run_command(
            [
                "mri_synthstrip",
                "-i",
                str(products.t1_n4),
                "-o",
                str(products.t1_brain),
                "-m",
                str(products.t1_skullstrip_mask),
            ],
            dry_run=dry_run,
        )
    if force or not products.t1_combined_mask.exists():
        brainmask_resampled = products.t1_combined_mask.with_name("brainmask_resampled_to_T1.nii")
        run_command(
            [
                "flirt",
                "-in",
                str(products.brainmask_filled),
                "-ref",
                str(products.t1_skullstrip_mask),
                "-applyxfm",
                "-usesqform",
                "-out",
                str(brainmask_resampled),
            ],
            dry_run=dry_run,
        )
        run_command(
            [
                "fslmaths",
                str(brainmask_resampled),
                "-mul",
                str(products.t1_skullstrip_mask),
                str(products.t1_combined_mask),
            ],
            dry_run=dry_run,
        )


def _run_synthmorph(
    t1_n4: Path,
    mni_template: Path,
    warp: Path | None,
    warped: Path | None,
    *,
    dry_run: bool,
    force: bool,
) -> None:
    if warp is None or warped is None:
        return
    if not force and warp.exists() and warped.exists():
        return
    run_command(
        [
            "mri_synthmorph",
            "-g",
            "-t",
            str(warp),
            "-o",
            str(warped),
            str(t1_n4),
            str(mni_template),
        ],
        dry_run=dry_run,
    )
