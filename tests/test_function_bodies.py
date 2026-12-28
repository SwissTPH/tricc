"""Calculate functions written once where the output can, one calculate per distinct call elsewhere
(feature/20261227-function-bodies.md, phase 1).

Run with:
    python -m pytest tests/test_function_bodies.py -v
"""

from __future__ import annotations

import glob
import json
import logging
import os

import pandas as pd
import pytest

from tricc_oo.converters.cql_library import FunctionError
from tricc_oo.models.base import TriccOperation, TriccOperator, TriccReference, TriccStatic
from tricc_oo.models.calculate import TriccNodeCalculate
from tricc_oo.runner import load_input_project, read_input_file_contents, run_project_build
from tricc_oo.strategies.output.capabilities import Feature, declares_feature
from tricc_oo.strategies.registry import get_output_strategy
from tricc_oo.visitors.calls import function_call_key, function_call_name
from tricc_oo.models.project_config import TriccProjectConfig

HERE = os.path.dirname(__file__)
PROJECT = os.path.join(HERE, "data", "projects", "function_bodies")
ACTIVITY = os.path.join(PROJECT, "activities", "main.activity.yaml")
LIBRARY = os.path.join(PROJECT, "libraries", "ratio.cql")
XLSFORMS = ("XLSFormStrategy", "XLSFormCHTStrategy")


def load(tmp_path, function_bodies=False):
    """The function_bodies project, loaded as for an output with or without function bodies."""
    logging.disable(logging.WARNING)
    try:
        return load_input_project(
            [("YamlStrategy", [ACTIVITY], read_input_file_contents([ACTIVITY]))],
            str(tmp_path / "media"),
            TriccProjectConfig(),
            None,
            libraries=[(LIBRARY, open(LIBRARY, encoding="utf-8").read())],
            function_bodies=function_bodies,
        )
    finally:
        logging.disable(logging.NOTSET)


def nodes(project):
    return [n for page in project.pages.values() for n in page.nodes.values()]


def named(project, name):
    found = [n for n in nodes(project) if getattr(n, "name", None) == name]
    assert found, name
    return found[0]


def value(calc):
    return calc.expression_reference if calc.expression_reference is not None else calc.expression


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("built")
    logging.disable(logging.WARNING)
    try:
        for strategy in (*XLSFORMS, "DHIS2Strategy", "FHIRStrategy"):
            assert run_project_build(PROJECT, str(out / strategy), cli_output_strategy=strategy) == 0
    finally:
        logging.disable(logging.NOTSET)
    return out


def survey(out, strategy):
    (path,) = glob.glob(str(out / strategy / "**" / "fnbodies.xlsx"), recursive=True)
    return path, pd.read_excel(path, sheet_name="survey", dtype=str).fillna("")


# ---------------------------------------------------------------- the feature routes the build


def test_only_fhir_outputs_declare_function_bodies():
    for name in ("FHIRStrategy", "OpenSRPStrategy"):
        assert declares_feature(get_output_strategy(name), Feature.FUNCTION_BODIES), name
    for name in ("XLSFormStrategy", "XLSFormCDSSStrategy", "XLSFormCHTStrategy", "XLSFormCHTHFStrategy",
                 "DHIS2Strategy", "OpenMRSStrategy", "HTMLStrategy"):
        cls = get_output_strategy(name)
        assert not declares_feature(cls, Feature.FUNCTION_BODIES), name
        assert "function_calls" not in vars(cls), f"{name}: the function_calls flag is gone"


# ---------------------------------------------------------------- the call is always kept


def test_with_function_bodies_the_call_stays_in_the_expression(tmp_path):
    project = load(tmp_path, function_bodies=True)
    call = value(named(project, "c_same_1"))
    assert isinstance(call, TriccOperation) and call.operator == TriccOperator.FUNCTION_CALL
    assert function_call_name(call) == "Ratio"
    assert not [n for n in nodes(project) if (getattr(n, "name", "") or "").startswith("fn_")]


def test_without_function_bodies_the_call_is_a_hidden_calculate(tmp_path):
    project = load(tmp_path)
    fn = value(named(project, "c_same_1"))
    assert isinstance(fn, TriccNodeCalculate) and fn.name == "fn_ratio_1"
    # the wrapper is kept in the hidden calculate, so the output can still name the function
    assert fn.expression.operator == TriccOperator.FUNCTION_CALL
    assert function_call_name(fn.expression) == "Ratio"
    assert fn.datatype == "number"  # typed as the function's result, not as a boolean


def test_the_same_call_shares_one_calculate_another_has_its_own(tmp_path):
    project = load(tmp_path)
    first = value(named(project, "c_same_1"))
    assert first in value(named(project, "c_same_2")).get_references()
    other = value(named(project, "c_other"))
    assert isinstance(other, TriccNodeCalculate) and other is not first
    assert sorted(n.name for n in nodes(project) if (getattr(n, "name", "") or "").startswith("fn_")) == [
        "fn_ratio_1", "fn_ratio_2", "fn_ratio_3",
    ]


