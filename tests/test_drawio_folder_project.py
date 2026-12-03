"""A draw.io ``-i`` folder may hold ``tricc.yaml`` and decision tables
(fix/20261203-drawio-folder-tricc-yaml.md).

Without ``interventions``, the files collected from ``-i`` go to the input strategy:
``tricc.yaml`` and the ``decision_tables`` files are project files, never activities, and a
file the strategy does not read (a ``.yaml`` for ``DrawioStrategy``) is skipped.

    python -m pytest tests/test_drawio_folder_project.py -v
"""

from __future__ import annotations

import json
import logging
import os
import shutil

import pytest

from tricc_oo.converters.project_config import load_project_config_for_input
from tricc_oo.runner import build_jobs, collect_local_files, run_project_build

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.join(HERE, "data", "projects", "drawio_decision_tables")
YAML_ACTIVITY = os.path.join(HERE, "data", "projects", "decision_tables", "activities", "dosing.activity.yaml")


def _names(files):
    return [os.path.basename(f) for f in files]


def _tables_called(out_dir):
    """The decision tables the build's calls read (``<form>.data-needs.json``)."""
    [needs] = [f for f in os.listdir(out_dir) if f.endswith(".data-needs.json")]
    with open(os.path.join(out_dir, needs), encoding="utf-8") as handle:
        return json.dumps(json.load(handle))


def test_cli_folder_with_tricc_yaml_builds(tmp_path):
    """``tricc -i <folder>``: tricc.yaml is the config, tables/ the tables, dosing.drawio the drawing."""
    out = tmp_path / "out"
    assert run_project_build(PROJECT, str(out), cli_output_strategy="XLSFormStrategy") == 0
    assert any(f.endswith(".xlsx") for f in os.listdir(out))
    assert "diazepam" in _tables_called(out)


def test_build_py_folder_with_tricc_yaml_builds(tmp_path):
    """``tests/build.py -i <folder>`` lists .drawio, .yaml and .yml files itself and passes them on."""
    listed = sorted(
        os.path.join(PROJECT, name) for name in os.listdir(PROJECT) if name.endswith((".drawio", ".yaml", ".yml"))
    )
    assert "tricc.yaml" in _names(listed)
    out = tmp_path / "out"
    assert (
        run_project_build(PROJECT, str(out), cli_output_strategy="XLSFormStrategy", precollected_files=listed) == 0
    )
    assert "diazepam" in _tables_called(out)


def test_only_the_drawing_goes_to_drawio_strategy():
    config = load_project_config_for_input(PROJECT)
    [(intervention, files)] = build_jobs(PROJECT, config, "DrawioStrategy")
    assert intervention is None
    assert _names(files) == ["dosing.drawio"]
    # the folder listing itself still sees every input extension
    assert "tricc.yaml" in _names(collect_local_files(PROJECT))


def test_top_level_decision_table_is_not_an_activity(tmp_path):
    """A table listed in ``decision_tables`` next to the drawings is a table, for any input strategy."""
    shutil.copy(os.path.join(PROJECT, "tables", "diazepam.yaml"), tmp_path / "diazepam.yaml")
    shutil.copy(YAML_ACTIVITY, tmp_path / "dosing.activity.yaml")
    (tmp_path / "tricc.yaml").write_text(
        "title: T\ninput_strategy: YamlStrategy\ndecision_tables:\n  - diazepam.yaml\n", encoding="utf-8"
    )
    config = load_project_config_for_input(str(tmp_path))
    [(_, files)] = build_jobs(str(tmp_path), config, "YamlStrategy")
    assert _names(files) == ["dosing.activity.yaml"]


def test_yaml_file_in_drawio_folder_is_skipped_with_a_warning(tmp_path, caplog):
    shutil.copy(os.path.join(PROJECT, "dosing.drawio"), tmp_path / "dosing.drawio")
    shutil.copy(YAML_ACTIVITY, tmp_path / "dosing.activity.yaml")
    config = load_project_config_for_input(str(tmp_path))
    with caplog.at_level(logging.WARNING, logger="default"):
        [(_, files)] = build_jobs(str(tmp_path), config, "DrawioStrategy")
    assert _names(files) == ["dosing.drawio"]
    assert "dosing.activity.yaml" in caplog.text
    assert "DrawioStrategy" in caplog.text


@pytest.mark.parametrize(
    "strategy, kept", [("DrawioStrategy", "dosing.drawio"), ("YamlStrategy", "dosing.activity.yaml")]
)
def test_explicit_files_keep_the_strategy_extensions(tmp_path, strategy, kept):
    shutil.copy(os.path.join(PROJECT, "dosing.drawio"), tmp_path / "dosing.drawio")
    shutil.copy(YAML_ACTIVITY, tmp_path / "dosing.activity.yaml")
    inputs = ",".join(str(tmp_path / name) for name in ("dosing.drawio", "dosing.activity.yaml"))
    config = load_project_config_for_input(inputs)
    [(_, files)] = build_jobs(inputs, config, strategy)
    assert _names(files) == [kept]
