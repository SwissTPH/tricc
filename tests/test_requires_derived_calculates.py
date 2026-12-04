"""A form computes again the calculates the form it requires computes but does not persist.

The Global ALMANACH after-test forms read ``age_in_months``, computed (not persisted) by the first
form's registration page. See feature/20261204-requires-derived-calculates.md.
"""

from __future__ import annotations

import glob
import os
import shutil

import pandas as pd
import yaml

from tricc_oo.runner import run_project_build

FIXTURE = os.path.join(os.path.dirname(__file__), "data", "projects", "requires_derived_calculates")


def _survey(tmp_path, form="after", change=None):
    root = tmp_path / "project"
    shutil.copytree(FIXTURE, root)
    if change:
        change(root)
    assert run_project_build(str(root), str(root / "out")) == 0
    (path,) = glob.glob(str(root / "out" / "**" / f"{form}.xlsx"), recursive=True)
    return pd.read_excel(path, sheet_name="survey", dtype=str).fillna("").set_index("name")


def test_derived_calculates_are_computed_again_from_the_required_inputs(tmp_path):
    rows = _survey(tmp_path)
    # read from the encounter: the inputs the copied definition reads
    assert rows.loc["load_p_age_months", "calculation"] == "../inputs/contact/p_age_months"
    # computed again, the chain followed (age_in_days reads age_in_months)
    assert "${load_p_age_months}" in rows.loc["age_in_months", "calculation"]
    assert "${age_in_months}" in rows.loc["age_in_days", "calculation"]
    assert "${age_in_days}" in rows.loc["fast_breathing", "relevance"]


def test_a_calculate_drawn_here_too_is_a_later_version(tmp_path):
    def define_here(root):
        path = root / "activities" / "results.activity.yaml"
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        data["nodes"].append({"id": "t-d", "type": "calculate", "name": "age_in_days", "calculate": '"rr" * 0'})
        path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")

    rows = _survey(tmp_path, change=define_here)
    # the required form's value is the first version, read before the drawing here
    assert "${load_p_age_months}" in rows.loc["age_in_months", "calculation"]
    assert [n for n in rows.index if n.startswith("age_in_days")] == ["age_in_days_Vv_1", "age_in_days"]


def test_the_required_form_is_unchanged(tmp_path):
    rows = _survey(tmp_path, form="first")
    assert "${age_in_months}" in rows.loc["age_in_days", "calculation"]


def test_a_calculate_computed_from_the_flow_is_rebuilt_from_the_inputs(tmp_path):
    rows = _survey(tmp_path)
    # the first form's reach condition, written with the values read from the encounter
    assert rows.loc["young_infant", "type"] == "calculate"
    assert "${load_p_age_months}" in rows.loc["young_infant", "calculation"]
    assert "<2" in rows.loc["young_infant", "calculation"].replace(" ", "")
    assert "${young_infant}" in rows.loc["young_infant_note", "relevance"]


def test_a_generated_calculate_is_computed_again(tmp_path):
    rows = _survey(tmp_path)
    # final.<code> is built while linking the first form: from the accept / reject answer and the
    # manual classifications, both read from the encounter
    assert rows.loc["load_pre_final_dx_young", "calculation"] == "../inputs/contact/pre_final_dx_young"
    assert "${load_pre_final_dx_young}" in rows.loc["final_dx_young", "calculation"]
    assert "${final_dx_young}" in rows.loc["anchor_dx_young", "calculation"]


def test_fhir_computes_a_rebuilt_calculate_in_the_populate_layer(tmp_path):
    import json

    root = tmp_path / "project"
    shutil.copytree(FIXTURE, root)
    # one Questionnaire: the values carried over are items of the one that reads them (several
    # segments: values hung on the start page are in none of them yet, see the spec)
    results = root / "activities" / "results.activity.yaml"
    results.write_text(results.read_text(encoding="utf-8").replace("process: dispense-medications", "process: main"))
    assert run_project_build(str(root), str(root / "out"), cli_output_strategy="OpenSRPStrategy") == 0
    (main,) = glob.glob(str(root / "out" / "**" / "after-main.cql"), recursive=True)
    (helper,) = glob.glob(str(root / "out" / "**" / "after-Helper.cql"), recursive=True)
    # the form folder is out/<strategy>/after/after: ** matches it twice
    (questionnaire,) = set(
        glob.glob(str(root / "out" / "**" / "after" / "**" / "Questionnaire-questionnaire-main.json"), recursive=True)
    )
    # a CQL define over the encounter read, computed once at $populate
    define = next(line for line in open(main, encoding="utf-8") if line.startswith("define Calc_young_infant:"))
    assert 'Helper."@p_age_months' in define and "< 2" in define
    assert "GetPatientValue('young_infant')" not in open(helper, encoding="utf-8").read()

    def items(nodes):
        for item in nodes:
            yield item
            yield from items(item.get("item", []))

    item = next(i for i in items(json.load(open(questionnaire))["item"]) if i["linkId"] == "young_infant")
    assert item["type"] == "boolean"
    assert any(
        e["url"].endswith("initialExpression") and e["valueExpression"]["expression"] == "Calc_young_infant"
        for e in item["extension"]
    )


def test_an_option_of_a_required_select_resolves(tmp_path):
    rows = _survey(tmp_path)
    # "[Less than 1 month ago]" on the encounter read of vita_last: its code, from the first form
    assert "lt_1m" in rows.loc["no_vita_now", "relevance"]
    assert "${load_vita_last}" in rows.loc["no_vita_now", "relevance"]


def test_no_classification_page_without_a_proposed_classification(tmp_path):
    # the later form only anchors on dx_young (read from the first form): no manual
    # classifications to list, so no determine-diagnosis page (an empty select_multiple)
    rows = _survey(tmp_path)
    assert not [n for n in rows.index if n.startswith("tricc_manual_diag") and "select" in rows.loc[n, "type"]]
