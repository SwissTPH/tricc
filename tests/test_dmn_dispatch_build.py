"""Builds of a project whose interventions list their segments (feature/20261224-dmn-dispatch.md §2, §6).

``tests/data/projects/segments_dispatch``: ``child`` picks its registration by output (a dispatch on
``OutputStrategy()``) and its symptoms from patient data (a run-time dispatch: FHIR writes it, the XLSForm
outputs inline every target); ``infant`` lists plain segments.
"""

from __future__ import annotations

import glob
import json
import logging
import os
import re
import shutil

import pandas as pd
import pytest
import yaml

from tricc_oo.converters.cql_to_operation import transform_cql_to_operation
from tricc_oo.converters.segments.pages import RELEVANCE_KEY, decode_operation
from tricc_oo.models.base import TriccOperation, TriccOperator
from tricc_oo.runner import run_project_build

DATA = os.path.join(os.path.dirname(__file__), "data", "projects")
PROJECT = os.path.join(DATA, "segments_dispatch")
QUESTION_TYPES = ("text", "integer", "decimal", "select_one", "note")


def _canonical(expr):
    """``expr`` without parentheses, the operands of ``and`` / ``or`` in one order (the CQL parser orders
    them), so that two equivalent conditions compare equal."""
    if isinstance(expr, TriccOperation):
        if expr.operator == TriccOperator.PARENTHESIS:
            return _canonical(expr.reference[0])
        operands = [_canonical(r) for r in expr.reference]
        if expr.operator in (TriccOperator.AND, TriccOperator.OR):
            operands.sort(key=repr)
        return TriccOperation(expr.operator, operands)
    return expr


def cql(text):
    """A CQL condition as the operation a segment start's relevance holds (:func:`_canonical`)."""
    return _canonical(transform_cql_to_operation(text))


def relevance(node):
    """The relevance of a segment page's start node (an operation, written as data, not CQL text)."""
    data = node.get(RELEVANCE_KEY)
    return None if data is None else _canonical(decode_operation(data))


def build(project, out, strategy):
    logging.disable(logging.WARNING)
    try:
        return run_project_build(project, str(out), cli_output_strategy=strategy)
    finally:
        logging.disable(logging.NOTSET)


def survey(out, strategy, intervention):
    (form,) = glob.glob(os.path.join(str(out), strategy, intervention, "*.xlsx"))
    df = pd.read_excel(form, sheet_name="survey", dtype=str).fillna("")
    return df[df["type"].str.split().str[0].isin(QUESTION_TYPES)]


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("segments_dispatch")
    for strategy in ("XLSFormStrategy", "XLSFormCHTStrategy", "FHIRStrategy", "OpenSRPStrategy"):
        assert build(PROJECT, out, strategy) == 0, strategy
    return out


def test_registration_chosen_by_output(built):
    assert "contact_name" in set(survey(built, "XLSFormCHTStrategy", "child")["name"])
    assert "patient_identifier" not in set(survey(built, "XLSFormCHTStrategy", "child")["name"])
    assert "patient_identifier" in set(survey(built, "XLSFormStrategy", "child")["name"])
    for strategy in ("FHIRStrategy", "OpenSRPStrategy"):
        text = "".join(open(p).read() for p in glob.glob(os.path.join(str(built), strategy, "**", "*.json"),
                                                         recursive=True))
        assert "patient_identifier" in text and "contact_name" not in text, strategy


def test_segments_in_process_order_and_entry_order(built):
    names = list(survey(built, "XLSFormCHTStrategy", "child")["name"])
    assert names == ["contact_name", "danger_sign", "weight_kg", "cht_scale_note", "cough_days", "temperature"]
    assert list(survey(built, "XLSFormCHTStrategy", "infant")["name"]) == ["age_days", "weight_kg", "cht_scale_note"]


def test_computed_activity_list(built):
    # fever-check is reached from symptoms-child; unused is reached by nothing
    names = set(survey(built, "XLSFormStrategy", "child")["name"])
    assert "temperature" in names and "never_asked" not in names


def test_static_function_folded_per_output(built):
    xls = survey(built, "XLSFormStrategy", "child").set_index("name")
    cht = survey(built, "XLSFormCHTStrategy", "child").set_index("name")
    assert xls.loc["cht_scale_note", "relevance"] in ("0", "false()")
    assert cht.loc["cht_scale_note", "relevance"] in ("1", "true()", "")
    for df in (xls, cht):
        assert not df["relevance"].str.contains("Output").any()


