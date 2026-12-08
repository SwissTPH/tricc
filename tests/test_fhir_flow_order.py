"""FHIR keeps the flow order: a called activity before the next segment, processes in care order.

fix/20261208-fhir-flow-order.md: the walk stashes an activity called through a goto and goes on
with the next segment of the process; the items nested by walk order (a stack), so the next
segment came first, and the Questionnaires came in the order the walk reached them (Global
ALMANACH's child started with Record And Report, its registration with the danger signs).
"""

from __future__ import annotations

import glob
import json
import logging
import os

from tricc_oo.runner import run_project_build

FLOW_ORDER = os.path.join(os.path.dirname(__file__), "data", "projects", "flow_order")


def _build(tmp_path):
    logging.disable(logging.WARNING)
    try:
        assert run_project_build(FLOW_ORDER, str(tmp_path), cli_output_strategy="OpenSRPStrategy") == 0
    finally:
        logging.disable(logging.NOTSET)
    return tmp_path


def _questions(items, out):
    for item in items:
        if item.get("type") not in ("group", "display") and "hidden" not in json.dumps(item.get("extension", [])):
            out.append(item["linkId"])
        _questions(item.get("item", []), out)
    return out


def _questionnaire(out, process):
    (path,) = glob.glob(str(out / "**" / f"Questionnaire-questionnaire-{process}.json"), recursive=True)
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def test_a_called_activity_comes_before_the_next_segment(tmp_path):
    out = _build(tmp_path)
    assert _questions(_questionnaire(out, "registration")["item"], []) == ["age_years", "first_name", "convulsions"]


def test_the_plan_definition_runs_the_processes_in_care_order(tmp_path):
    out = _build(tmp_path)
    (path,) = glob.glob(str(out / "**" / "PlanDefinition-*-intervention-PD.json"), recursive=True)
    with open(path, encoding="utf-8") as f:
        actions = json.load(f)["action"][0]["action"]
    processes = [
        next(e["valueString"] for e in a.get("extension", []) if e["url"].endswith("tricc-process"))
        for a in actions
        if any(e["url"].endswith("tricc-process") for e in a.get("extension", []))
    ]
    assert processes == ["registration", "history-and-physical"]
