"""Table functions, built-in tables and their messages come from the lang package (#139).

fix/20261216-builtin-tables-lang.md: ``TABLE_FUNCTIONS``, ``BUILTIN_ALIASES``, the WHO table
registry and the ``E_DMN_TABLE_UNKNOWN`` / ``W_DMN_TABLE_BUILTIN`` texts were written in Python;
DrawTRICC kept its own copy. They are now read from ``tricc_oo/lang`` (``functions.json``,
``tables.json``, ``errors.json``), which the editor pins.

    python -m pytest tests/test_builtin_tables_lang.py -v
"""

from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

from tricc_oo.converters.cql_to_operation import transform_cql_to_operation
from tricc_oo.converters.decision_table import check_project_tables
from tricc_oo.converters.lang_data import (
    builtin_aliases,
    builtin_tables,
    catalogue,
    growth_functions,
    lang_version,
    load_lang_json,
    render_message,
    table_functions,
    table_kind,
)
from tricc_oo.data.anthro import get_supported_tables
from tricc_oo.data.anthro.registry import WHO_TABLES, WHO_TABLE_ALIASES
from tricc_oo.models.decision_table import (
    BUILTIN_ALIASES,
    TABLE_FUNCTIONS,
    DecisionTable,
    DecisionTableError,
    TableColumn,
)

ANTHRO_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "tricc_oo", "data", "anthro")
CASES = load_lang_json("errors.json")["message_cases"]


def test_lang_version_is_1_2_0_or_later():
    # the table facts came in 1.2.0; 1.3.0 added the output messages (feature/20261217-output-options.md)
    assert tuple(int(p) for p in lang_version().split(".")) >= (1, 2, 0)


# ---------------------------------------------------------------- functions.json


def test_table_functions_come_from_the_catalogue():
    assert TABLE_FUNCTIONS == table_functions() == ("DMN", "DMNFirst", "DMNList")


def test_the_z_score_functions_read_a_growth_table():
    assert set(growth_functions()) == {"Zscore", "Izscore", "ZScore", "iZScore"}
    for name in growth_functions():
        entry = catalogue()[name]
        assert entry["lms"] is True
        assert [p["name"] for p in entry["params"]] == ["chart", "sex", "x", "value"]


def test_drug_dosage_is_a_builtin_alias_of_dmn():
    assert builtin_aliases() == {"DrugDosage": ("DMN", ("table", "age", "weight"))}
    assert table_kind("DrugDosage") == "decision"
    assert {n: (a.function, a.args) for n, a in BUILTIN_ALIASES.items()} == {
        "DrugDosage": ("DMN", ["table", "age", "weight"])
    }


def _project(expression, tables=None):
    activity = SimpleNamespace(name="measurements", nodes={})
    node = SimpleNamespace(name="WFH", activity=activity, expression_reference=transform_cql_to_operation(expression))
    activity.nodes["n"] = node
    return SimpleNamespace(pages={"measurements": activity}, library_calculates=[], decision_tables=tables or {})


@pytest.mark.parametrize("name", sorted(n for n in catalogue() if table_kind(n)))
def test_every_function_with_a_table_param_is_checked(name):
    arity = {"decision": "'nope', \"a\", \"b\"", "growth": "'nope', \"sex\", \"x\", \"y\""}[table_kind(name)]
    with pytest.raises(DecisionTableError) as exc:
        check_project_tables(_project(f"{name}({arity})"))
    assert exc.value.code == "E_DMN_TABLE_UNKNOWN"


# ---------------------------------------------------------------- tables.json


def test_every_growth_table_has_its_data_file_and_the_reverse():
    growth = {e["data"] for e in builtin_tables().values() if e["kind"] == "growth"}
    data = {f for f in os.listdir(ANTHRO_DIR) if f.endswith(".json")}
    assert growth == data


def test_the_registry_is_tables_json():
    entries = builtin_tables()
    assert set(WHO_TABLES) == set(entries)
    assert WHO_TABLE_ALIASES == {a: t for t, e in entries.items() for a in e["aliases"]}
    assert get_supported_tables() == set(entries) | set(WHO_TABLE_ALIASES)
    # the texts of #135
    assert WHO_TABLES["wfh"] == ("wfh.json", "height in cm, 65-120")
    assert WHO_TABLES["wfa"] == ("wfa.json", "age in days")
    assert WHO_TABLES["acfa"] == ("acfa.json", "age in days, from 91")


# ---------------------------------------------------------------- errors.json messages


@pytest.mark.parametrize("case", CASES, ids=lambda c: f"{c['code']}-{c['surface']}-{c['values'].get('table')}")
def test_message_vector(case):
    assert render_message(case["code"], case["surface"], case["hints"], **case["values"]) == case["rendered"]


def test_every_message_has_both_surfaces():
    for code, message in load_lang_json("errors.json")["messages"].items():
        assert set(message["fix"]) == {"export", "editor"}, code
        assert message["severity"] == {"W": "warning", "I": "info", "E": "error"}[code[0]], code


# ---------------------------------------------------------------- E_DMN_LMS_COLUMNS


def _lms_table(inputs, outputs):
    return DecisionTable(
        id="wfh",
        inputs=[TableColumn(name=n) for n in inputs],
        outputs=[TableColumn(name=n, type="decimal") for n in outputs],
        rules=[["-"] * (len(inputs) + len(outputs))],
    )


def test_a_project_growth_table_without_lms_columns_is_named():
    project = _project("Zscore('wfh', \"p_sex\", \"h\", \"w\")", {"wfh": _lms_table(["sex", "height"], ["l", "m"])})
    with pytest.raises(DecisionTableError) as exc:
        check_project_tables(project)
    assert exc.value.code == "E_DMN_LMS_COLUMNS"
    assert "lacks 'x', 's'" in exc.value.message
    assert exc.value.message.startswith("node 'WFH' (measurements) expression_reference: Zscore: table 'wfh'")


def test_a_project_growth_table_with_lms_columns_passes():
    project = _project("Izscore('wfh', \"p_sex\", \"h\", \"z\")", {"wfh": _lms_table(["sex", "x"], ["l", "m", "s"])})
    assert check_project_tables(project) == {"wfh"}