def test_segment_pages_written_and_stable(built, tmp_path):
    first = os.path.join(str(built), ".tricc-segments", "XLSFormCHTStrategy", "child.segments.yaml")
    assert build(PROJECT, tmp_path, "XLSFormCHTStrategy") == 0
    again = os.path.join(str(tmp_path), ".tricc-segments", "XLSFormCHTStrategy", "child.segments.yaml")
    assert open(first).read() == open(again).read()
    pages = list(yaml.safe_load_all(open(first)))
    assert [p["id"] for p in pages] == [
        "child__300_registration", "child__301_registration", "child__400_history-and-physical",
        "child__401_history-and-physical",
    ]
    assert [p["nodes"][1]["link"] for p in pages] == [
        "registration", "danger-signs", "weight-measurement", "symptoms-child",
    ]


def test_on_off_dispatch_starts_the_segment_in_every_output(built):
    # C1: one target or nothing (when_danger: one conditional row, skip) is the segment's start condition,
    # whether the output has runtime_segment_dispatch or not
    for strategy in ("XLSFormStrategy", "XLSFormCHTStrategy", "FHIRStrategy", "OpenSRPStrategy"):
        pages = list(yaml.safe_load_all(open(os.path.join(str(built), ".tricc-segments", strategy,
                                                          "child.segments.yaml"))))
        assert relevance(pages[-1]["nodes"][0]) == cql('(("danger_sign") = true)'), strategy


def test_runtime_dispatch_in_fhir_is_started_by_its_row_condition(built):
    pages = list(yaml.safe_load_all(open(os.path.join(str(built), ".tricc-segments", "FHIRStrategy",
                                                      "child.segments.yaml"))))
    assert relevance(pages[-1]["nodes"][0]) == cql('(("danger_sign") = true)')
    (path,) = glob.glob(os.path.join(str(built), "FHIRStrategy", "child", "**",
                                     "Questionnaire-questionnaire-history-and-physical.json"), recursive=True)
    items = {item["linkId"]: item for item in json.load(open(path))["item"]}
    gate = json.dumps(items["symptoms_child"])
    assert "danger_sign" in gate and "calculatedExpression" in gate


def _segments_project(tmp_path, entries, extra_activities=()):
    project = tmp_path / "project"
    shutil.copytree(PROJECT, project)
    config = yaml.safe_load((project / "tricc.yaml").read_text())
    config["interventions"] = [{"id": "visit", "name": "visit", "title": "Visit", "segments": entries,
                                "activity": list(extra_activities)}]
    (project / "tricc.yaml").write_text(yaml.safe_dump(config, sort_keys=False))
    return project


def test_e_segment_mixed_stops_the_build(tmp_path):
    project = _segments_project(tmp_path, [{"activity": "weight-measurement"}],
                                ["activities/danger-signs.activity.yaml"])
    assert build(str(project), tmp_path / "out", "XLSFormStrategy") == 1


def test_dispatch_no_match_stops_the_build(tmp_path):
    project = _segments_project(tmp_path, [{"process": "registration", "dispatch": "registration_variant",
                                            "inputs": {"outputStrategy": "'none'"}}])
    (project / "tables" / "registration_variant.yaml").write_text(
        (project / "tables" / "registration_variant.yaml").read_text().replace('["-",               registration-fhir]',
                                                                               '["\'x\'", registration-fhir]'))
    assert build(str(project), tmp_path / "out", "XLSFormStrategy") == 1


def test_dispatch_node_in_a_page_is_not_supported(tmp_path):
    project = _segments_project(tmp_path, [{"activity": "weight-measurement"}],
                                ["activities/page-dispatch.activity.yaml"])
    (project / "activities" / "page-dispatch.activity.yaml").write_text(yaml.safe_dump({
        "id": "page-dispatch", "name": "page_dispatch", "title": "Page dispatch",
        "nodes": [{"id": "p_start", "type": "activity_start"},
                  {"id": "p_dispatch", "type": "dispatch", "table": "registration_variant"},
                  {"id": "p_end", "type": "activity_end"}],
        "edges": [{"source": "p_start", "target": "p_dispatch"}, {"source": "p_dispatch", "target": "p_end"}],
    }))
    from tricc_oo.strategies.input.yaml import _normalize_types

    with pytest.raises(ValueError, match="E_DISPATCH_NODE_UNSUPPORTED"):
        _normalize_types(yaml.safe_load((project / "activities" / "page-dispatch.activity.yaml").read_text()))
    with pytest.raises(ValueError, match="E_DISPATCH_NODE_UNSUPPORTED"):
        build(str(project), tmp_path / "out", "XLSFormStrategy")


