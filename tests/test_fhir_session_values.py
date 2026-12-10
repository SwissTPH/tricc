"""FHIR: values passed between the forms of a visit are read from the visit's responses.

feature/20261209-fhir-session-values.md: a later form reads a value of an earlier one from the
visit's saved QuestionnaireResponses (``%session`` launch context), so a calculate only read by a
later form is not recorded as an Observation. An End is a hidden boolean item of its activity and
hides the rest of the intervention as in XLSForm.
"""

from __future__ import annotations

import glob
import json
import logging
import os

import pytest

from tricc_oo.runner import run_project_build

PROJECT = os.path.join(os.path.dirname(__file__), "data", "projects", "session_values")
SESSION = "http://hl7.org/fhir/uv/sdc/StructureDefinition/sdc-questionnaire-launchContext"


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("session_values")
    logging.disable(logging.WARNING)
    try:
        assert run_project_build(PROJECT, str(out), cli_output_strategy="OpenSRPStrategy") == 0
    finally:
        logging.disable(logging.NOTSET)
    return out


def _file(out, pattern):
    (path,) = glob.glob(str(out / "**" / pattern), recursive=True)
    return path


def _questionnaire(out, process):
    with open(_file(out, f"Questionnaire-questionnaire-{process}.json"), encoding="utf-8") as f:
        return json.load(f)


def _items(items):
    for item in items:
        yield item
        yield from _items(item.get("item", []))


def _by_link_id(q):
    return {i["linkId"]: i for i in _items(q["item"])}


def _expression(item, kind):
    for e in item.get("extension", []):
        if e["url"].endswith(kind):
            return e["valueExpression"]["expression"]
    return None


def _declares_session(q):
    for e in q.get("extension", []):
        if e["url"] == SESSION:
            parts = {x["url"]: x for x in e["extension"]}
            return parts["name"]["valueCoding"]["code"] == "session" and parts["type"]["valueCode"] == "Bundle"
    return False


def test_later_forms_declare_the_session(built):
    assert not _declares_session(_questionnaire(built, "registration"))
    assert _declares_session(_questionnaire(built, "history-and-physical"))
    assert _declares_session(_questionnaire(built, "diagnostic-testing"))


@pytest.mark.parametrize("link_id", ["infant", "end_refer"])
def test_a_value_of_an_earlier_form_is_read_from_its_response(built, link_id):
    registration_id = _questionnaire(built, "registration")["id"]
    carry = _by_link_id(_questionnaire(built, "history-and-physical"))[f"enc_{link_id}"]
    assert carry["type"] == "boolean"
    assert _expression(carry, "initialExpression") == (
        f"%session.entry.resource.where($this.questionnaire = 'Questionnaire/{registration_id}'"
        f" and $this.repeat(item).where(linkId = '{link_id}').answer.exists())"
        f".first().repeat(item).where(linkId = '{link_id}').answer.value"
    )
    for e in carry["extension"]:
        if e["url"].endswith("initialExpression"):
            assert e["valueExpression"]["language"] == "text/fhirpath"


def test_a_calculate_read_by_a_later_form_is_not_recorded(built):
    with open(_file(built, "*registration-extract.map"), encoding="utf-8") as f:
        extract = f.read()
    # read only through FHIRPath: not recorded
    assert "linkId = 'end_refer'" not in extract
    # also read by a CQL define of a later form (a path calculate): CQL cannot read the visit's
    # responses, so it stays recorded
    assert "linkId = 'infant'" in extract
    assert "linkId = 'age_months'" in extract
    assert "linkId = 'danger_sign'" in extract


@pytest.mark.parametrize("process, link_id", [("registration", "end_refer"), ("history-and-physical", "end_test")])
def test_an_end_is_a_hidden_boolean_of_its_activity(built, process, link_id):
    # in its activity: absent (not reached) when the activity is not shown
    end = _by_link_id(_questionnaire(built, process))[link_id]
    assert end["type"] == "boolean"
    assert any(e["url"].endswith("questionnaire-hidden") for e in end["extension"])
    assert _expression(end, "calculatedExpression")
    assert _expression(end, "enableWhenExpression") is None


def test_an_end_hides_the_rest_of_the_intervention(built):
    refer = "linkId='enc_end_refer').answer.where($this.exists()).value.where($this = true).empty()"
    jump = "linkId='end_test').answer.where($this.exists()).value.where($this = true).empty()"
    history = _by_link_id(_questionnaire(built, "history-and-physical"))
    testing = _by_link_id(_questionnaire(built, "diagnostic-testing"))
    # the End without process (registration) hides every later form
    for item in (history["cough_days"], history["meals"], testing["rdt_done"]):
        assert refer in _expression(item, "enableWhenExpression")
    # the End to testing hides the activity after it in history, not its own one nor testing
    assert jump in _expression(history["meals"], "enableWhenExpression")
    assert jump not in _expression(history["cough_days"], "enableWhenExpression")
    assert "end_test" not in _expression(testing["rdt_done"], "enableWhenExpression")



def test_a_calculate_reading_only_earlier_forms_stays_cql(built):
    # its FHIRPath would read the carried items; it was a bare `.answer` for DiagnosisList in
    # Global ALMANACH's Treatment, which android-fhir cannot convert
    item = _by_link_id(_questionnaire(built, "history-and-physical"))["infant_again"]
    assert _expression(item, "calculatedExpression") is None
    assert _expression(item, "initialExpression") == "Calc_infant_again"
