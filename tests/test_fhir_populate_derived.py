"""FHIR: a calculate computed only from populated data is recomputed, not recorded.

fix/20261209-fhir-populate-derived-not-recorded.md: the patient's age (``AgeInMonths()``) and the
calculates built only on it (``yi``) are generated, not collected. They are not extracted as
Observations, and a later form computes them again from the same data. A calculate that also
reads an answer (``low_weight`` reads ``weight``) is read from the visit's response to its form
(feature/20261209-fhir-session-values.md), not recorded either.
"""

from __future__ import annotations

import glob
import json
import logging
import os

import pytest

from tricc_oo.runner import run_project_build

PROJECT = os.path.join(os.path.dirname(__file__), "data", "projects", "populate_derived")


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("populate_derived")
    logging.disable(logging.WARNING)
    try:
        assert run_project_build(PROJECT, str(out), cli_output_strategy="OpenSRPStrategy") == 0
    finally:
        logging.disable(logging.NOTSET)
    return out


def _file(out, pattern):
    (path,) = glob.glob(str(out / "**" / pattern), recursive=True)
    return path


def _text(out, pattern):
    with open(_file(out, pattern), encoding="utf-8") as f:
        return f.read()


def _items(items):
    for item in items:
        yield item
        yield from _items(item.get("item", []))


def _initial_define(item):
    for e in item.get("extension", []):
        if e["url"].endswith("initialExpression"):
            return e["valueExpression"]["expression"]
    return None


def test_generated_values_are_not_recorded(built):
    fml = _text(built, "StructureMap-*-registration-extract.map")
    assert "'age_in_months'" not in fml
    assert "linkId = 'yi'" not in fml
    # read by the next form from the visit's responses (%session): not recorded
    assert "low_weight" not in fml
    # the answer itself is recorded
    assert "linkId = 'weight'" in fml


def test_next_form_computes_them_again(built):
    with open(_file(built, "Questionnaire-questionnaire-history-and-physical.json"), encoding="utf-8") as f:
        items = {i["linkId"]: i for i in _items(json.load(f)["item"])}
    cql = _text(built, "*-history-and-physical.cql")
    defines = {line.split(":", 1)[0][len("define "):]: line for line in cql.splitlines() if line.startswith("define ")}

    for carried in ("enc_yi", "enc_age_in_months"):
        assert carried in items, sorted(items)
        define = defines[_initial_define(items[carried])]
        assert "AgeInMonths" in define, define
        assert "GetObservationValue" not in define and "@" not in define, define
    # read from the visit's response to the registration form
    low = _initial_define(items["enc_low_weight"])
    assert low.startswith("%session.entry.resource.where(") and "linkId = 'low_weight'" in low, low
