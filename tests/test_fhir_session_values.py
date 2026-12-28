"""FHIR: values passed between the forms of a visit are read from the visit's responses.

feature/20261209-fhir-session-values.md: a later form reads a value of an earlier one from the
visit's saved QuestionnaireResponses (``%session`` launch context), so a calculate only read by a
later form is not recorded as an Observation. An End is a hidden item of its activity and hides
the rest of the intervention as in XLSForm.

feature/20261210-fhir-session-cql-and-intervention-skip.md: an End holds the order of the process
it sends to; CQL reads a value of an earlier form from the visit's responses (Helper
``SessionAnswer``), and the Intervention PlanDefinition does not propose a form an End skips
(``MaxEnd()``).
"""

from __future__ import annotations

import glob
import json
import logging
import os
import re
import shutil
import subprocess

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


@pytest.mark.parametrize("link_id, item_type", [("infant", "boolean"), ("end_refer", "integer")])
def test_a_value_of_an_earlier_form_is_read_from_its_response(built, link_id, item_type):
    registration_id = _questionnaire(built, "registration")["id"]
    carry = _by_link_id(_questionnaire(built, "history-and-physical"))[f"enc_{link_id}"]
    assert carry["type"] == item_type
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
    # also read by a CQL define of a later form (a path calculate): CQL reads it from the visit's
    # responses too (SessionAnswer), so it is not recorded either
    assert "linkId = 'infant'" not in extract
    assert "linkId = 'age_months'" in extract
    assert "linkId = 'danger_sign'" in extract


@pytest.mark.parametrize(
    "process, link_id, order",
    [("registration", "end_refer", 10000), ("history-and-physical", "end_test", 700)],
)
def test_an_end_holds_the_order_of_its_target_process(built, process, link_id, order):
    # in its activity: absent (not reached) when the activity is not shown; when reached, the
    # order of the process it sends to (none: after the last process)
    end = _by_link_id(_questionnaire(built, process))[link_id]
    assert end["type"] == "integer"
    assert any(e["url"].endswith("questionnaire-hidden") for e in end["extension"])
    expression = _expression(end, "calculatedExpression")
    assert expression.startswith("iif(") and expression.endswith(f", {order})"), expression
    assert _expression(end, "enableWhenExpression") is None


def _gate(link_id, order, carried=True):
    item = f"%resource.item.where(linkId='{link_id}')" if carried else f"linkId='{link_id}')"
    return f"{item}.answer.where($this.exists()).value).toDecimal() > {order}.0).where($this = true).empty()"


def test_an_end_hides_the_rest_of_the_intervention(built):
    history = _by_link_id(_questionnaire(built, "history-and-physical"))
    testing = _by_link_id(_questionnaire(built, "diagnostic-testing"))
    # the End without process (registration) hides every later form: its value is above them
    for item in (history["cough_days"], history["meals"]):
        assert _gate("enc_end_refer", 400) in _expression(item, "enableWhenExpression")
    assert _gate("enc_end_refer", 700) in _expression(testing["rdt_done"], "enableWhenExpression")
    # the End to testing hides the activity after it in history, not its own one nor testing
    assert _gate("end_test", 400, carried=False) in _expression(history["meals"], "enableWhenExpression")
    assert "end_test" not in _expression(history["cough_days"], "enableWhenExpression")
    assert "end_test" not in _expression(testing["rdt_done"], "enableWhenExpression")


def _text(out, pattern):
    with open(_file(out, pattern), encoding="utf-8") as f:
        return f.read()


def test_cql_reads_a_value_of_an_earlier_form_from_the_visit_responses(built):
    # Max() has no FHIRPath form: long_cough is computed in CQL, which reads cough_weeks (history)
    history_id = _questionnaire(built, "history-and-physical")["id"]
    helper = _text(built, "visit-Helper.cql")
    assert (
        f"((SessionAnswer('cough_weeks', {{ '{history_id}' }})) as FHIR.decimal).value" in helper
    ), helper
    assert "GetObservationValue('cough_weeks')" not in helper
    assert "Calc_long_cough: Helper.\"@cough_weeks\"" in _text(built, "visit-diagnostic-testing.cql")
    # so it is not recorded, but kept in its form (the response holds it)
    assert "linkId = 'cough_weeks'" not in _text(built, "*history-and-physical-extract.map")
    assert "cough_weeks" in _by_link_id(_questionnaire(built, "history-and-physical"))


