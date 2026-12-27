"""Facility retrievals asked at the start of an ODK form (feature/20261227-odk-facility-questions.md)."""

import glob
import logging
import os

import pandas as pd
import pytest

from tricc_oo.runner import run_project_build

PROJECT = os.path.join(os.path.dirname(__file__), "data", "projects", "odk_facility_questions")


def sheets(out, strategy, intervention):
    (form,) = glob.glob(os.path.join(str(out), strategy, intervention, "*.xlsx"))
    read = lambda name: pd.read_excel(form, sheet_name=name, dtype=str).fillna("")  # noqa: E731
    return read("survey"), read("choices")


@pytest.fixture(scope="module")
def odk(tmp_path_factory):
    out = tmp_path_factory.mktemp("odk")
    assert run_project_build(PROJECT, str(out), cli_output_strategy="XLSFormStrategy") in (0, None)
    return sheets(out, "XLSFormStrategy", "visit")


def test_facility_values_are_the_first_page(odk):
    survey, _ = odk
    names = survey["name"].tolist()
    assert names[0] == "facility_values" and survey["type"][0] == "begin_group"
    end = names.index("facility_values_end")
    assert set(names[1:end]) == {"r_malaria_risk", "r_oximeter", "r_district"}
    assert "calculate" not in set(survey.loc[survey["name"].isin(names[1:end]), "type"])


def test_answers_come_from_the_select_of_the_facility_intervention(odk):
    survey, choices = odk
    row = survey.set_index("name").loc["r_malaria_risk"]
    assert row["type"] == "select_one r_malaria_risk_values"
    assert row.filter(like="label").iloc[0] == "Malaria risk"
    listed = choices[choices["list_name"] == "r_malaria_risk_values"]
    assert set(listed["name"] if "name" in listed else listed["value"]) == {"malaria_high", "malaria_low"}


def test_type_by_data_type_without_a_select(odk):
    survey, _ = odk
    rows = survey.set_index("name")
    assert rows.loc["r_oximeter", "type"] == "select_one r_oximeter_values"  # yes / no
    assert rows.loc["r_district", "type"] == "text"


def test_expressions_read_the_answer(odk):
    survey, _ = odk
    relevance = survey.set_index("name").loc["malaria_advice"].filter(like="relevan").iloc[0]
    assert "${r_malaria_risk}" in relevance


def test_cht_still_reads_the_contact_summary(tmp_path):
    logging.disable(logging.CRITICAL)
    try:
        run_project_build(PROJECT, str(tmp_path), cli_output_strategy="XLSFormCHTStrategy")
    finally:
        logging.disable(logging.NOTSET)
    survey, _ = sheets(tmp_path, "XLSFormCHTStrategy", "visit")
    assert "facility_values" not in set(survey["name"])
    calc = survey.set_index("name").loc["r_malaria_risk"].filter(like="calculation").iloc[0]
    assert "contact-summary" in calc
