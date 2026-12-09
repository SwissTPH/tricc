"""Regression tests for #177: the type of an if / ifs / case comes from all its result branches.

``null`` and untyped calls do not count, a call is never typed from its first operand, and the
import reports branches of different types (``E_CQL_MIXED_BRANCH_TYPES``).
See fix/20261209-mixed-branch-types.md.

Run with:
    python -m pytest tests/test_mixed_branch_types.py -v
"""

import glob
import os
import tempfile

import pandas as pd
import pytest

from tests.helpers import load_yaml_project
from tricc_oo.converters.cql_library import FunctionSignature
from tricc_oo.converters.cql_to_operation import transform_cql_to_operation as t
from tricc_oo.models.base import TriccOperation, TriccOperator, TriccReference, TriccStatic
from tricc_oo.models.decision_table import DecisionTable, TableColumn, decode_table
from tricc_oo.serializers.xls_form import CHOICE_MAP, SURVEY_MAP
from tricc_oo.strategies.output.xls_form import XLSFormStrategy
from tricc_oo.strategies.registry import get_output_strategy
from tricc_oo.visitors.expression_checks import (
    E_CQL_MIXED_BRANCH_TYPES,
    ExpressionTypeError,
    check_branch_types,
)

FIXTURE = os.path.join(os.path.dirname(__file__), "data", "yaml", "mixed_branch_types.yaml")


# --- the model: get_datatype ------------------------------------------------------------------


@pytest.mark.parametrize(
    "cql, expected",
    [
        ("if \"a\" = 0 then false else 'Low'", "mixed"),
        ("if \"a\" = 0 then 'Low' else false", "mixed"),
        ("if \"a\" = 0 then 1 else 'Low'", "mixed"),
        ("case when \"a\" = 0 then false when \"a\" = 1 then 'Low' else 'High' end", "mixed"),
        ("if \"a\" = 0 then null else 'Low'", "string"),
        ("if \"a\" = 0 then 'Low' else null", "string"),
        ("case when \"a\" = 0 then null when \"a\" = 1 then 'Low' else 'High' end", "string"),
        ("if \"a\" = 0 then null else null", None),
        ("if \"a\" = 0 then DrugDosage('x', \"w\") else 'Low'", "string"),
        ("if \"a\" = 0 then Foo(\"w\") else 1", "number"),
        ("if \"a\" = 0 then 1.5 else 2", "number"),
        ("if \"a\" = 0 then '3' else 'Low'", "string"),
        ("if \"a\" = 0 then true else \"a\" > 1", "boolean"),
    ],
)
def test_branch_datatype(cql, expected):
    assert t(cql).get_datatype() == expected


@pytest.mark.parametrize("cql", ["DrugDosage('x', \"w\")", "DMN('x', \"w\")", "Foo(\"w\")", "MyFunc(1, \"w\")"])
def test_call_is_not_typed_from_its_first_operand(cql):
    assert t(cql).get_datatype() is None


def test_node_branch_does_not_conflict():
    """A reference (a node once bound) is weak: a literal branch wins, else the old first type."""
    op = TriccOperation(TriccOperator.IF, [TriccReference("c"), TriccReference("calc"), TriccStatic("Low")])
    assert op.get_datatype() == "string"


@pytest.mark.parametrize(
    "value, expected",
    [("Low", "string"), (1.5, "number"), (-2, "number"), ("3", "number"), (True, "boolean"), (1, "number")],
)
def test_literal_datatype(value, expected):
    assert TriccStatic(value).get_datatype() == expected


def test_reference_is_untyped():
    assert TriccReference("a").get_datatype() is None


# --- the import check -------------------------------------------------------------------------


class _Activity:
    name = "Measurements"


class _Node:
    def __init__(self, name, expression):
        self.name = name
        self.id = name
        self.activity = _Activity()
        self.expression = expression


class _Project:
    def __init__(self, cql, decision_tables=None, function_signatures=None, aliases=None):
        page = type("Page", (), {})()
        page.nodes = {"n": _Node("CHE.B6.DE04", t(cql))}
        self.pages = {"p": page}
        self.library_calculates = []
        self.decision_tables = decision_tables or {}
        self.function_signatures = function_signatures or {}
        self.aliases = aliases or {}