def test_drawio_dispatch_shape_is_not_supported():
    from lxml import etree

    from tricc_oo.converters.drawio_params import reject_dispatch_shapes

    diagram = etree.fromstring(
        '<diagram id="p" name="Page"><mxGraphModel><root>'
        '<object id="d1" odk_type="goto" dispatch="registration_variant"/></root></mxGraphModel></diagram>'
    )
    with pytest.raises(ValueError, match="E_DISPATCH_NODE_UNSUPPORTED"):
        reject_dispatch_shapes(diagram)


def test_drawio_start_read_as_activity_start():
    from lxml import etree

    from tricc_oo.converters.drawio_params import read_start_as_activity_start

    diagram = etree.fromstring(
        '<diagram id="p" name="Page"><mxGraphModel><root>'
        '<object id="s" odk_type="start" process="triage"/></root></mxGraphModel></diagram>'
    )
    read_start_as_activity_start(diagram)
    shape = diagram.find(".//object")
    assert shape.attrib["odk_type"] == "activity_start" and "process" not in shape.attrib


# ---------------------------------------------------------------- equivalence with drawn segment pages


def test_entries_build_the_same_form_as_drawn_segment_pages(tmp_path):
    """segment_order_processes draws one page per segment (a start and a Go to); the same intervention
    with segments: entries gives the same questions in the same order (§6, equivalence)."""
    drawn = os.path.join(DATA, "segment_order_processes")
    assert build(drawn, tmp_path / "drawn", "XLSFormStrategy") == 0
    project = tmp_path / "entries"
    shutil.copytree(drawn, project)
    config = yaml.safe_load((project / "tricc.yaml").read_text())
    entries = []
    for path in config["interventions"][0]["activity"]:
        page = yaml.safe_load((project / path).read_text())
        if any(n.get("type") == "start" for n in page["nodes"]):
            goto = next((n for n in page["nodes"] if n.get("type") == "goto"), None)
            if goto is None:
                # a segment page with its own questions: the entry calls it (its start is read as activity_start)
                entries.append({"process": page["process"], "activity": page["id"]})
            else:
                entries.append({"process": page["process"], "activity": goto["link"]})
                os.remove(project / path)
    config["interventions"][0]["activity"] = []
    config["interventions"][0]["segments"] = entries
    (project / "tricc.yaml").write_text(yaml.safe_dump(config, sort_keys=False))
    assert build(str(project), tmp_path / "out", "XLSFormStrategy") == 0

    def rows(out):
        import re

        (form,) = glob.glob(os.path.join(str(out), "XLSFormStrategy", "visit", "*.xlsx"))
        df = pd.read_excel(form, sheet_name="survey", dtype=str).fillna("")
        # a drawn segment page with its own questions is now called: its group's instance suffix changes
        return [(t, re.sub(r"_\d+(_end)?$", r"\1", n) if "group" in t else n, r)
                for t, n, r in zip(df["type"], df["name"], df["relevance"])]

    # same questions, same order, same relevance: an end in a segment still stops the later ones
    assert rows(tmp_path / "out") == rows(tmp_path / "drawn")


# ---------------------------------------------------------------- review fixes (contract C1, C2, C4, C9; items 1, 12)

ADVICE = {
    "id": "advice", "name": "advice", "title": "Advice", "labels": ["provide-counseling"],
    "nodes": [{"id": "ad_start", "type": "activity_start", "name": "advice", "label": "Advice"},
              {"id": "ad_q", "type": "text", "name": "advice_given", "label": "Advice given"},
              {"id": "ad_end", "type": "activity_end"}],
    "edges": [{"id": "advice_e1", "source": "ad_start", "target": "ad_q"},
              {"id": "advice_e2", "source": "ad_q", "target": "ad_end"}],
}
WHEN = {"process": "history-and-physical", "dispatch": "when_danger", "inputs": {"danger": '"danger_sign"'}}


def _write(project, name, doc):
    (project / "activities" / name).write_text(yaml.safe_dump(doc, sort_keys=False))


def _all_survey(out, strategy, intervention):
    (form,) = glob.glob(os.path.join(str(out), strategy, intervention, "*.xlsx"))
    return pd.read_excel(form, sheet_name="survey", dtype=str).fillna("")


