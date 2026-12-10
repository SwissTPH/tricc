"""DiagnosisList: the labels of the diagnoses that hold, in FHIRPath and CQL.

fix/20261210-fhir-diagnosis-list.md: FHIRPath had no DiagnosisList writer and fell back to the
CQL one, which returned its first operand: a bare `.answer` that crashed Global ALMANACH's
Treatment form (android-fhir cannot convert an answer). FHIRPath now reads the labels from a
Parameters contained in the Questionnaire; CQL combines them. An operator without a FHIRPath
writer is no longer written with the CQL one.
"""

from __future__ import annotations

import glob
import json
import os

import pytest

from tricc_oo.models.base import TriccOperation, TriccOperator
from tricc_oo.runner import run_project_build
from tricc_oo.strategies.output.fhir_form import FHIRStrategy

PROJECT = os.path.join(os.path.dirname(__file__), "data", "projects", "diagnosis_list")


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("diagnosis_list")
    assert run_project_build(PROJECT, str(out), cli_output_strategy="OpenSRPStrategy") == 0
    return out


def _questionnaire(out, process):
    (path,) = glob.glob(str(out / "**" / f"Questionnaire-questionnaire-{process}.json"), recursive=True)
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _items(items):
    for item in items:
        yield item
        yield from _items(item.get("item", []))


def _expression(item, kind):
    for e in item.get("extension", []):
        if e["url"].endswith(kind):
            return e["valueExpression"]["expression"]
    return None


def test_fhirpath_reads_the_labels_from_a_contained_table(built):
    q = _questionnaire(built, "history-and-physical")
    (table,) = [c for c in q["contained"] if c["id"] == "diagnosis-labels"]
    assert table["parameter"] == [
        {"name": "pneumonia", "part": [{"name": "display", "valueString": "Pneumonia"}]},
        {"name": "malaria", "part": [{"name": "display", "valueString": "Malaria"}]},
    ]
    item = {i["linkId"]: i for i in _items(q["item"])}["dx_text"]
    expression = _expression(item, "calculatedExpression")
    assert expression.startswith("%questionnaire.contained.where(id='diagnosis-labels').parameter.where(name in (")
    assert "'pneumonia', {})" in expression and "'malaria', {})" in expression
    assert expression.endswith(".part.where(name='display').value.join(', ')")


def test_cql_combines_the_labels(built):
    (path,) = glob.glob(str(built / "**" / "*-dispense-medications.cql"), recursive=True)
    with open(path, encoding="utf-8") as f:
        cql = f.read()
    assert "Calc_treat_text: Combine(List<String>{ if " in cql
    assert "then 'Pneumonia' else null" in cql and "then 'Malaria' else null }, ', ')" in cql


def test_no_calculated_expression_is_a_bare_answer(built):
    for process in ("history-and-physical", "dispense-medications"):
        for item in _items(_questionnaire(built, process)["item"]):
            calculated = _expression(item, "calculatedExpression")
            assert calculated is None or not calculated.rstrip(")").endswith(".answer"), (item["linkId"], calculated)


def test_an_operator_without_fhirpath_writer_is_not_written_with_the_cql_one():
    strategy = FHIRStrategy.__new__(FHIRStrategy)
    with pytest.raises(NotImplementedError):
        strategy.get_tricc_operation_expression_fhirpath(TriccOperation(TriccOperator.NATIVE, ["Foo()"]))
