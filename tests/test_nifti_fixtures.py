from importlib import util
from pathlib import Path

import numpy as np

from decnef.decoder import DecoderScorer
from decnef.io.nifti import require_same_grid, same_grid, save_first_volume


def _nibabel_available() -> bool:
    return util.find_spec("nibabel") is not None


def test_same_grid_with_synthetic_nifti_files(tmp_path: Path) -> None:
    if not _nibabel_available():
        return
    import nibabel as nib

    affine = np.eye(4)
    ref = tmp_path / "ref.nii"
    same = tmp_path / "same.nii"
    shifted = tmp_path / "shifted.nii"
    nib.save(nib.Nifti1Image(np.zeros((2, 3, 4), dtype=np.float32), affine), ref)
    nib.save(nib.Nifti1Image(np.ones((2, 3, 4), dtype=np.float32), affine), same)
    shifted_affine = affine.copy()
    shifted_affine[0, 3] = 1.0
    nib.save(
        nib.Nifti1Image(np.ones((2, 3, 4), dtype=np.float32), shifted_affine),
        shifted,
    )

    assert same_grid(ref, same)
    assert not same_grid(ref, shifted)
    try:
        require_same_grid(ref, shifted, "shifted")
    except RuntimeError as exc:
        assert "shifted is not in the same grid" in str(exc)
    else:
        raise AssertionError("require_same_grid should reject shifted affine")


def test_save_first_volume_from_4d_nifti(tmp_path: Path) -> None:
    if not _nibabel_available():
        return
    import nibabel as nib

    data = np.zeros((2, 2, 2, 3), dtype=np.float32)
    data[..., 0] = 7.0
    data[..., 1] = 9.0
    epi_4d = tmp_path / "epi_4d.nii"
    first = tmp_path / "first.nii"
    nib.save(nib.Nifti1Image(data, np.eye(4)), epi_4d)

    out = save_first_volume(epi_4d, first)
    first_data = np.asanyarray(nib.load(str(out)).dataobj)

    assert out == first
    assert first_data.shape == (2, 2, 2)
    assert np.all(first_data == 7.0)


def test_decoder_scorer_reads_synthetic_decoder_nifti(tmp_path: Path) -> None:
    if not _nibabel_available():
        return
    import nibabel as nib

    decoder = np.zeros((2, 2, 2), dtype=np.float32)
    decoder[0, 0, 0] = 0.5
    decoder[1, 0, 0] = 2.0
    decoder_path = tmp_path / "decoder.nii"
    nib.save(nib.Nifti1Image(decoder, np.eye(4)), decoder_path)

    volume = np.zeros((2, 2, 2), dtype=np.float32)
    volume[0, 0, 0] = 4.0
    volume[1, 0, 0] = 3.0
    scorer = DecoderScorer(decoder_path)

    assert scorer.score_from_array(volume) == 8.0