def test_the_helper_reads_the_visit_responses(built):
    helper = _text(built, "visit-Helper.cql")
    # related-context retrieve on the visit Encounter, guarded: a null context throws
    assert "if encounterid is null then null" in helper
    assert "[VisitEncounter -> QuestionnaireResponse] R where R.status.value = 'completed'" in helper
    code = re.sub(r"//[^\n]*", "", helper)
    assert "[QuestionnaireResponse]" not in code  # finds nothing in Patient context on the app
    assert "Descendents" not in code
    assert "where I.linkId.value in { 'end_refer', 'end_test' }" in helper
    assert 'define function MaxEnd():\n  Max("SessionEndValues")' in helper


def test_the_plan_definition_does_not_propose_a_skipped_form(built):
    with open(_file(built, "PlanDefinition-*.json"), encoding="utf-8") as f:
        pd = json.load(f)
    actions = {
        next(e["valueString"] for e in a["extension"] if e["url"].endswith("tricc-process")): a
        for a in pd["action"][0]["action"]
    }
    # registration: no End of an earlier form can skip it
    assert "condition" not in actions["registration"]
    helper = _text(built, "visit-Helper.cql")
    for process, order in (("history-and-physical", 400), ("diagnostic-testing", 700)):
        define = f"not-skipped-{process}"
        assert actions[process]["condition"] == [
            {"kind": "applicability", "expression": {"language": "text/cql-identifier", "expression": define}}
        ]
        assert f'define "{define}":\n  not SkippedProcess(\'{process}\')' in helper
        assert f"    when '{process}' then {order}" in helper
    skipped = "define function SkippedProcess(process String):\n  Coalesce(MaxEnd() > ProcessOrder(process), false)"
    assert skipped in helper
    # the conditions name defines of the primary library
    assert pd["library"][0].endswith("/Library/visit-Helper")
    assert "not-skipped-main" not in helper


_TRANSLATOR_CP = os.environ.get("TRICC_CQL_TRANSLATOR_CP")


@pytest.mark.skipif(
    not (_TRANSLATOR_CP and shutil.which("java")), reason="set TRICC_CQL_TRANSLATOR_CP to a cql-to-elm classpath"
)
def test_the_libraries_translate(built, tmp_path):
    # cql-to-elm (the app's translator) accepts the Helper with the session reads and MaxEnd()
    runner = os.path.join(os.path.dirname(__file__), "tools", "CqlCompile.java")
    sources = []
    for path in sorted(glob.glob(os.path.join(os.path.dirname(_file(built, "visit-Helper.cql")), "*.cql"))):
        # includes resolve as <name>-<version>.cql
        source = tmp_path / (os.path.basename(path)[: -len(".cql")] + "-1.0.0.cql")
        shutil.copy(path, source)
        sources.append(str(source))
    result = subprocess.run(
        ["java", "-cp", _TRANSLATOR_CP, runner, str(tmp_path), *sources], capture_output=True, text=True, timeout=600
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_a_calculate_reading_only_earlier_forms_stays_cql(built):
    # its FHIRPath would read the carried items; it was a bare `.answer` for DiagnosisList in
    # Global ALMANACH's Treatment, which android-fhir cannot convert
    item = _by_link_id(_questionnaire(built, "history-and-physical"))["infant_again"]
    assert _expression(item, "calculatedExpression") is None
    assert _expression(item, "initialExpression") == "Calc_infant_again"


def test_an_inherited_value_of_an_earlier_form_is_read_from_its_carry_items():
    # every version of the concept in an earlier form: the writer refused it, the whole
    # relevance was dropped and the item always shown (98 Global ALMANACH Treatment items)
    from types import SimpleNamespace

    from tricc_oo.strategies.output.fhir_form import FHIRStrategy

    strategy = FHIRStrategy.__new__(FHIRStrategy)
    carried = [{"linkId": "enc_x_Vv_1"}, {"linkId": "enc_x_Vv_2"}]
    strategy.questionnaires = {"dispense-medications": {"item": carried}}
    strategy._current_segment = "dispense-medications"
    strategy._current_node_link_id = "advice"
    v1 = SimpleNamespace(name="x_Vv_1", path_len=1, version=1)
    v2 = SimpleNamespace(name="x_Vv_2", path_len=2, version=2)
    strategy._inherited_operand_link_id = lambda ref: ref.name
    strategy._answer_value_suffix = lambda ref: ".value"
    strategy._choice_answer_collection = lambda expr: expr
    expression = strategy.tricc_operation_fhirpath_get_inherited_value(
        ["%resource.item.where(linkId='enc_x_Vv_1').answer", "%resource.item.where(linkId='enc_x_Vv_2').answer"],
        [v1, v2],
    )
    assert expression == (
        "(%resource.item.where(linkId='enc_x_Vv_2').answer | %resource.item.where(linkId='enc_x_Vv_1').answer)"
        ".where($this.exists()).first().value"
    )