TYPED = DecisionTable(
    id="typed", inputs=[TableColumn(name="w", type="decimal")], outputs=[TableColumn(name="dose", type="string")]
)
UNTYPED = decode_table(
    {"id": "untyped", "inputs": [{"name": "w", "type": "decimal"}], "outputs": [{"name": "dose"}], "rules": []}
)
TABLES = {"typed": TYPED, "untyped": UNTYPED}


@pytest.mark.parametrize(
    "cql, types",
    [
        ("if \"a\" = 0 then false else 'Low'", "boolean, string"),
        ("if \"a\" = 0 then 'Low' else false", "boolean, string"),
        ("if \"a\" = 0 then 1 else 'Low'", "number, string"),
        ("case when \"a\" = 0 then false when \"a\" = 1 then 'Low' else 'High' end", "boolean, string"),
        ("if \"a\" = 0 then DMN('typed', \"w\") else 1", "number, string"),
        ("if \"a\" = 0 then DMNList('typed', \"w\") else 'Low'", "list, string"),
        ("if \"a\" = 0 then Bmi(\"w\") else 'Low'", "number, string"),
        ("if \"a\" = 0 then Zscore('wfa', \"s\", \"w\") else 'Low'", "number, string"),
        ("if \"a\" = 0 then 'x' else if \"a\" = 1 then false else 'y'", "boolean, string"),
    ],
)
def test_check_reports_mixed_branches(cql, types):
    project = _Project(cql, TABLES, {"bmi": FunctionSignature("Bmi", "decimal")})
    with pytest.raises(ExpressionTypeError) as raised:
        check_branch_types(project)
    assert raised.value.code == E_CQL_MIXED_BRANCH_TYPES
    message = str(raised.value)
    assert "'CHE.B6.DE04' (Measurements)" in message
    assert f"({types})" in message
    assert "the " in message


@pytest.mark.parametrize(
    "cql",
    [
        "if \"a\" = 0 then null else 'Low'",
        "if \"a\" = 0 then DMN('untyped', \"w\") else 1",
        "if \"a\" = 0 then DMN('typed', \"w\") else 'Low'",
        "if \"a\" = 0 then Foo(\"w\") else 1",
        "if \"a\" = 0 then Untyped(\"w\") else 1",
        "if \"a\" = 0 then \"calc\" else 'Low'",
        "if \"a\" = 0 then 1 else 2.5",
        "if \"a\" = 0 then '1' else 'Low'",
    ],
)
def test_check_accepts(cql):
    signatures = {"untyped": FunctionSignature("Untyped", "string", typed=False)}
    assert check_branch_types(_Project(cql, TABLES, signatures)) == []


def test_untyped_table_output_column():
    assert UNTYPED.outputs[0].typed is False
    assert TYPED.outputs[0].typed is True


# --- end to end (YamlStrategy) ----------------------------------------------------------------


def test_yaml_import_reports_mixed_branches():
    with pytest.raises(ExpressionTypeError) as raised:
        load_yaml_project(FIXTURE)
    assert raised.value.code == E_CQL_MIXED_BRANCH_TYPES
    assert "'category'" in str(raised.value)


def test_yaml_null_branch_builds_without_number_cast(tmp_path):
    with open(FIXTURE, encoding="utf-8") as f:
        text = f.read().replace("then false else", "then null else")
    fixture = tmp_path / "mixed_branch_types_null.yaml"
    fixture.write_text(text, encoding="utf-8")
    XLSFormStrategy.df_survey = pd.DataFrame(columns=SURVEY_MAP.keys())
    XLSFormStrategy.df_calculate = pd.DataFrame(columns=SURVEY_MAP.keys())
    XLSFormStrategy.df_choice = pd.DataFrame(columns=CHOICE_MAP.keys())
    with tempfile.TemporaryDirectory() as out_dir:
        strategy = get_output_strategy("XLSFormStrategy")(load_yaml_project(str(fixture)), out_dir)
        strategy.execute()
        survey = pd.read_excel(glob.glob(os.path.join(out_dir, "*.xlsx"))[0], sheet_name="survey")
    rows = survey[survey["name"].astype(str).str.contains("category")]
    assert len(rows) >= 1
    calculation = str(rows.iloc[0]["calculation"])
    assert "'Low'" in calculation
    assert not calculation.startswith("number(")