def _questionnaires(out, strategy="FHIRStrategy"):
    found = {}
    for path in glob.glob(os.path.join(str(out), strategy, "**", "Questionnaire-questionnaire-*.json"), recursive=True):
        found[os.path.basename(path)[len("Questionnaire-questionnaire-"):-len(".json")]] = json.load(open(path))
    return found


def _items(questionnaire):
    out = {}

    def walk(items):
        for item in items:
            out[item["linkId"]] = item
            walk(item.get("item", []))

    walk(questionnaire.get("item", []))
    return out


@pytest.fixture(scope="module")
def on_off(tmp_path_factory):
    """danger-signs, then symptoms only with a danger sign (on / off), then advice in a later process."""
    tmp = tmp_path_factory.mktemp("on_off")
    project = _segments_project(tmp, [{"activity": "danger-signs"}, WHEN, {"activity": "advice"}])
    _write(project, "advice.activity.yaml", ADVICE)
    out = tmp / "out"
    for strategy in ("XLSFormCHTStrategy", "FHIRStrategy"):
        assert build(str(project), out, strategy) == 0, strategy
    return out


def test_on_off_segment_skipped_in_cht_and_the_chain_goes_on(on_off):
    df = _all_survey(on_off, "XLSFormCHTStrategy", "visit").set_index("name")
    groups = df[df["type"] == "begin group"]
    # the segment runs only with a danger sign: its group is gated by a calculate of its row condition
    gate = groups.loc[[n for n in groups.index if n.startswith("symptoms_child")][0], "relevance"]
    assert gate.startswith("${gcalc_symptoms_child}")
    assert "danger_sign" in df.loc["gcalc_symptoms_child", "calculation"]
    # the later segment does not wait for it: advice is shown whether symptoms ran or not
    advice = groups.loc[[n for n in groups.index if n.startswith("advice")][0], "relevance"]
    assert advice in ("1", "true()", "")
    assert "symptoms" not in advice and "cough_days" not in advice
    assert not any("symptoms" in r for r in df.loc["advice_given":, "relevance"])


def test_on_off_segment_skipped_in_fhir_and_the_chain_goes_on(on_off):
    questionnaires = _questionnaires(on_off)
    history = _items(questionnaires["history-and-physical"])
    gate = json.dumps(history["symptoms_child"])
    assert "danger_sign" in gate and "calculatedExpression" in gate
    assert "symptoms_child" in json.dumps(history["symptoms_child_Ss_1"])
    # the later process's form is not gated by the skipped segment
    counseling = json.dumps(questionnaires["provide-counseling"])
    assert "advice_given" in counseling and "symptoms" not in counseling and "danger_sign" not in counseling


def _statement_chain(project, folder):
    """The repository statement ``folder`` and its parents, copied into ``project``; only ``folder`` active."""
    from tricc_oo.converters.capabilities import sha256_of

    root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "capabilities")
    by_id = {}
    for path in glob.glob(os.path.join(root, "*", "statement.json")):
        by_id[json.load(open(path))["id"]] = path
    (project / "capabilities").mkdir(exist_ok=True)
    entries, current = [], os.path.join(root, folder, "statement.json")
    while current:
        data = json.load(open(current))
        name = os.path.basename(os.path.dirname(current)) + ".json"
        shutil.copy(current, project / "capabilities" / name)
        entries.append({"package": data["id"], "version": data["version"], "source": "file",
                        "file": f"capabilities/{name}", "sha256": sha256_of(str(project / "capabilities" / name)),
                        "active": not entries})
        current = by_id[data["extends"]["package"]] if data.get("extends") else None
    return entries


def test_outputs_interventions_plans_only_the_interventions_built(tmp_path):
    # item 1: child's dispatch has no row for cht; the output builds infant only, so child is not planned
    project = tmp_path / "project"
    shutil.copytree(PROJECT, project)
    config = yaml.safe_load((project / "tricc.yaml").read_text())
    config["capabilities"] = _statement_chain(project, "xlsform-cht")
    config["outputs"] = {"cht": {"interventions": ["infant"]}}
    config["interventions"][0]["segments"][0]["inputs"] = {"outputStrategy": "'none'"}
    (project / "tricc.yaml").write_text(yaml.safe_dump(config, sort_keys=False))
    (project / "tables" / "registration_variant.yaml").write_text(
        (project / "tables" / "registration_variant.yaml").read_text().replace(
            '["-",               registration-fhir]', '["\'fhir\'", registration-fhir]'))
    out = tmp_path / "out"
    assert build(str(project), out, "XLSFormCHTStrategy") == 0
    segments = os.path.join(str(out), ".tricc-segments", "XLSFormCHTStrategy")
    assert os.listdir(segments) == ["infant.segments.yaml"]
    assert not glob.glob(os.path.join(str(out), "XLSFormCHTStrategy", "child", "*.xlsx"))
    # built, the same child stops the build (E_DISPATCH_NO_MATCH)
    config["outputs"] = {}
    (project / "tricc.yaml").write_text(yaml.safe_dump(config, sort_keys=False))
    assert build(str(project), tmp_path / "out2", "XLSFormCHTStrategy") == 1


