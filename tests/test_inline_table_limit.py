"""The declared ``limits.inline_decision_table_rows`` is checked wherever a table is written inline
(fix/20261227-inline-decision-table-limit.md)."""

import dataclasses
import os
from types import SimpleNamespace

import pytest

import tricc_oo.converters.decision_table as decision_table
from tricc_oo.converters.capabilities import _check_expression, declared_statement
from tricc_oo.converters.cql_to_operation import transform_cql_to_operation
from tricc_oo.models.decision_table import read_table

TABLE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "projects", "capabilities", "tables",
                     "diazepam.yaml")


def _project(max_inline_rows=10):
    with open(TABLE, encoding="utf-8") as file:
        table = read_table(file.read(), TABLE)  # 9 rows, hit policy first
    return SimpleNamespace(decision_tables={"diazepam": table}, decision_table_max_inline_rows=max_inline_rows)


def _fhir(limit):
    statement = declared_statement("FHIRStrategy")
    assert "decision_table_calls" in statement.features
    return dataclasses.replace(statement, limits={"inline_decision_table_rows": limit})


def _warnings(statement, project, function="DMN", attribute="calculate", in_library=False):
    expr = transform_cql_to_operation(f"{function}('diazepam', \"weight\", \"age_in_months\")")
    issues = _check_expression(statement, project, "'dose'", attribute, expr, in_library)
    return [i for i in issues if i.code == "W_OUTPUT_LIMIT"]


def test_a_small_kept_table_is_written_inline_and_checked():
    """FHIRPath writes a table of at most decision_table_max_inline_rows rows inline."""
    warnings = _warnings(_fhir(5), _project(max_inline_rows=10))
    assert len(warnings) == 1
    assert "'diazepam' (9 rows)" in warnings[0].message and "limit of 5 rows" in warnings[0].message


def test_a_large_kept_table_is_a_lookup_and_not_checked():
    assert _warnings(_fhir(5), _project(max_inline_rows=8)) == []


def test_a_table_in_a_library_is_written_inline():
    """CQL writes the expansion of every kept call."""
    assert len(_warnings(_fhir(5), _project(max_inline_rows=8), in_library=True)) == 1


def test_a_list_call_is_written_inline():
    """FHIRPath has no lookup for rule_order."""
    assert len(_warnings(_fhir(5), _project(max_inline_rows=8), function="DMNList")) == 1


def test_the_built_in_limit_is_the_declared_one():
    statement = declared_statement("FHIRStrategy")
    assert statement.limits["inline_decision_table_rows"] == 50
    assert _warnings(statement, _project()) == []


def test_an_output_without_a_declared_limit_has_none():
    statement = declared_statement("DHIS2Strategy")
    assert "decision_table_calls" not in statement.features and not statement.limits
    assert _warnings(statement, _project()) == []


def test_an_inline_output_is_checked_against_its_declared_limit():
    statement = dataclasses.replace(declared_statement("DHIS2Strategy"), limits={"inline_decision_table_rows": 5})
    assert len(_warnings(statement, _project(max_inline_rows=0))) == 1


def test_the_limit_has_one_source():
    assert not hasattr(decision_table, "INLINE_WARNING_ROWS")


@pytest.mark.parametrize("in_library", [False, True])
def test_a_condition_is_checked_like_a_calculate(in_library):
    assert len(_warnings(_fhir(5), _project(), attribute="relevance", in_library=in_library)) == 1
