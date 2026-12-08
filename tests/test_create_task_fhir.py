"""Create task node: a FHIR Task for the target intervention's PlanDefinition.

feature/20261208-create-task-fhir.md: the node is the hidden calculate ``task.<target>`` (its
condition, on the path to the node), recorded as an Observation; the source PlanDefinition gets an
action reading it, whose ActivityDefinition (``kind: Task``) names the target's PlanDefinition and
opens its first Questionnaire, due after the node's delay.
"""

from __future__ import annotations

import glob
import json
import logging
import os
import shutil

import pytest

from tricc_oo.converters.duration import parse_duration
from tricc_oo.runner import run_project_build

CREATE_TASK = os.path.join(os.path.dirname(__file__), "data", "projects", "create_task")


def _build(source, out, quiet=True):
    if quiet:
        logging.disable(logging.WARNING)
    try:
        return run_project_build(str(source), str(out), cli_output_strategy="OpenSRPStrategy")
    finally:
        logging.disable(logging.NOTSET)


def _json(out, pattern):
    (path,) = glob.glob(str(out / "**" / pattern), recursive=True)
    with open(path, encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("create_task")
    assert _build(CREATE_TASK, out) == 0
    return out


def _task_action(out):
    pd = _json(out / "OpenSRPStrategy" / "visit", "PlanDefinition-visit-intervention-PD.json")
    (action,) = [a for a in pd["action"][0]["action"] if a["title"] == "Recheck"]
    return action


def test_the_source_plan_definition_raises_the_task(built):
    action = _task_action(built)
    assert action["condition"][0]["expression"] == {"language": "text/cql-identifier", "expression": "task.recheck"}
    assert action["relatedAction"][0]["relationship"] == "after-end"
    assert action["relatedAction"][0]["offsetDuration"]["value"] == 2  # delay P2D
    assert action["timingTiming"]["repeat"]["boundsDuration"]["value"] == 4  # + window after 2 d
    assert action["extension"][0]["valueDuration"]["value"] == 1  # window before 1 d


def test_the_task_names_the_target_plan_definition(built):
    target_pd = _json(built / "OpenSRPStrategy" / "recheck", "PlanDefinition-recheck-intervention-PD.json")
    target_q = _json(built / "OpenSRPStrategy" / "recheck", "Questionnaire-questionnaire-registration.json")
    ad = _json(built / "OpenSRPStrategy" / "visit", "ActivityDefinition-*.json")
    assert _task_action(built)["definitionCanonical"] == ad["url"]
    assert ad["kind"] == "Task"
    values = {v["path"]: v["expression"]["expression"] for v in ad["dynamicValue"]}
    assert values["instantiatesCanonical"] == f"'{target_pd['url']}'"
    assert values["focus"] == f"'{target_q['url']}'"


def test_the_trigger_is_a_recorded_hidden_calculate(built):
    q = _json(built / "OpenSRPStrategy" / "visit", "Questionnaire-questionnaire-registration.json")
    (item,) = [i for s in q["item"] for i in s.get("item", []) if i["linkId"] == "task_recheck"]
    urls = {e["url"].rsplit("/", 1)[-1]: e for e in item["extension"]}
    assert "questionnaire-hidden" in urls
    assert "> 38" in urls["sdc-questionnaire-calculatedExpression"]["valueExpression"]["expression"]
    (extract,) = glob.glob(str(built / "OpenSRPStrategy" / "visit" / "**" / "*registration-extract.map"), recursive=True)
    assert "'task.recheck'" in open(extract, encoding="utf-8").read()
    (helper,) = glob.glob(str(built / "OpenSRPStrategy" / "visit" / "**" / "visit-Helper.cql"), recursive=True)
    assert 'define "task.recheck":\n  ValueAsBoolean(GetHistoryObservationValueSince(\'task.recheck\'' in (
        open(helper, encoding="utf-8").read()
    )


def test_the_follow_up_resources_are_written_in_the_package(built):
    package = built / "OpenSRPStrategy" / "visit" / "visit"
    assert glob.glob(str(package / "activity-definition" / "*.json"))
    composition = json.load(open(package / "Composition.json", encoding="utf-8"))
    assert any(s["title"] == "ActivityDefinitions" for s in composition["section"])
    assert not glob.glob(str(built / "OpenSRPStrategy" / "visit" / "plan-definition"))


def test_a_task_start_no_node_targets_is_reported(tmp_path, caplog):
    root = tmp_path / "project"
    shutil.copytree(CREATE_TASK, root)
    visit = root / "activities" / "visit.activity.yaml"
    visit.write_text(visit.read_text(encoding="utf-8").replace("intervention: recheck", "intervention: visit"))
    with caplog.at_level(logging.WARNING, logger="default"):
        assert _build(root, tmp_path / "out", quiet=False) == 0
    assert any("W_TASK_START_UNUSED" in r.getMessage() and "recheck" in r.getMessage() for r in caplog.records)


def test_an_unknown_target_stops_the_build(tmp_path):
    root = tmp_path / "project"
    shutil.copytree(CREATE_TASK, root)
    visit = root / "activities" / "visit.activity.yaml"
    visit.write_text(visit.read_text(encoding="utf-8").replace("intervention: recheck", "intervention: nowhere"))
    assert _build(root, tmp_path / "out") == 1


@pytest.mark.parametrize(
    "relevance, raised",
    [("'child' = 'yi'", False), ("'yi' = 'yi'", True), ('"temperature" > 39', True)],
)
def test_the_node_relevance_gates_the_task(tmp_path, relevance, raised):
    # a block call's parameter picks the task (Global's Order test): known when read
    root = tmp_path / "project"
    shutil.copytree(CREATE_TASK, root)
    visit = root / "activities" / "visit.activity.yaml"
    visit.write_text(
        visit.read_text(encoding="utf-8").replace("delay: P2D}", f"delay: P2D, relevance: {json.dumps(relevance)}}}")
    )
    assert _build(root, tmp_path / "out") == 0
    pd = _json(tmp_path / "out" / "OpenSRPStrategy" / "visit", "PlanDefinition-visit-intervention-PD.json")
    titles = [a["title"] for a in pd["action"][0]["action"]]
    assert ("Recheck" in titles) is raised


def test_an_invalid_relevance_stops_the_build(tmp_path):
    root = tmp_path / "project"
    shutil.copytree(CREATE_TASK, root)
    visit = root / "activities" / "visit.activity.yaml"
    visit.write_text(
        visit.read_text(encoding="utf-8").replace("delay: P2D}", "delay: P2D, relevance: \"''a'' = 'b'\"}")
    )
    with pytest.raises(ValueError, match="E_CREATE_TASK_RELEVANCE"):
        _build(root, tmp_path / "out")


@pytest.mark.parametrize("text, seconds", [("P0D", 0), ("P2D", 172800), ("PT6H", 21600), ("P1W", 604800), ("3 d", 259200)])
def test_iso_and_ucum_delays(text, seconds):
    assert parse_duration(text, "delay") == seconds


def test_the_task_condition_resolves_in_the_primary_library(built):
    """fix/20261208-pd-condition-identifier.md: the identifier names a define of PD.library[0]."""
    pd = _json(built / "OpenSRPStrategy" / "visit", "PlanDefinition-visit-intervention-PD.json")
    helper = _json(built / "OpenSRPStrategy" / "visit", "Library-*Helper.json")
    assert pd["library"][0] == helper["url"]


def test_a_task_started_intervention_is_not_offered_by_start_care(built):
    pd = _json(built / "OpenSRPStrategy" / "recheck", "PlanDefinition-recheck-intervention-PD.json")
    assert "trigger" not in pd["action"][0]
    visit = _json(built / "OpenSRPStrategy" / "visit", "PlanDefinition-visit-intervention-PD.json")
    assert [t["name"] for t in visit["action"][0]["trigger"]] == ["available-care"]


def test_the_task_activity_definition_is_tagged_for_sync(built):
    ad = _json(built / "OpenSRPStrategy" / "visit", "ActivityDefinition-*.json")
    assert any(t["system"] == "https://smartregister.org/app-id" for t in ad["meta"]["tag"])