def test_first_table_with_several_conditional_rows_on_fhir(tmp_path):
    project = _segments_project(tmp_path, [
        {"activity": "danger-signs"}, {"process": "history-and-physical", "activity": "weight-measurement"},
        {"process": "history-and-physical", "dispatch": "triage_rows",
         "inputs": {"danger": '"danger_sign"', "heavy": '"weight_kg" > 20'}},
    ])
    (project / "tables" / "triage_rows.yaml").write_text(yaml.safe_dump({
        "id": "triage_rows", "hit_policy": "first", "on_no_match": "skip",
        "inputs": [{"name": "danger", "type": "boolean"}, {"name": "heavy", "type": "boolean"}],
        "outputs": [{"name": "target", "type": "activity"}],
        "rules": [[True, "-", "symptoms-child"], ["-", True, "advice"], ["-", "-", None]],
    }, sort_keys=False))
    _write(project, "advice.activity.yaml", dict(ADVICE, labels=["history-and-physical"]))
    out = tmp_path / "out"
    assert build(str(project), out, "FHIRStrategy") == 0
    pages = list(yaml.safe_load_all(open(os.path.join(str(out), ".tricc-segments", "FHIRStrategy",
                                                      "visit.segments.yaml"))))
    assert [p["id"] for p in pages][-2:] == ["visit__401_history-and-physical__symptoms-child",
                                             "visit__401_history-and-physical__advice"]
    assert relevance(pages[-1]["nodes"][0]) == cql(
        '(("weight_kg" > 20) = true) and not Coalesce((("danger_sign") = true), false)')
    history = _items(_questionnaires(out)["history-and-physical"])
    assert "danger_sign" in json.dumps(history["symptoms_child"])
    advice_gate = json.dumps(history["advice"])
    assert "weight_kg" in advice_gate and "danger_sign" in advice_gate  # exclusive: not the earlier row
    # without the feature: inline (2026-12-27), both targets with the same exclusive relevances
    assert build(str(project), tmp_path / "cht", "XLSFormCHTStrategy") == 0
    cht = list(yaml.safe_load_all(open(os.path.join(str(tmp_path / "cht"), ".tricc-segments", "XLSFormCHTStrategy",
                                                    "visit.segments.yaml"))))
    assert [(p["id"], relevance(p["nodes"][0])) for p in cht][-2:] == [
        (p["id"], relevance(p["nodes"][0])) for p in pages[-2:]]
    names = set(survey(tmp_path / "cht", "XLSFormCHTStrategy", "visit")["name"])
    assert {"cough_days", "temperature", "advice_given"} <= names


DRAWIO_ACTIVITY = """<mxfile host="tricc-tests">
  <diagram name="MUAC" id="muacPage000000000001">
    <mxGraphModel><root>
      <mxCell id="0" /><mxCell id="1" parent="0" />
      <object odk_type="activity_start" label="MUAC" name="muac" id="mu-start-000000001">
        <mxCell parent="1" vertex="1"><mxGeometry height="40" width="120" as="geometry" /></mxCell>
      </object>
      <object odk_type="decimal" label="MUAC (cm)" name="muac_cm" id="mu-q-00000000000001">
        <mxCell parent="1" vertex="1"><mxGeometry height="40" width="120" as="geometry" /></mxCell>
      </object>
      <object odk_type="activity_end" label="End" name="muac_end" id="mu-end-0000000001">
        <mxCell parent="1" vertex="1"><mxGeometry height="40" width="120" as="geometry" /></mxCell>
      </object>
      <mxCell id="mu-e1-000000000001" edge="1" parent="1" source="mu-start-000000001" target="mu-q-00000000000001">
        <mxGeometry relative="1" as="geometry" /></mxCell>
      <mxCell id="mu-e2-000000000001" edge="1" parent="1" source="mu-q-00000000000001" target="mu-end-0000000001">
        <mxGeometry relative="1" as="geometry" /></mxCell>
    </root></mxGraphModel>
  </diagram>
</mxfile>
"""


