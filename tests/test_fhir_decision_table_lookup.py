"""FHIR: a large decision table is read from a Parameters contained in the Questionnaire.

fix/20261209-fhir-decision-table-contained-lookup.md: written inline, a zscore on a WHO growth
chart is one ``iif`` per row and per l / m / s lookup (2 MB for Global ALMANACH's
weight-for-length). The openSRP SDK scans and evaluates every calculatedExpression before it
shows the form, so History and Physical stayed blank. The table is now contained once
(``Parameters`` ``dmn-<table>``, the rows of the ODK instance) and read with one predicate.
Evaluated with HAPI's FHIRPath engine, the lookup gives the inline expansion's values.
"""

from __future__ import annotations

import glob
import json
import logging
import os

import pytest

from tricc_oo.data.anthro import get_choice_rows
from tricc_oo.runner import run_project_build
from tricc_oo.serializers.dmn_instance import instance_items

PROJECT = os.path.join(os.path.dirname(__file__), "data", "projects", "zscore_lookup")


@pytest.fixture(scope="module")
def questionnaire(tmp_path_factory):
    out = tmp_path_factory.mktemp("zscore_lookup")
    logging.disable(logging.WARNING)
    try:
        assert run_project_build(PROJECT, str(out), cli_output_strategy="FHIRStrategy") == 0
    finally:
        logging.disable(logging.NOTSET)
    for path in glob.glob(str(out / "**" / "Questionnaire*.json"), recursive=True):
        with open(path, encoding="utf-8") as f:
            questionnaire = json.load(f)
        if _item(questionnaire.get("item", []), "wfh_z"):
            return questionnaire
    raise AssertionError("no Questionnaire holds wfh_z")


def _item(items, link_id):
    for item in items:
        if item["linkId"] == link_id:
            return item
        found = _item(item.get("item", []), link_id)
        if found:
            return found
    return None


def _calculated(questionnaire, link_id):
    item = _item(questionnaire["item"], link_id)
    return next(e["valueExpression"]["expression"] for e in item["extension"] if "calculatedExpression" in e["url"])


def test_zscore_reads_the_contained_table(questionnaire):
    expression = _calculated(questionnaire, "wfh_z")
    assert expression.count("iif(") == 1  # the empty guard of power(), no iif per row
    assert len(expression) < 10_000  # 1.9 MB inline
    # l and m read twice more by the guard of power(): 6 lookups, each one predicate
    assert expression.count("%questionnaire.contained.where(id='dmn-wfh').parameter.where(") == 6
    for output in ("o0", "o1", "o2"):
        assert f".first().part.where(name='{output}').value" in expression


def test_the_table_is_contained_once(questionnaire):
    (table,) = [c for c in questionnaire.get("contained", []) if c["id"] == "dmn-wfh"]
    assert table["resourceType"] == "Parameters"
    from tricc_oo.data.anthro import builtin_decision_table

    assert len(table["parameter"]) == len(instance_items(builtin_decision_table("wfh")))


def test_a_row_holds_the_who_values(questionnaire):
    table = next(c for c in questionnaire["contained"] if c["id"] == "dmn-wfh")
    who = next(r for r in get_choice_rows("wfh") if r["sex"] == "female" and r["y_min"] <= 87.3 < r["y_max"])

    def parts(row):
        return {p["name"]: next(v for k, v in p.items() if k.startswith("value")) for p in row["part"]}

    rows = [parts(r) for r in table["parameter"]]
    row = next(r for r in rows if r["i0_eq"] == "female" and r["i1_lo"] <= 87.3 < r["i1_hi"])
    assert (row["i1_lo_k"], row["i1_hi_k"]) == ("i", "x")
    assert (row["o0"], row["o1"], row["o2"]) == pytest.approx((who["l"], who["m"], who["s"]))


def test_power_is_empty_when_an_operand_is(questionnaire):
    """HAPI's power() throws on an empty operand: the zscore of a form opened before the weight and
    height are entered crashed the app. Empty in, empty out."""
    expression = _calculated(questionnaire, "wfh_z")
    assert ".empty(), {}, (" in expression and ").power(" in expression
