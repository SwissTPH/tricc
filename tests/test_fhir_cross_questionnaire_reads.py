"""FHIR: a value recorded in another process's Questionnaire is carried, not read on %resource.

fix/20261208-fhir-cross-questionnaire-reads.md: FHIRPath reaches only the form being filled, so
an expression naming an item of an earlier process was always empty on the device (Global
ALMANACH's History And Physical opened blank: its section gates read Registration items). The
value is read from the encounter by a hidden item of the form (CQL ``initialExpression``, as a
populate), and the expression reads that item.
"""

from __future__ import annotations

import glob
import json
import logging
import os
import re

import pytest

from tricc_oo.runner import run_project_build

CROSS_READS = os.path.join(os.path.dirname(__file__), "data", "projects", "cross_reads")


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("cross_reads")
    logging.disable(logging.WARNING)
    try:
        assert run_project_build(CROSS_READS, str(out), cli_output_strategy="OpenSRPStrategy") == 0
    finally:
        logging.disable(logging.NOTSET)
    return out


def _file(out, pattern):
    (path,) = glob.glob(str(out / "**" / pattern), recursive=True)
    return path


def _items(items):
    for item in items:
        yield item
        yield from _items(item.get("item", []))


def _history(out):
    with open(_file(out, "Questionnaire-questionnaire-history-and-physical.json"), encoding="utf-8") as f:
        return {i["linkId"]: i for i in _items(json.load(f)["item"])}


def _expression(item, kind):
    for e in item.get("extension", []):
        if e["url"].endswith(kind):
            return e["valueExpression"]["expression"]
    return None


def test_no_expression_names_an_item_of_another_form(built):
    items = _history(built)
    for item in items.values():
        for e in item.get("extension", []):
            value = e.get("valueExpression") or {}
            if value.get("language") == "text/fhirpath":
                assert set(re.findall(r"linkId='([^']+)'", value["expression"])) <= set(items), item["linkId"]


@pytest.mark.parametrize(
    "link_id, item_type, define",
    [
        ("sex", "choice", "ValueAsCoding(GetObservationValue('sex'))"),
        ("age_months", "integer", "ValueAsInteger(GetObservationValue('age_months'))"),
        ("infant", "boolean", "ValueAsBoolean(GetObservationValue('infant'))"),
    ],
)
def test_the_value_is_carried_from_the_encounter(built, link_id, item_type, define):
    carry = _history(built)[f"enc_{link_id}"]
    assert carry["type"] == item_type
    assert "answerOption" not in carry  # initial next to answerOption breaks the form
    assert any(e["url"].endswith("questionnaire-hidden") for e in carry["extension"])
    assert _expression(carry, "initialExpression") == f"Calc_enc_{link_id}"
    with open(_file(built, "visit-history-and-physical.cql"), encoding="utf-8") as f:
        assert f"define Calc_enc_{link_id}: Helper.\"@{link_id}\"" in f.read()
    with open(_file(built, "visit-Helper.cql"), encoding="utf-8") as f:
        assert f'define "@{link_id}":\n  {define}' in f.read()


def test_relevance_and_calculate_read_the_carried_item(built):
    items = _history(built)
    assert "%resource.item.where(linkId='enc_infant').answer" in _expression(items["feeds"], "enableWhenExpression")
    assert "linkId='enc_sex').answer.where($this.value.code = 'female')" in _expression(
        items["pregnancy_weeks"], "enableWhenExpression"
    )
    # a calculate reading this form and the earlier one stays live (FHIRPath)
    chronic = _expression(items["chronic_cough"], "calculatedExpression")
    assert "linkId='cough_days'" in chronic and "linkId='enc_age_months'" in chronic


def test_a_carried_calculate_is_recorded(built):
    # `infant` is a calculate, not persisted by its concept type: a later form reads it
    with open(_file(built, "*registration-extract.map"), encoding="utf-8") as f:
        extract = f.read()
    assert "where(linkId = 'infant')" in extract
    assert "'infant', 'Infant')" in extract