def test_drawio_activity_built_through_segments(tmp_path):
    project = _segments_project(tmp_path, [
        {"process": "registration", "activity": "registration-2"},
        {"process": "history-and-physical", "activity": "muacPage000000000001"},
    ])
    (project / "activities" / "muac.drawio").write_text(DRAWIO_ACTIVITY)
    out = tmp_path / "out"
    for strategy in ("XLSFormStrategy", "FHIRStrategy"):
        assert build(str(project), out, strategy) == 0, strategy
    names = list(survey(out, "XLSFormStrategy", "visit")["name"])
    assert names == ["age_days", "muac_cm"]
    assert "muac_cm" in json.dumps(_questionnaires(out)["history-and-physical"])


def test_project_mixing_interventions_with_and_without_segments(tmp_path):
    project = tmp_path / "project"
    shutil.copytree(PROJECT, project)
    config = yaml.safe_load((project / "tricc.yaml").read_text())
    config["interventions"].append({"id": "legacy", "name": "legacy", "title": "Legacy",
                                    "activity": ["activities/danger-signs.activity.yaml"]})
    (project / "tricc.yaml").write_text(yaml.safe_dump(config, sort_keys=False))
    out = tmp_path / "out"
    assert build(str(project), out, "XLSFormCHTStrategy") == 0
    assert list(survey(out, "XLSFormCHTStrategy", "legacy")["name"]) == ["danger_sign"]
    assert list(survey(out, "XLSFormCHTStrategy", "infant")["name"]) == ["age_days", "weight_kg", "cht_scale_note"]
    assert "contact_name" in set(survey(out, "XLSFormCHTStrategy", "child")["name"])
    assert sorted(os.listdir(os.path.join(str(out), ".tricc-segments", "XLSFormCHTStrategy"))) == [
        "child.segments.yaml", "infant.segments.yaml"]


def test_listed_start_page_that_an_entry_runs(tmp_path):
    # C4: listed in activity: and run by an entry, a start page is read as activity_start
    project = _segments_project(tmp_path, [{"activity": "danger-signs"}, {"activity": "weight-measurement"}],
                                ["activities/danger-signs.activity.yaml"])
    out = tmp_path / "out"
    assert build(str(project), out, "XLSFormStrategy") == 0
    assert list(survey(out, "XLSFormStrategy", "visit")["name"]) == ["danger_sign", "weight_kg", "cht_scale_note"]


@pytest.mark.parametrize("cell", ["", "-", "null", None])
def test_table_with_an_empty_target_calls_nothing(tmp_path, cell):
    # C9: an empty cell, null or - is null: CHT builds no registration, FHIR still builds its own
    project = _segments_project(tmp_path, [
        {"process": "registration", "dispatch": "registration_variant",
         "inputs": {"outputStrategy": "OutputStrategy()"}},
        {"activity": "weight-measurement"},
    ])
    (project / "tables" / "registration_variant.yaml").write_text(yaml.safe_dump({
        "id": "registration_variant", "hit_policy": "first",
        "inputs": [{"name": "outputStrategy", "type": "string"}], "outputs": [{"name": "target", "type": "activity"}],
        "rules": [["'cht'", cell], ["-", "registration-fhir"]],
    }, sort_keys=False))
    out = tmp_path / "out"
    assert build(str(project), out, "XLSFormCHTStrategy") == 0
    assert list(survey(out, "XLSFormCHTStrategy", "visit")["name"]) == ["weight_kg", "cht_scale_note"]
    assert build(str(project), out, "XLSFormStrategy") == 0
    assert list(survey(out, "XLSFormStrategy", "visit")["name"])[0] == "patient_identifier"


