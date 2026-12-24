"""Builds of a project whose interventions list their segments (feature/20261224-dmn-dispatch.md §2, §6).

``tests/data/projects/segments_dispatch``: ``child`` picks its registration by output (a dispatch on
``Output()``) and its symptoms from patient data (a run-time dispatch: FHIR writes it, the XLSForm outputs
take the first row left); ``infant`` lists plain segments.
"""

from __future__ import annotations

import glob
import json
import logging
import os
import shutil

import pandas as pd
import pytest
import yaml

from tricc_oo.runner import run_project_build

DATA = os.path.join(os.path.dirname(__file__), "data", "projects")
PROJECT = os.path.join(DATA, "segments_dispatch")
QUESTION_TYPES = ("text", "integer", "decimal", "select_one", "note")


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
        "child__30_registration", "child__31_registration", "child__40_history-and-physical",
        "child__41_history-and-physical",
    ]
    assert [p["nodes"][1]["link"] for p in pages] == [
        "registration", "danger-signs", "weight-measurement", "symptoms-child",
    ]


def test_runtime_dispatch_without_the_feature_uses_the_first_row(built):
    cht = survey(built, "XLSFormCHTStrategy", "child").set_index("name")
    assert "danger_sign" not in cht.loc["cough_days", "relevance"]
    pages = list(yaml.safe_load_all(open(os.path.join(str(built), ".tricc-segments", "XLSFormCHTStrategy",
                                                      "child.segments.yaml"))))
    assert "relevance" not in pages[-1]["nodes"][0]


def test_runtime_dispatch_in_fhir_is_started_by_its_row_condition(built):
    pages = list(yaml.safe_load_all(open(os.path.join(str(built), ".tricc-segments", "FHIRStrategy",
                                                      "child.segments.yaml"))))
    assert pages[-1]["nodes"][0]["relevance"] == '(("danger_sign") = true)'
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
                                            "inputs": {"output": "'none'"}}])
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
