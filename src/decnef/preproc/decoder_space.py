from __future__ import annotations

import shlex
import warnings
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from decnef.external import run_command
from decnef.io.nifti import ensure_dir


@dataclass(frozen=True)
class DecoderSpaceProducts:
    epi_in_mni: Path
    roi_txt: Path
    qc_png: Path


def prepare_decoder_space_outputs(
    *,
    epi_mean: Path,
    run_dir: Path,
    trans_dir: Path,
    anat_dir: Path,
    decoder_template: Path,
    dry_run: bool = False,
    force: bool = False,
    make_qc: bool = True,
) -> DecoderSpaceProducts:
    run_dir = Path(run_dir) if dry_run else ensure_dir(Path(run_dir))
    trans_dir = Path(trans_dir) if dry_run else ensure_dir(Path(trans_dir))
    products = decoder_space_products(run_dir, trans_dir)
    decoder_template = Path(decoder_template)
    warp_t1_mni = Path(anat_dir) / "warp_T1_to_MNI_synth.nii"
    epi2t1 = trans_dir / "epi2t1_Composite.h5"

    if not dry_run:
        _require(epi_mean, "unwarped EPI mean")
        _require(decoder_template, "decoder/MNI template")
        _require(warp_t1_mni, "T1-to-MNI transform")
        _require(epi2t1, "EPI-to-T1 transform")

    if force or not products.epi_in_mni.exists():
        _apply_epi_mean_to_decoder_reference(
            epi_mean=epi_mean,
            decoder_template=decoder_template,
            output=products.epi_in_mni,
            warp_t1_mni=warp_t1_mni,
            epi2t1=epi2t1,
            dry_run=dry_run,
        )

    if dry_run:
        return products

    if force or not products.roi_txt.exists():
        write_decoder_roi_txt(
            decoder_template=decoder_template,
            epi_in_mni=products.epi_in_mni,
            out_txt=products.roi_txt,
        )

    if make_qc and (force or not products.qc_png.exists()):
        try:
            write_epi_in_mni_qc_plot(
                epi_in_mni=products.epi_in_mni,
                decoder_template=decoder_template,
                out_png=products.qc_png,
            )
        except ModuleNotFoundError as exc:
            warnings.warn(f"Skipping MNI QC plot because {exc.name} is not installed")

    return products


def decoder_space_products(run_dir: Path, trans_dir: Path) -> DecoderSpaceProducts:
    run_dir = Path(run_dir)
    trans_dir = Path(trans_dir)
    return DecoderSpaceProducts(
        epi_in_mni=trans_dir / "epi_in_MNI.nii",
        roi_txt=run_dir / "ROI_DECODER.txt",
        qc_png=trans_dir / "qc_epi_in_MNI.png",
    )


def write_decoder_roi_txt(
    *,
    decoder_template: Path,
    epi_in_mni: Path,
    out_txt: Path,
    bias_value: float = 0.0,
) -> Path:
    import nibabel as nib
    from nilearn import image

    decoder_img = nib.load(str(decoder_template))
    epi_img = nib.load(str(epi_in_mni))
    epi_on_decoder = image.resample_to_img(
        epi_img,
        decoder_img,
        interpolation="continuous",
        force_resample=True,
        copy_header=True,
    )
    export_decoder_roi_txt(
        stat_img=decoder_img,
        reference_img=epi_on_decoder,
        out_txt=out_txt,
        bias_value=bias_value,
    )
    return Path(out_txt)


def export_decoder_roi_txt(
    *,
    stat_img,
    reference_img,
    out_txt: Path,
    bias_value: float = 0.0,
) -> Path:
    dec = np.asanyarray(stat_img.get_fdata())
    ref = np.asanyarray(reference_img.get_fdata())
    if dec.shape != ref.shape:
        raise ValueError(f"Decoder/reference shapes differ: {dec.shape} vs {ref.shape}")

    mask = (np.abs(dec) > 1e-12) & np.isfinite(dec)
    coords = np.array(np.where(mask)).T
    nx, ny, nz = dec.shape

    out_txt = Path(out_txt)
    out_txt.parent.mkdir(parents=True, exist_ok=True)
    with out_txt.open("w", encoding="utf-8") as f:
        f.write(f"{nx} {ny} {nz}\n")
        f.write(f"{coords.shape[0]}\n")
        for i, j, k in coords:
            f.write(
                f"{i + 1} {j + 1} {k + 1} "
                f"{dec[i, j, k]:.6f} {ref[i, j, k]:.6f}\n"
            )
        f.write(f"0 0 0 {bias_value:.6f} 0\n")
    return out_txt


def write_epi_in_mni_qc_plot(
    *,
    epi_in_mni: Path,
    decoder_template: Path,
    out_png: Path,
    dpi: int = 300,
) -> Path:
    import matplotlib.pyplot as plt
    import nibabel as nib
    from nilearn import image, plotting

    epi_img = nib.load(str(epi_in_mni))
    decoder_img = nib.load(str(decoder_template))
    decoder_on_epi = image.resample_to_img(
        decoder_img,
        epi_img,
        interpolation="continuous",
        force_resample=True,
        copy_header=True,
    )
    cut_coords = plotting.find_xyz_cut_coords(decoder_on_epi)

    fig = plt.figure(figsize=(9, 9), dpi=dpi)
    display = plotting.plot_stat_map(
        decoder_on_epi,
        bg_img=epi_img,
        display_mode="ortho",
        cut_coords=cut_coords,
        threshold=None,
        annotate=True,
        axes=fig.add_subplot(111),
        title="EPI in MNI and decoder",
    )
    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    display.savefig(str(out_png), dpi=dpi)
    plt.close(fig)
    return out_png


def _apply_epi_mean_to_decoder_reference(
    *,
    epi_mean: Path,
    decoder_template: Path,
    output: Path,
    warp_t1_mni: Path,
    epi2t1: Path,
    dry_run: bool,
) -> None:
    q = shlex.quote
    command = (
        "antsApplyTransforms -d 3 "
        f"-i {q(str(epi_mean))} "
        f"-r {q(str(decoder_template))} "
        f"-o {q(str(output))} "
        f"-t {q(str(warp_t1_mni))} "
        f"-t {q(str(epi2t1))} "
        "-n Linear --float 1"
    )
    run_command(["bash", "-lc", command], dry_run=dry_run)


def _require(path: Path, label: str) -> None:
    if not Path(path).exists():
        raise FileNotFoundError(f"Missing {label}: {path}")
