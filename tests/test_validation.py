from pathlib import Path

from decnef.cli import build_parser
from decnef.validation import compare_validation_outputs, format_validation_rows


def test_validate_outputs_reports_missing_and_numeric_diff(tmp_path: Path) -> None:
    old = tmp_path / "old"
    new = tmp_path / "new"
    (old / "func" / "1").mkdir(parents=True)
    (new / "func" / "1").mkdir(parents=True)
    (old / "func" / "1" / "scores.csv").write_text(
        "volume_idx,score_raw\n1,1.0\n2,2.0\n",
        encoding="utf-8",
    )
    (new / "func" / "1" / "scores.csv").write_text(
        "volume_idx,score_raw\n1,1.5\n2,2.0\n",
        encoding="utf-8",
    )

    rows = compare_validation_outputs(old_root=old, new_root=new, run="1")
    scores = next(row for row in rows if row.label == "scores")
    rt_ref = next(row for row in rows if row.label == "rt_ref_epi")

    assert scores.status == "diff"
    assert scores.numeric_max_abs_diff == 0.5
    assert rt_ref.status == "missing"


def test_validate_outputs_supports_extra_paths(tmp_path: Path) -> None:
    old = tmp_path / "old"
    new = tmp_path / "new"
    old.mkdir()
    new.mkdir()
    (old / "custom.txt").write_text("1 2 3\n", encoding="utf-8")
    (new / "custom.txt").write_text("1 2 4\n", encoding="utf-8")

    rows = compare_validation_outputs(
        old_root=old,
        new_root=new,
        extra=[("custom", "custom.txt")],
    )
    custom = next(row for row in rows if row.label == "custom")

    assert custom.status == "diff"
    assert custom.numeric_max_abs_diff == 1.0
    assert "custom" in format_validation_rows(rows)


def test_validate_outputs_parser() -> None:
    args = build_parser().parse_args(
        [
            "validate-outputs",
            "--old-root",
            "old",
            "--new-root",
            "new",
            "--run",
            "1",
            "--volume",
            "3",
            "--extra",
            "roi=func/trans/ROI_DECODER.txt",
            "--output-csv",
            "validation.csv",
        ]
    )

    assert args.old_root == Path("old")
    assert args.new_root == Path("new")
    assert args.run == "1"
    assert args.volume == [3]
    assert args.extra == ["roi=func/trans/ROI_DECODER.txt"]
    assert args.output_csv == Path("validation.csv")
