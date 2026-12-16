"""``tricc_oo.cli.main``: where the output goes, how the log level maps, what reaches the runner."""
import logging

import pytest

from tricc_oo import cli


@pytest.fixture
def runner_calls(monkeypatch):
    calls = []

    def fake_run(in_path, out_path, **kwargs):
        calls.append((in_path, out_path, kwargs))
        return 7

    monkeypatch.setattr(cli, "run_project_build", fake_run)
    yield calls
    log = logging.getLogger("default")
    for handler in list(log.handlers):
        handler.close()
    log.handlers.clear()


def test_a_folder_input_defaults_the_output_to_a_sibling_output_folder(tmp_path, runner_calls):
    assert cli.main(["-i", str(tmp_path)]) == 7  # the runner's exit code is returned
    in_path, out_path, _ = runner_calls[0]
    assert in_path == str(tmp_path)
    assert out_path == str(tmp_path / "output")
    assert (tmp_path / "output" / "debug.log").exists()


def test_a_file_input_defaults_the_output_next_to_the_file(tmp_path, runner_calls):
    project = tmp_path / "flow.drawio"
    project.write_text("<mxfile/>")
    cli.main(["-i", str(project)])
    assert runner_calls[0][1] == str(tmp_path / "output")


def test_an_explicit_output_is_created_and_used(tmp_path, runner_calls):
    out = tmp_path / "a" / "b"
    cli.main(["-i", str(tmp_path), "-o", str(out)])
    assert runner_calls[0][1] == str(out)
    assert out.is_dir()


def test_strategy_overrides_reach_the_runner(tmp_path, runner_calls):
    cli.main(["-i", str(tmp_path), "-o", str(tmp_path / "o"), "-I", "YamlStrategy", "-O", "FHIRStrategy", "-T", "X"])
    assert runner_calls[0][2] == {
        "cli_input_strategy": "YamlStrategy",
        "cli_output_strategy": "FHIRStrategy",
        "test_strategy_name": "X",
        "cli_app_ids": None,
    }


def test_app_ids_reach_the_runner(tmp_path, runner_calls):
    cli.main(["-i", str(tmp_path), "-o", str(tmp_path / "o"), "--app-id", "bkm", "--app-id", "a,b"])
    assert runner_calls[0][2]["cli_app_ids"] == ["bkm", "a,b"]


def test_no_override_means_none(tmp_path, runner_calls):
    cli.main(["-i", str(tmp_path), "-o", str(tmp_path / "o")])
    assert runner_calls[0][2] == {
        "cli_input_strategy": None,
        "cli_output_strategy": None,
        "test_strategy_name": None,
        "cli_app_ids": None,
    }


@pytest.mark.parametrize(
    "flag, level",
    [
        ("d", logging.DEBUG),
        ("DEBUG", logging.DEBUG),
        ("w", logging.WARNING),
        ("i", logging.INFO),
        ("zzz", logging.INFO),
    ],
)
def test_log_level_flag(tmp_path, runner_calls, flag, level):
    cli.main(["-i", str(tmp_path), "-o", str(tmp_path / "o"), "-l", flag])
    assert logging.getLogger("default").level == level


def test_the_input_defaults_to_the_working_directory(tmp_path, runner_calls, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cli.main([])
    assert runner_calls[0][0] == str(tmp_path)
