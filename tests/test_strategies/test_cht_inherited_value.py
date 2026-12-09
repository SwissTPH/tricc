"""CHT writes coalesce(., …) only in a question's own calculation.

See fix/20261209-cht-calculate-inherited-value.md.
"""

import os
import subprocess
import sys
import tempfile

import pandas as pd
import pytest

from tricc_oo.models.base import TriccOperation, TriccOperator, TriccReference
from tricc_oo.models.calculate import TriccNodeCalculate
from tricc_oo.models.tricc import TriccNodeDecimal
from tricc_oo.strategies.output.xlsform_cht import XLSFormCHTStrategy

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FIXTURE = os.path.join(REPO, "tests", "data", "yaml", "inheritance_calculate_rule.yaml")


def _strategy():
    return XLSFormCHTStrategy.__new__(XLSFormCHTStrategy)


def _inherited():
    return TriccOperation(TriccOperator.GET_INHERITED_VALUE, [TriccReference("a"), TriccReference("b")])


def test_question_keeps_its_own_value():
    strategy = _strategy()
    question = TriccNodeDecimal.model_construct(id="q", name="weight")
    with strategy.value_owner(question):
        assert strategy.get_tricc_operation_expression(_inherited()).startswith("coalesce(., ")


@pytest.mark.parametrize("owner", [None, TriccNodeCalculate.model_construct(id="c", name="severe")])
def test_no_dot_outside_a_question(owner):
    strategy = _strategy()
    with strategy.value_owner(owner):
        assert "coalesce(., " not in strategy.get_tricc_operation_expression(_inherited())


def _survey():
    with tempfile.TemporaryDirectory() as out:
        subprocess.run(
            [sys.executable, "tests/build.py", "-i", FIXTURE, "-o", out, "-I", "YamlStrategy",
             "-O", "XLSFormCHTStrategy"],
            cwd=REPO,
            check=True,
            capture_output=True,
            env={**os.environ, "PYTHONPATH": REPO},
        )
        survey = pd.read_excel(os.path.join(out, "inheritance_calculate_rule.xlsx"), "survey").fillna("")
    return {row["name"]: str(row["calculation"]) for _, row in survey.iterrows() if row["name"]}


def test_built_form():
    calculation = _survey()
    # the second weight question is pre-filled from the first and keeps what is typed
    assert calculation["weight_Vv_2"].startswith("coalesce(., ")
    # the second rule reads both weights; `.` there would be `severe` itself
    assert "${weight_Vv_2}" in calculation["severe"]
    assert "coalesce(., " not in calculation["severe"]
    assert all("coalesce(., " not in calculation[name] for name in calculation if name.startswith("severe"))
