"""A form computes again the calculates the form it requires computes but does not persist.

The Global ALMANACH after-test forms read ``age_in_months``, computed (not persisted) by the first
form's registration page. See feature/20261204-requires-derived-calculates.md.
"""

from __future__ import annotations

import glob
import os
import shutil

import pandas as pd
import pytest
import yaml

from tricc_oo.runner import run_project_build

FIXTURE = os.path.join(os.path.dirname(__file__), "data", "projects", "requires_derived_calculates")


def _survey(tmp_path, form="after", change=None):
    root = tmp_path / "project"
    shutil.copytree(FIXTURE, root)
    if change:
        change(root)
    assert run_project_build(str(root), str(root / "out")) == 0
    (path,) = glob.glob(str(root / "out" / "**" / f"{form}.xlsx"), recursive=True)
    return pd.read_excel(path, sheet_name="survey", dtype=str).fillna("").set_index("name")


def test_derived_calculates_are_computed_again_from_the_required_inputs(tmp_path):
    rows = _survey(tmp_path)
    # read from the encounter: the inputs the copied definition reads
    assert rows.loc["load_p_age_months", "calculation"] == "../inputs/contact/p_age_months"
    # computed again, the chain followed (age_in_days reads age_in_months)
    assert "${load_p_age_months}" in rows.loc["age_in_months", "calculation"]
    assert "${age_in_months}" in rows.loc["age_in_days", "calculation"]
    assert "${age_in_days}" in rows.loc["fast_breathing", "relevance"]


def test_a_calculate_drawn_here_too_is_a_later_version(tmp_path):
    def define_here(root):
        path = root / "activities" / "results.activity.yaml"
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        data["nodes"].append({"id": "t-d", "type": "calculate", "name": "age_in_days", "calculate": '"rr" * 0'})
        path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")

    rows = _survey(tmp_path, change=define_here)
    # the required form's value is the first version, read before the drawing here
    assert "${load_p_age_months}" in rows.loc["age_in_months", "calculation"]
    assert [n for n in rows.index if n.startswith("age_in_days")] == ["age_in_days_Vv_1", "age_in_days"]


def test_the_required_form_is_unchanged(tmp_path):
    rows = _survey(tmp_path, form="first")
    assert "${age_in_months}" in rows.loc["age_in_days", "calculation"]


def test_a_calculate_computed_from_the_flow_is_reported(tmp_path, caplog):
    def flow_calculate(root):
        first = root / "activities" / "registration.activity.yaml"
        data = yaml.safe_load(first.read_text(encoding="utf-8"))
        data["nodes"].append({"id": "r-t", "type": "calculate", "name": "test_ordered"})
        data["edges"].append({"id": "e9", "source": "r-weeks", "target": "r-t"})
        first.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        after = root / "activities" / "results.activity.yaml"
        data = yaml.safe_load(after.read_text(encoding="utf-8"))
        node = next(n for n in data["nodes"] if n["id"] == "t-n")
        node["relevance"] = '"test_ordered" is true'
        after.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")

    root = tmp_path / "project"
    shutil.copytree(FIXTURE, root)
    flow_calculate(root)
    # the reader still waits (nothing gives the value): the build stops, after the warning
    with pytest.raises(SystemExit):
        run_project_build(str(root), str(root / "out"))
    assert "W_REQUIRES_FLOW_CALCULATE: test_ordered" in caplog.text
