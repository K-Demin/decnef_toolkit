import sys

from decnef.external import render_command, run_command
from decnef.external.runner import merged_env
from decnef.external.tools import check_external_tools


def test_render_command_quotes_spaces() -> None:
    assert render_command(["antsApplyTransforms", "-i", "file with spaces.nii"]) == (
        "antsApplyTransforms -i 'file with spaces.nii'"
    )


def test_dry_run_does_not_execute_missing_command() -> None:
    result = run_command(["definitely-not-a-real-decnef-command"], dry_run=True)

    assert result.command == ("definitely-not-a-real-decnef-command",)
    assert result.returncode == 0
    assert result.stdout == ""
    assert result.stderr == ""


def test_run_command_captures_output() -> None:
    result = run_command([sys.executable, "-c", "print('ok')"])

    assert result.returncode == 0
    assert result.stdout.strip() == "ok"


def test_merged_env_overrides_values() -> None:
    env = merged_env({"DECNEF_TEST_VALUE": "yes"})

    assert env["DECNEF_TEST_VALUE"] == "yes"


def test_realtime_env_scope_excludes_offline_only_tools() -> None:
    names = {check.name for check in check_external_tools(scope="realtime")}

    assert "N4 bias correction" not in names
    assert "dcm2niix" in names
