"""Built-in WHO growth tables and the missing-table messages (fix/20261203-dmn-builtin-zscore.md).

A draw.io project without ``tricc.yaml`` calling ``Zscore('wfh', …)`` failed with
``E_DMN_TABLE_UNKNOWN``: only ``wfa`` was built in. Every WHO child growth standard table is now
built in, and using one is a ``W_DMN_TABLE_BUILTIN`` warning naming the node. A missing drug
table stays an error whose message says how to generate and add it.

    python -m pytest tests/test_dmn_builtin_tables.py -v
"""

from __future__ import annotations

import logging
import math
from types import SimpleNamespace

import pytest

from tricc_oo.converters.cql_to_operation import transform_cql_to_operation
from tricc_oo.converters.decision_table import check_project_tables, expand_decision_tables
from tricc_oo.data.anthro import builtin_decision_table, get_choice_rows, get_supported_tables
from tricc_oo.models.base import TriccOperation, TriccOperator, TriccReference, TriccStatic
from tricc_oo.models.decision_table import DecisionTable, DecisionTableError, TableColumn

#: the WHO child growth standards (0-5 years): id -> (x of the first female point, its l, m, s)
WHO_TABLES = {
    "wfa": (0.0, 0.3809, 3.2322, 0.14171),
    "wfh": (65.0, -0.3833, 7.2402, 0.09113),
    "wfl": (45.0, -0.3833, 2.4607, 0.09029),
    "lhfa": (0.0, 1.0, 49.1477, 0.0379),
    "bfa": (0.0, -0.0631, 13.3363, 0.09272),
    "hcfa": (0.0, 1.0, 33.8787, 0.03496),
    "acfa": (91.0, -0.1733, 13.0245, 0.08262),
    "tsfa": (91.0, 0.1882, 9.7533, 0.17525),
    "ssfa": (91.0, -0.2019, 7.7874, 0.18428),
}


@pytest.mark.parametrize("table_id", sorted(WHO_TABLES))
def test_every_who_growth_table_is_built_in(table_id):
    table = builtin_decision_table(table_id)
    assert table is not None, f"no built-in table {table_id!r}"
    assert [c.name for c in table.inputs] == ["sex", "x"]
    assert [c.name for c in table.outputs] == ["l", "m", "s"]
    x, l_, m, s = WHO_TABLES[table_id]
    first = next(r for r in get_choice_rows(table_id) if r["sex"] == "female")
    assert (first["y_min"], first["l"], first["m"], first["s"]) == (x, l_, m, s)


def test_the_aliases_name_the_same_tables():
    assert {"hfa", "lfa", "bmi"} <= get_supported_tables()
    assert builtin_decision_table("hfa").rules == builtin_decision_table("lhfa").rules
    assert builtin_decision_table("bmi").rules == builtin_decision_table("bfa").rules
    assert builtin_decision_table("hfa").id == "hfa"


def _evaluate(expr, env):
    """Evaluate a zscore expansion: arithmetic over ``IFS`` lookups on ``sex`` / ``x``."""
    if isinstance(expr, TriccStatic):
        return expr.value
    if isinstance(expr, TriccReference):
        return env[expr.value]
    assert isinstance(expr, TriccOperation), expr
    ref = expr.reference
    op = expr.operator
    if op == TriccOperator.IFS:
        for cond, value in ref:
            if _evaluate(cond, env):
                return float(_evaluate(value, env))
        return None
    values = [_evaluate(r, env) for r in ref]
    simple = {
        TriccOperator.PLUS: lambda v: sum(v),
        TriccOperator.MINUS: lambda v: v[0] - v[1],
        TriccOperator.MULTIPLIED: lambda v: math.prod(v),
        TriccOperator.DIVIDED: lambda v: v[0] / v[1],
        TriccOperator.POWER: lambda v: v[0] ** v[1],
        TriccOperator.AND: all,
        TriccOperator.EQUAL: lambda v: v[0] == v[1],
        TriccOperator.MORE_OR_EQUAL: lambda v: float(v[0]) >= float(v[1]),
        TriccOperator.LESS: lambda v: float(v[0]) < float(v[1]),
        TriccOperator.ISNOTNULL: lambda v: v[0] not in (None, ""),
        TriccOperator.CAST_NUMBER: lambda v: float(v[0]),
    }
    if op in simple:
        return simple[op](values)
    raise AssertionError(f"operator {op} not evaluated by the test")


def test_wfh_zscore_reads_the_who_values():
    """WHO weight-for-height, girl of 87.3 cm: the median weight is z = 0, l, m, s from the table."""
    tables = {}
    zscore = expand_decision_tables(transform_cql_to_operation("Zscore('wfh', \"sex\", \"h\", \"w\")"), tables)
    assert set(tables) == {"wfh"}
    row = next(r for r in get_choice_rows("wfh") if r["sex"] == "female" and r["y_min"] <= 87.3 < r["y_max"])
    assert row["y_min"] == pytest.approx(87.3)
    env = {"sex": "female", "h": 87.3, "w": row["m"]}
    assert _evaluate(zscore, env) == pytest.approx(0.0, abs=1e-9)
    env["w"] = 10.0
    expected = ((10.0 / row["m"]) ** row["l"] - 1) / (row["s"] * row["l"])
    assert _evaluate(zscore, env) == pytest.approx(expected)