def test_custom_process_after_a_cpg_process(tmp_path):
    # C2: follow-up-visit after registration runs between registration and history-and-physical
    project = _segments_project(tmp_path, [
        {"process": "history-and-physical", "activity": "weight-measurement"},
        {"process": "follow-up-visit", "activity": "advice"},
        {"process": "registration", "activity": "registration-2"},
    ])
    _write(project, "advice.activity.yaml", dict(ADVICE, labels=[]))
    config = yaml.safe_load((project / "tricc.yaml").read_text())
    config["processes"] = [{"id": "follow-up-visit", "after": "registration"}]
    (project / "tricc.yaml").write_text(yaml.safe_dump(config, sort_keys=False))
    out = tmp_path / "out"
    for strategy in ("XLSFormStrategy", "OpenSRPStrategy"):
        assert build(str(project), out, strategy) == 0, strategy
    assert list(survey(out, "XLSFormStrategy", "visit")["name"]) == [
        "age_days", "advice_given", "weight_kg", "cht_scale_note"]
    pages = list(yaml.safe_load_all(open(os.path.join(str(out), ".tricc-segments", "XLSFormStrategy",
                                                      "visit.segments.yaml"))))
    assert [p["id"] for p in pages] == ["visit__400_history-and-physical", "visit__310_follow-up-visit",
                                        "visit__300_registration"]
    assert "follow-up-visit" in _questionnaires(out, "OpenSRPStrategy")
    # the PlanDefinition orders the custom process by its tricc.yaml number
    (pd_path,) = [p for p in glob.glob(os.path.join(str(out), "OpenSRPStrategy", "**", "PlanDefinition-*.json"),
                                       recursive=True) if "intervention" in json.load(open(p)).get("name", "").lower()]
    orders = {}
    for action in json.load(open(pd_path))["action"][0]["action"]:
        ext = {e["url"].rsplit("/", 1)[-1]: e for e in action.get("extension", [])}
        if "tricc-process" in ext and "tricc-process-order" in ext:
            orders[ext["tricc-process"]["valueString"]] = ext["tricc-process-order"]["valueInteger"]
    assert orders.get("follow-up-visit") == 310 and orders.get("registration") == 300
    # and the actions themselves run in that order: the custom process is not put last
    assert [p for p in orders if p in ("registration", "follow-up-visit", "history-and-physical")] == [
        "registration", "follow-up-visit", "history-and-physical"]


def test_duplicate_activity_id_is_reported(tmp_path, caplog):
    # item 3: two files with one id across interventions: the first is read, both are named
    project = _segments_project(tmp_path, [{"activity": "weight-measurement"}])
    (project / "old").mkdir()
    shutil.copy(project / "activities" / "weight-measurement.activity.yaml", project / "old" / "copy.yaml")
    config = yaml.safe_load((project / "tricc.yaml").read_text())
    config["interventions"].append({"id": "other", "name": "other", "title": "Other",
                                    "activity": ["old/copy.yaml", "activities/danger-signs.activity.yaml"]})
    (project / "tricc.yaml").write_text(yaml.safe_dump(config, sort_keys=False))
    caplog.set_level(logging.WARNING, logger="default")
    assert run_project_build(str(project), str(tmp_path / "out"), cli_output_strategy="XLSFormStrategy") == 0
    warned = [r.getMessage() for r in caplog.records if "W_ACTIVITY_ID_DUPLICATE" in r.getMessage()]
    assert warned and "copy.yaml" in warned[0] and "weight-measurement.activity.yaml" in warned[0]


# ---------------------------------------------------------------- inline dispatch (2026-12-27)

RECORD_CHECK = {
    "id": "record-check", "name": "record_check", "title": "Record", "labels": ["registration"],
    "nodes": [{"id": "rc_start", "type": "activity_start", "name": "record_check", "label": "Record"},
              {"id": "rc_q", "type": "select_yesno", "name": "has_record", "label": "Has a record?",
               "options": [{"id": "rc_yes", "name": "yes", "label": "Yes"},
                           {"id": "rc_no", "name": "no", "label": "No"}]},
              {"id": "rc_end", "type": "activity_end"}],
    "edges": [{"id": "record_check_e1", "source": "rc_start", "target": "rc_q"},
              {"id": "record_check_e2", "source": "rc_q", "target": "rc_end", "value": "follow"}],
}


def _target(activity_id, question):
    """A target activity that asks ``question`` and then calls fever-check (reached from both targets)."""
    name = activity_id.replace("-", "_")
    return {
        "id": activity_id, "name": name, "title": activity_id, "labels": ["history-and-physical"],
        "nodes": [{"id": f"{name}_start", "type": "activity_start", "name": name, "label": activity_id},
                  {"id": f"{name}_q", "type": "text", "name": question, "label": question},
                  {"id": f"{name}_goto", "type": "goto", "link": "fever-check"},
                  {"id": f"{name}_end", "type": "activity_end"}],
        "edges": [{"id": f"{name}_e1", "source": f"{name}_start", "target": f"{name}_q"},
                  {"id": f"{name}_e2", "source": f"{name}_q", "target": f"{name}_goto"},
                  {"id": f"{name}_e3", "source": f"{name}_goto", "target": f"{name}_end"}],
    }


