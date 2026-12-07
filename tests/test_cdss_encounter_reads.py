"""Encounter reads (``requires``) and populates in XLSForm / ODK CDSS forms.

fix/20261206-cdss-encounter-read-rows.md: ODK reads no record, so each read is a hidden
``calculate`` row with an empty value; before the fix the forms referenced fields that had no
row and pyxform rejected them.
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
def test_encounter_reads_are_empty_calculates(tmp_path, strategy):
    path = _build(tmp_path, strategy)
    survey = pd.read_excel(path, sheet_name="survey", dtype=str).fillna("").set_index("name")
    for name in ("weight_Vv_1", "load_muac"):
        assert survey.loc[name, "type"] == "calculate"
        assert survey.loc[name, "calculation"] == "''"
    # the references still read them
    assert survey.loc["low_weight_note", "relevance"] == "${weight_Vv_1}<5"
    assert survey.loc["muac_note", "relevance"] == "${load_muac}<115"
    # one row each, before the first reference
    assert list(survey.index).count("weight_Vv_1") == 1
    assert list(survey.index).index("weight_Vv_1") < list(survey.index).index("low_weight_note")
    convert(xlsform=path)


def test_cht_encounter_reads_stay_in_the_inputs_group(tmp_path):
    path = _build(tmp_path, "XLSFormCHTStrategy")
    survey = pd.read_excel(path, sheet_name="survey", dtype=str).fillna("").set_index("name")
    assert survey.loc["weight_Vv_1", "calculation"] == "../inputs/contact/weight"
    assert list(survey.index).count("weight_Vv_1") == 1