def _project(expression, tables=None):
    activity = SimpleNamespace(name="measurements", nodes={})
    node = SimpleNamespace(name="WFH", activity=activity, expression_reference=transform_cql_to_operation(expression))
    activity.nodes["n"] = node
    return SimpleNamespace(pages={"measurements": activity}, library_calculates=[], decision_tables=tables or {})


def _warnings(caplog):
    return [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]


def test_a_built_in_table_is_used_with_a_warning(caplog):
    project = _project("Zscore('wfh', \"p_sex\", \"CHE.B6.DE10\", \"CHE.B6.DE07\")")
    with caplog.at_level(logging.WARNING, logger="default"):
        assert check_project_tables(project) == {"wfh"}
    builtin = [w for w in _warnings(caplog) if w.startswith("W_DMN_TABLE_BUILTIN")]
    assert len(builtin) == 1, _warnings(caplog)
    message = builtin[0]
    assert "node 'WFH' (measurements)" in message
    assert "'wfh'" in message
    assert "tables/wfh.yaml" in message and "decision_tables" in message and "tricc.yaml" in message
    assert "'male'" in message and "'female'" in message  # the sex values the table reads


def test_a_project_table_wins_over_the_built_in_one(caplog):
    own = DecisionTable(
        id="wfh",
        inputs=[TableColumn(name="sex"), TableColumn(name="x", type="decimal")],
        outputs=[TableColumn(name=n, type="decimal") for n in ("l", "m", "s")],
        rules=[["-", "-", "1", "2", "3"]],
    )
    project = _project("Zscore('wfh', \"p_sex\", \"h\", \"w\")", {"wfh": own})
    with caplog.at_level(logging.WARNING, logger="default"):
        check_project_tables(project)
    assert project.decision_tables["wfh"] is own
    assert not [w for w in _warnings(caplog) if w.startswith("W_DMN_TABLE_BUILTIN")]


def test_an_unknown_zscore_table_lists_the_built_in_ones():
    with pytest.raises(DecisionTableError) as exc:
        check_project_tables(_project("Zscore('nope', \"p_sex\", \"h\", \"w\")"))
    assert exc.value.code == "E_DMN_TABLE_UNKNOWN"
    assert "wfh" in exc.value.message and "lhfa" in exc.value.message


def test_a_missing_drug_table_says_how_to_add_it():
    with pytest.raises(DecisionTableError) as exc:
        check_project_tables(_project("DrugDosage('diazepam', \"age_in_months\", \"CHE.B6.DE07\")"))
    assert exc.value.code == "E_DMN_TABLE_UNKNOWN"
    message = exc.value.message
    prefix = "node 'WFH' (measurements) expression_reference: DrugDosage: no decision table 'diazepam'"
    assert message.startswith(prefix)
    assert "python -m tricc_oo.tools.drugs_js_to_tables" in message  # generates the tables
    assert "tables/diazepam.yaml" in message
    assert "decision_tables: [tables/*.yaml]" in message  # how to list them in tricc.yaml
    assert "first -i folder" in message  # where tricc.yaml is read; no CLI option for tables


def _with_sex_select(project, codes):
    """Add a ``p_sex`` select whose options answer ``codes`` (as draw.io content does)."""
    select = SimpleNamespace(name="p_sex", options={})
    select.options = {i: SimpleNamespace(name=code, select=select) for i, code in enumerate(codes)}
    project.pages["measurements"].nodes["sex"] = select
    return project


def test_sex_codes_the_built_in_table_never_matches_are_named(caplog):
    """UAT shape: ``p_sex`` answers CHE.A.DE17 / CHE.A.DE18, the WHO table reads 'male' / 'female'."""
    project = _with_sex_select(
        _project("Zscore('wfh', \"p_sex\", \"CHE.B6.DE10\", \"CHE.B6.DE07\")"), ["CHE.A.DE17", "CHE.A.DE18"]
    )
    with caplog.at_level(logging.WARNING, logger="default"):
        check_project_tables(project)
    codes = [w for w in _warnings(caplog) if w.startswith("W_DMN_INPUT_CODES")]
    assert len(codes) == 1, _warnings(caplog)
    message = codes[0]
    assert "node 'WFH' (measurements)" in message and "'wfh'" in message
    assert "'p_sex'" in message and "'CHE.A.DE17', 'CHE.A.DE18'" in message  # the codes found
    assert "'male'" in message and "'female'" in message  # the codes expected
    assert "always empty" in message
    assert "tables/wfh.yaml" in message


def test_sex_codes_male_female_give_no_code_warning(caplog):
    project = _with_sex_select(_project("Zscore('wfh', \"p_sex\", \"h\", \"w\")"), ["male", "female"])
    with caplog.at_level(logging.WARNING, logger="default"):
        check_project_tables(project)
    assert not [w for w in _warnings(caplog) if w.startswith("W_DMN_INPUT_CODES")]


def test_sex_codes_are_not_checked_against_a_project_table(caplog):
    own = DecisionTable(
        id="wfh",
        inputs=[TableColumn(name="sex"), TableColumn(name="x", type="decimal")],
        outputs=[TableColumn(name=n, type="decimal") for n in ("l", "m", "s")],
        rules=[["-", "-", "1", "2", "3"]],
    )
    project = _with_sex_select(_project("Zscore('wfh', \"p_sex\", \"h\", \"w\")", {"wfh": own}), ["CHE.A.DE17"])
    with caplog.at_level(logging.WARNING, logger="default"):
        check_project_tables(project)
    assert not [w for w in _warnings(caplog) if w.startswith("W_DMN_INPUT_CODES")]
