"""The function registry and the catalogue generated from it (feature/20261226-function-registry.md §1, §3)."""

import json
import os
import shutil
import subprocess
import sys
from decimal import Decimal

import pytest

from tricc_oo.converters.cql_to_operation import FUNCTION_MAP, stored_data_functions
from tricc_oo.lang import generate
from tricc_oo.lang.functions import (
    FUNCTIONS,
    CqlFunction,
    Param,
    catalogue_json,
    cql_function,
    dump_catalogue,
    register_function,
)
from tricc_oo.models.base import TriccOperator
from tricc_oo.visitors.constant_eval import SUPPORTED_OPERATORS, evaluate_constant

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LANG = os.path.join(ROOT, "tricc_oo", "lang")


def _committed(name):
    with open(os.path.join(LANG, name), encoding="utf-8", newline="") as file:
        return file.read()


# ---------------------------------------------------------------- functions.json round trip


def test_generated_catalogue_is_the_committed_file():
    assert dump_catalogue() == _committed("functions.json")


def test_catalogue_entries_round_trip():
    committed = json.loads(_committed("functions.json"))
    assert catalogue_json() == committed
    for entry in committed["functions"]:
        function = FUNCTIONS[entry["name"]]
        assert [p.to_json() for p in map(Param.from_json, entry["params"])] == entry["params"]
        assert function.foldable is entry["foldable"]


def test_foldable_follows_from_an_evaluator():
    foldable = {name for name, f in FUNCTIONS.items() if f.foldable}
    assert foldable == {"Coalesce", "Concatenate", "Round", "Abs", "Min", "Max"}
    for name in foldable:
        assert FUNCTIONS[name].operator in SUPPORTED_OPERATORS


@pytest.mark.parametrize(
    "expression, value",
    [("Coalesce(null, 2, 3)", 2), ("Concatenate('a', 'b')", "ab"), ("Round(2.5)", 3), ("Round(-1.5)", -1),
     ("Round(1.25, 1)", 1.3), ("Abs(-4)", 4), ("Min(3, 1, 2)", 1), ("Max(3, 1, 2)", 3)],
)
def test_registered_evaluators_fold(expression, value):
    assert evaluate_constant(expression).value == value


# ---------------------------------------------------------------- consumers read the registry


def test_function_map_and_reads_come_from_the_registry():
    assert FUNCTION_MAP == {n: f.operator for n, f in FUNCTIONS.items() if f.operator is not None}
    assert FUNCTION_MAP["AgeInMonths"] == TriccOperator.AGE_MONTH
    assert stored_data_functions() == {n: f.reads for n, f in FUNCTIONS.items() if f.reads != "none"}
    assert stored_data_functions()["GetPatientValue"] == "patient"


# ---------------------------------------------------------------- registration


def test_a_function_is_registered_once():
    with pytest.raises(ValueError, match="registered twice"):
        register_function(CqlFunction(name="AgeInMonths"))


def test_reads_is_checked():
    with pytest.raises(ValueError, match="reads"):
        CqlFunction(name="X", reads="everything")


def test_decorator_registers_a_foldable_function():
    try:
        @cql_function("TestDouble", params=[Param("value", "Decimal")], returns="Decimal")
        def double(value):
            return value * 2

        assert FUNCTIONS["TestDouble"].foldable and FUNCTIONS["TestDouble"].evaluator(Decimal(2)) == 4
        assert FUNCTIONS["TestDouble"].to_json()["foldable"] is True
    finally:
        FUNCTIONS.pop("TestDouble", None)


# ---------------------------------------------------------------- drift check


@pytest.fixture
def lang_copy(tmp_path):
    for name in generate.generated_files():
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(os.path.join(LANG, name), target)
    return tmp_path


def test_drift_check_fails_on_a_stale_file(lang_copy):
    assert generate.stale(str(lang_copy)) == []
    path = lang_copy / "functions.json"
    path.write_text(path.read_text(encoding="utf-8").replace('"AgeInDays"', '"AgeInDayz"'), encoding="utf-8")
    assert generate.stale(str(lang_copy)) == [str(path)]
    assert generate.write(str(lang_copy)) == [str(path)]
    assert generate.stale(str(lang_copy)) == []


def test_gen_lang_script_check_passes_on_the_repository():
    result = subprocess.run(
        [sys.executable, os.path.join(ROOT, "scripts", "gen-lang.py"), "--check"], capture_output=True, text=True,
        cwd=ROOT,
    )
    assert result.returncode == 0, result.stderr
