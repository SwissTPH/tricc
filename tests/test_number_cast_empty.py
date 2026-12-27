"""Regression tests for #178: the XLSForm family does not cast with number() a calculate whose
value can be empty (a function or decision table call, a nullable if / case).

``number('')`` is NaN, while ``''`` stays empty. See fix/20261209-mixed-branch-types.md §6.

Run with:
    python -m pytest tests/test_number_cast_empty.py -v
"""

import glob
import logging
import os
import tempfile

import pandas as pd
import pytest

from tests.helpers import load_yaml_project
from tricc_oo.converters.cql_to_operation import transform_cql_to_operation as t
from tricc_oo.models.base import TriccNull, TriccOperation, TriccOperator, TriccStatic
from tricc_oo.runner import run_project_build
from tricc_oo.serializers.xls_form import CHOICE_MAP, SURVEY_MAP, may_be_empty
from tricc_oo.strategies.output.xls_form import XLSFormStrategy
from tricc_oo.strategies.registry import get_output_strategy

HERE = os.path.dirname(__file__)
FIXTURE = os.path.join(HERE, "data", "yaml", "number_cast_empty.yaml")
FUNCTIONS = os.path.join(HERE, "data", "projects", "calculate_functions")
QUANTITIES = os.path.join(HERE, "data", "projects", "decision_table_quantities")


# --- the rule: may_be_empty -------------------------------------------------------------------


@pytest.mark.parametrize(
    "expr, expected",
    [
        (TriccNull(), True),
        (TriccStatic(""), True),
        (TriccStatic(1.5), False),
        (t("if \"a\" = 0 then 0.5 else 1"), False),
        (t("\"a\" + 1"), False),
        (t("if \"a\" = 0 then null else 1.5"), True),
        (t("if \"a\" = 0 then 1.5 else null"), True),
        (t("if \"a\" = 0 then 2 else if \"a\" = 1 then null else 3"), True),
        (TriccOperation(TriccOperator.IFS, [[t("\"a\" = 0"), TriccStatic(1)]]), True),  # no else: ''
        (TriccOperation(TriccOperator.IF, [t("\"a\" = 0"), TriccStatic(1)]), True),
        (t("case when \"a\" = 0 then 1 else 2 end"), False),
        (t("case \"a\" when 0 then 1 else null end"), True),
        (t("DrugDosage('x', \"w\")"), True),
        (t("Bmi(\"w\", \"h\")"), True),
        (t("if \"a\" = 0 then DrugDosage('x', \"w\") else 1"), True),
        (TriccOperation(TriccOperator.DMN_CALL, [t("1 + 1"), TriccStatic("t")]), True),
        (TriccOperation(TriccOperator.FUNCTION_CALL, [t("1 + 1"), TriccStatic("f")]), True),
        (TriccOperation(TriccOperator.PARENTHESIS, [TriccNull()]), True),
    ],
)
def test_may_be_empty(expr, expected):
    assert may_be_empty(expr) is expected


# --- the YAML fixture (XLSFormStrategy) --------------------------------------------------------


@pytest.fixture(scope="module")
def fixture_calculations():
    XLSFormStrategy.df_survey = pd.DataFrame(columns=SURVEY_MAP.keys())
    XLSFormStrategy.df_calculate = pd.DataFrame(columns=SURVEY_MAP.keys())
    XLSFormStrategy.df_choice = pd.DataFrame(columns=CHOICE_MAP.keys())
    with tempfile.TemporaryDirectory() as out_dir:
        strategy = get_output_strategy("XLSFormStrategy")(load_yaml_project(FIXTURE), out_dir)
        strategy.execute()
        survey = pd.read_excel(glob.glob(os.path.join(out_dir, "*.xlsx"))[0], sheet_name="survey", dtype=str)
    survey = survey.fillna("")
    return dict(zip(survey["name"], survey["calculation"]))


@pytest.mark.parametrize("name", ["zinc", "temp_plus", "fever"])
def test_value_that_cannot_be_empty_is_cast(fixture_calculations, name):
    assert fixture_calculations[name].startswith("number(")


@pytest.mark.parametrize("name", ["dose_or_null", "nested_null"])
def test_nullable_value_is_not_cast(fixture_calculations, name):
    assert fixture_calculations[name]
    assert not fixture_calculations[name].startswith("number(")


# --- projects with calls ---------------------------------------------------------------------


def _calculations(project, out, strategy, form):
    logging.disable(logging.WARNING)
    try:
        assert run_project_build(project, str(out), cli_output_strategy=strategy) == 0
    finally:
        logging.disable(logging.NOTSET)
    (path,) = glob.glob(str(out / "**" / form), recursive=True)
    survey = pd.read_excel(path, sheet_name="survey", dtype=str).fillna("")
    return dict(zip(survey["name"], survey["calculation"]))


@pytest.mark.parametrize("strategy", ["XLSFormStrategy", "XLSFormCHTStrategy"])
def test_function_call_with_a_number_is_not_cast(tmp_path, strategy):
    calc = _calculations(FUNCTIONS, tmp_path, strategy, "functions.xlsx")
    # each call is a hidden calculate (feature/20261227-function-bodies.md): neither it nor its reader
    # is cast when the function returns a number
    assert calc["fn_bmi_3"] == "coalesce(${weight},'') div (${bmi_bmi_height}*${bmi_bmi_height})"
    assert calc["bmi"] == "${fn_bmi_3}"
    assert calc["fn_bmi_1"] == "${r_last_weight} div (1.7*1.7)"
    assert calc["bmi_record"] == "${fn_bmi_1}"
    # a boolean is cast whatever it is: number() of a boolean is 0 or 1, never NaN
    assert calc["fn_isadult_1"] == "number(coalesce(${age_estimated},-2147483648)>=18)"
    assert calc["is_adult_Vv_1"] == "number(${fn_isadult_1})"


@pytest.mark.parametrize("strategy", ["XLSFormStrategy", "XLSFormCHTStrategy"])
def test_table_call_is_not_cast(tmp_path, strategy):
    form = "*.xlsx"
    calc = _calculations(QUANTITIES, tmp_path, strategy, form)
    assert calc["dose"]
    assert not calc["dose"].startswith("number(")
    # a comparison on the call is a boolean, still cast
    assert calc["big_dose"].startswith("number(")
