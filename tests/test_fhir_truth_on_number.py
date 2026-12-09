"""A number used as a boolean: a warning at import, and the exports read it as XLSForm does.

``is true`` / ``is false`` on an integer item read as XLSForm reads them (>= 1, = 0), and
``W_BOOLEAN_TEST_ON_NUMBER`` names it so the author makes it a boolean (the same for a diagnosis
condition computing 1 / 0).

fix/20261209-fhir-is-true-on-number.md: Global ALMANACH's "No skin problem" is
``if not("CHE.B14S1.DE02" is true) then 1 else 0`` and the skin questions are shown when it
``is false``. FHIRPath wrote ``.where($this = false)``: an integer never equals false, so the rash
question and the list of skin problems never showed on the app (CHT writes ``= 0``).
"""

from __future__ import annotations

import glob
import json
import logging
import os

import pytest

from tricc_oo.runner import run_project_build

PROJECT = os.path.join(os.path.dirname(__file__), "data", "projects", "truth_on_number")


WARNINGS = []


class _Collect(logging.Handler):
    def emit(self, record):
        if "W_BOOLEAN_TEST_ON_NUMBER" in record.getMessage():
            WARNINGS.append(record.getMessage())


@pytest.fixture(scope="module")
def items(tmp_path_factory):
    out = tmp_path_factory.mktemp("truth_on_number")
    handler = _Collect(level=logging.WARNING)
    logger = logging.getLogger("default")
    logger.addHandler(handler)
    try:
        assert run_project_build(PROJECT, str(out), cli_output_strategy="FHIRStrategy") == 0
    finally:
        logger.removeHandler(handler)
    found = {}

    def walk(nodes):
        for item in nodes:
            found[item["linkId"]] = item
            walk(item.get("item", []))

    for path in glob.glob(str(out / "**" / "Questionnaire*.json"), recursive=True):
        with open(path, encoding="utf-8") as f:
            walk(json.load(f).get("item", []))
    return found


def _enable_when(item):
    return next(e["valueExpression"]["expression"] for e in item["extension"] if "enableWhenExpression" in e["url"])


def test_the_calculate_is_an_integer(items):
    assert items["no_skin_problem"]["type"] == "integer"


def test_is_false_on_a_number_is_zero(items):
    expression = _enable_when(items["rash"])
    assert ".where($this = 0).exists()" in expression, expression
    assert "$this = false" not in expression


def test_is_true_on_a_number_is_one_or_more(items):
    expression = _enable_when(items["skin_ok"])
    assert ".where($this >= 1).exists()" in expression, expression


def test_a_number_used_as_a_boolean_is_a_warning(items):
    found = sorted(set(WARNINGS))
    assert any("'isfalse' tests 'no_skin_problem'" in w and "make it a boolean" in w for w in found), found
    assert any("'istrue' tests 'no_skin_problem'" in w for w in found), found
    assert any("'skin_diag'" in w and "computes a number" in w for w in found), found