@pytest.fixture(scope="module")
def runtime_question(tmp_path_factory):
    """A dispatch on a question asked in an earlier segment (``has_record``), built for XLSForm (inline: both
    targets, each started by its exclusive row condition) and FHIR (switch, unchanged)."""
    tmp_path = tmp_path_factory.mktemp("runtime_question")
    project = _segments_project(tmp_path, [
        {"activity": "record-check"},
        {"process": "history-and-physical", "dispatch": "follow_up",
         "inputs": {"hasRecord": '"has_record" is true'}},
    ])
    (project / "tables" / "follow_up.yaml").write_text(yaml.safe_dump({
        "id": "follow_up", "hit_policy": "first", "on_no_match": "skip",
        "inputs": [{"name": "hasRecord", "type": "boolean"}],
        "outputs": [{"name": "target", "type": "activity"}],
        "rules": [[True, "follow-up"], ["-", "new-visit"]],
    }, sort_keys=False))
    _write(project, "record-check.activity.yaml", RECORD_CHECK)
    _write(project, "follow-up.activity.yaml", _target("follow-up", "follow_up_note"))
    _write(project, "new-visit.activity.yaml", _target("new-visit", "visit_reason"))
    out = tmp_path / "out"
    for strategy in ("XLSFormStrategy", "FHIRStrategy"):
        assert build(str(project), out, strategy) == 0, strategy
    return out


def _pages(out, strategy):
    return list(yaml.safe_load_all(open(os.path.join(str(out), ".tricc-segments", strategy, "visit.segments.yaml"))))


FIRST_ROW = cql('(("has_record" is true) = true)')
NOT_FIRST_ROW = cql('not Coalesce((("has_record" is true) = true), false)')


def test_inline_dispatch_builds_every_target_with_its_exclusive_relevance(runtime_question):
    pages = _pages(runtime_question, "XLSFormStrategy")
    assert [(p["id"], p["nodes"][1]["link"], relevance(p["nodes"][0])) for p in pages][-2:] == [
        ("visit__400_history-and-physical__follow-up", "follow-up", FIRST_ROW),
        ("visit__400_history-and-physical__new-visit", "new-visit", NOT_FIRST_ROW),
    ]
    (form,) = glob.glob(os.path.join(str(runtime_question), "XLSFormStrategy", "visit", "*.xlsx"))
    df = pd.read_excel(form, sheet_name="survey", dtype=str).fillna("")
    questions = df[df["type"].str.split().str[0].isin(QUESTION_TYPES)]
    names = list(questions["name"])
    assert {"has_record", "follow_up_note", "visit_reason"} <= set(names)
    # fever-check is reached from both targets: one instance per target page, names kept unique
    assert len([n for n in names if n.startswith("temperature")]) == 2
    assert len(names) == len(set(names))
    # each target's questions are gated by has_record, the second by its negation
    follow = df.loc[df["name"] == "follow_up_note"].index[0]
    visit = df.loc[df["name"] == "visit_reason"].index[0]

    calculations = dict(zip(df["name"], df["calculation"]))

    def gate(index):
        """Every relevance on the question and the groups that hold it, the group calculates they read
        replaced by their calculation."""
        rows, depth = [df.loc[index, "relevance"]], 0
        for i in range(index - 1, -1, -1):
            kind = df.loc[i, "type"]
            if kind == "end group":
                depth += 1
            elif kind == "begin group":
                if depth:
                    depth -= 1
                else:
                    rows.append(df.loc[i, "relevance"])
        return re.sub(r"\$\{(\w+)\}", lambda m: calculations.get(m.group(1)) or m.group(0), " ".join(rows))

    assert "has_record" in gate(follow) and "has_record" in gate(visit)
    assert "not(" not in gate(follow) and "not(" in gate(visit)


def test_switch_unchanged_on_fhir(runtime_question):
    pages = _pages(runtime_question, "FHIRStrategy")
    assert [(p["nodes"][1]["link"], relevance(p["nodes"][0])) for p in pages][-2:] == [
        ("follow-up", FIRST_ROW), ("new-visit", NOT_FIRST_ROW)]
    history = _items(_questionnaires(runtime_question)["history-and-physical"])
    assert "has_record" in json.dumps(history["follow_up"]) and "has_record" in json.dumps(history["new_visit"])