def test_the_call_key_compares_name_and_arguments():
    def call(name, *args):
        return TriccOperation(TriccOperator.FUNCTION_CALL, [TriccStatic(""), TriccStatic(name), *args])

    a, b = TriccReference("a"), TriccReference("b")
    node = TriccNodeCalculate(id="n1", name="x")
    assert function_call_key(call("Ratio", a, b)) == function_call_key(call("ratio", TriccReference("a"), b))
    assert function_call_key(call("Ratio", a, b)) != function_call_key(call("Ratio", b, a))
    assert function_call_key(call("Ratio", a, b)) != function_call_key(call("Other", a, b))
    assert function_call_key(call("F", TriccStatic(1))) != function_call_key(call("F", TriccStatic("1")))
    assert function_call_key(call("F", node)) == function_call_key(call("F", node))
    assert function_call_key(call("F", node)) != function_call_key(call("F", TriccNodeCalculate(id="n2", name="x")))


# ---------------------------------------------------------------- outputs without function bodies


@pytest.mark.parametrize("strategy", XLSFORMS)
def test_xlsform_writes_one_calculate_per_distinct_call(built, strategy):
    _, rows = survey(built, strategy)
    calc = dict(zip(rows["name"], rows["calculation"]))
    assert calc["fn_ratio_1"] == "coalesce(${weight},'') div coalesce(${height},'')"
    assert calc["c_same_1"] == "${fn_ratio_1}"
    assert calc["c_same_2"] == "number(${fn_ratio_1} + 1)"
    assert calc["fn_ratio_2"] == "coalesce(${height},'') div coalesce(${weight},'')"
    assert calc["c_other"] == "${fn_ratio_2}"
    assert sorted(n for n in rows["name"] if n.startswith("fn_")) == ["fn_ratio_1", "fn_ratio_2", "fn_ratio_3"]
    names = list(rows["name"])
    assert names.index("fn_ratio_1") < names.index("c_same_1")  # before the calculate reading it


@pytest.mark.parametrize("strategy", XLSFORMS)
def test_a_call_in_a_branch_is_computed_after_its_inputs(built, strategy):
    _, rows = survey(built, strategy)
    calc = dict(zip(rows["name"], rows["calculation"]))
    assert calc["fn_ratio_3"] == "coalesce(${extra},'') div coalesce(${weight},'')"
    assert calc["c_branch"] == "${fn_ratio_3}"
    names = list(rows["name"])
    assert names.index("extra") < names.index("fn_ratio_3")


@pytest.mark.parametrize("strategy", XLSFORMS)
def test_the_xlsform_converts(built, strategy):
    from pyxform.xls2xform import convert

    path, _ = survey(built, strategy)
    convert(xlsform=path)


def test_dhis2_writes_one_variable_per_distinct_call(built):
    (path,) = glob.glob(str(built / "DHIS2Strategy" / "**" / "fnbodies_metadata.json"), recursive=True)
    with open(path, encoding="utf-8") as file:
        variables = {v["name"]: v for v in json.load(file)["programRuleVariables"]}
    assert sorted(n for n in variables if n.startswith("fn_")) == ["fn_ratio_1", "fn_ratio_2", "fn_ratio_3"]
    assert variables["fn_ratio_1"]["calculatedValueScript"] == "#{weight} / #{height}"
    assert variables["c_same_1"]["calculatedValueScript"] == "#{fn_ratio_1}"
    assert variables["c_same_2"]["calculatedValueScript"] == "#{fn_ratio_1} + 1"


def test_fhir_is_unchanged(built):
    (path,) = glob.glob(str(built / "FHIRStrategy" / "**" / "questionnaire" / "*.json"), recursive=True)
    text = open(path, encoding="utf-8").read()
    assert "fn_ratio" not in text  # no hidden calculate: FHIRPath writes the body, CQL a Helper function
    assert text.count("linkId='weight').answer.where($this.exists()).value).toDecimal() / ") == 2


# ---------------------------------------------------------------- a body the output cannot write


@pytest.mark.parametrize("strategy", ["DHIS2Strategy", "OpenMRSStrategy", "HTMLStrategy"])
def test_a_body_the_output_cannot_write_names_the_function(tmp_path, strategy):
    project = load(tmp_path)
    cls = get_output_strategy(strategy)
    if getattr(cls, "__abstractmethods__", None):  # HTMLStrategy has no validate()
        cls = type(strategy, (cls,), {m: lambda self, *a, **k: None for m in cls.__abstractmethods__})
    writer = cls(project, str(tmp_path / "out"))
    skip = {TriccOperator.FUNCTION_CALL, TriccOperator.DMN_CALL}
    unwritable = next(o for o in TriccOperator if o not in skip and writer.operator_method(o) is None)
    body = TriccOperation(unwritable, [TriccStatic(1)])
    call = TriccOperation(TriccOperator.FUNCTION_CALL, [body, TriccStatic("Ratio"), TriccStatic(1)])
    with pytest.raises(FunctionError) as exc:
        writer.get_tricc_operation_expression(call)
    assert exc.value.code == "E_FUNCTION_NOT_EXPORTABLE"
    assert "'Ratio'" in exc.value.message and strategy in exc.value.message
