"""Encounter reads (``requires``) and populates in XLSForm / ODK CDSS forms.

fix/20261206-cdss-encounter-read-rows.md: ODK reads no record, so each read is asked again: a
question with the concept's label and type, not required, no relevance; before the fix the forms
referenced fields that had no row and pyxform rejected them.
"""

from __future__ import annotations

import glob
import logging

import pandas as pd
import pytest
from pyxform.xls2xform import convert

from tricc_oo.runner import run_project_build

from tests.test_requires import REQUIRES


def _build(tmp_path, strategy):
    logging.disable(logging.WARNING)
    try:
        assert run_project_build(str(REQUIRES), str(tmp_path / "out"), cli_output_strategy=strategy) == 0
    finally:
        logging.disable(logging.NOTSET)
    (path,) = glob.glob(str(tmp_path / "out" / "**" / "consult.xlsx"), recursive=True)
    return path


@pytest.mark.parametrize("strategy", ["XLSFormStrategy", "XLSFormCDSSStrategy"])
def test_encounter_reads_are_asked_again(tmp_path, strategy):
    path = _build(tmp_path, strategy)
    survey = pd.read_excel(path, sheet_name="survey", dtype=str).fillna("")
    label = next(c for c in survey.columns if c.startswith("label"))
    rows = survey.set_index("name")
    for name, text in (("weight_Vv_1", "Weight (kg)"), ("load_muac", "MUAC (mm)")):
        row = rows.loc[name]
        assert row["type"] == "decimal"
        assert row[label] == text
        assert row["required"] == "" and row["relevance"] == "" and row["calculation"] == ""
    # in a first page, before the first reference
    names = list(survey["name"])
    assert names.index("values_recorded_earlier") < names.index("weight_Vv_1") < names.index("low_weight_note")
    assert rows.loc["values_recorded_earlier", "appearance"] == "field-list"
    assert names.count("weight_Vv_1") == 1
    # the references still read them
    assert rows.loc["low_weight_note", "relevance"] == "${weight_Vv_1}<5"
    assert rows.loc["muac_note", "relevance"] == "${load_muac}<115"
    convert(xlsform=path)


def test_cht_encounter_reads_are_not_asked_again(tmp_path):
    # CHT reads the value (consult is on demand: from the contact summary, #163), never asks it
    path = _build(tmp_path, "XLSFormCHTStrategy")
    survey = pd.read_excel(path, sheet_name="survey", dtype=str).fillna("").set_index("name")
    assert survey.loc["weight_Vv_1", "calculation"] == "coalesce(instance('contact-summary')/context/weight_P1D,'')"
    assert list(survey.index).count("weight_Vv_1") == 1
    assert "values_recorded_earlier" not in survey.index
