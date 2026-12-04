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


def test_fhir_writes_the_carried_values_in_the_segment_that_reads_them(tmp_path):
    import json

    root = tmp_path / "project"
    shutil.copytree(FIXTURE, root)
    assert run_project_build(str(root), str(root / "out"), cli_output_strategy="OpenSRPStrategy") == 0
    # the later form is one segment (dispense-medications): its library and Questionnaire, not a
    # start page in none of them
    libraries = set(glob.glob(str(root / "out" / "**" / "after" / "**" / "after-*.cql"), recursive=True))
    (segment,) = [path for path in libraries if not path.endswith("-Helper.cql")]
    (helper,) = [path for path in libraries if path.endswith("-Helper.cql")]
    (questionnaire,) = set(
        glob.glob(str(root / "out" / "**" / "after" / "**" / "Questionnaire-*.json"), recursive=True)
    )
    defines = [line for line in open(segment, encoding="utf-8") if line.startswith("define ")]
    # a CQL define over the encounter read, computed once at $populate
    young = next(line for line in defines if line.startswith("define Calc_young_infant:"))
    assert 'Helper."@p_age_months' in young and "< 2" in young
    assert any(line.startswith("define Calc_load_vita_last:") for line in defines)
    assert "GetPatientValue('young_infant')" not in open(helper, encoding="utf-8").read()

    def items(nodes):
        for item in nodes:
            yield item
            yield from items(item.get("item", []))

    by_link = {i["linkId"]: i for i in items(json.load(open(questionnaire))["item"])}
    assert {"load_p_age_months", "load_vita_last", "age_in_months", "age_in_days", "final_dx_young"} <= set(by_link)
    item = by_link["young_infant"]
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


# stand-ins for the CHT app's stph-extras / nools-extras: copy every listed key found at any depth
_STPH_EXTRAS = """
function find(fields, key) {
  for (const [k, v] of Object.entries(fields || {})) {
    if (k === key) return v;
    if (v && typeof v === 'object') { const f = find(v, key); if (f !== undefined) return f; }
  }
}
function injectDataFromForm(ctx, prefix, list, forms, reports) {
  reports.filter(r => forms.includes(r.form)).forEach(r => list.forEach(k => {
    const v = find(r.fields, k); if (v !== undefined && v !== null) ctx[prefix + k] = v;
  }));
}
module.exports = {injectDataFromForm, isFormArrayHasSourceId: () => false};
"""
_NOOLS_EXTRAS = "module.exports = {getField: (r, p) => p.split('.').reduce((o, k) => o && o[k], r.fields)};"


def test_cht_task_carries_the_required_values_into_the_contact_inputs(tmp_path):
    import subprocess

    rows = _survey(tmp_path)
    assert rows.loc["load_vita_last", "calculation"] == "../inputs/contact/vita_last"
    (task,) = glob.glob(str(tmp_path / "project" / "out" / "**" / "after.js"), recursive=True)
    text = open(task, encoding="utf-8").read()
    required = "['p_age_months','p_age_weeks','pre_final_dx_young','tricc_manual_diag','vita_last']"
    assert f"const REQUIRED_DATA = {required};" in text
    if shutil.which("node") is None:
        return
    js = tmp_path / "js"
    js.mkdir()
    shutil.copy(task, js / "after.js")
    (js / "stph-extras.js").write_text(_STPH_EXTRAS, encoding="utf-8")
    (js / "nools-extras.js").write_text(_NOOLS_EXTRAS, encoding="utf-8")
    (js / "run.js").write_text(
        "const m = require('./after.js'); const content = {};\n"
        "m.afterContent(content, {_id: 'c1', name: 'Baby'}, {_id: 'r1', form: 'first', contact: {_id: 'c1'},\n"
        "  fields: {registration_1: {p_age_months: '1', vita_last: 'lt_1m'}, dd: {pre_final_dx_young: '1'}}});\n"
        "process.stdout.write(JSON.stringify(content.contact));\n",
        encoding="utf-8",
    )
    out = subprocess.run(["node", "run.js"], cwd=js, capture_output=True, text=True, check=True).stdout
    contact = __import__("json").loads(out.strip().splitlines()[-1])
    expected = {"_id": "c1", "name": "Baby", "p_age_months": "1", "vita_last": "lt_1m", "pre_final_dx_young": "1"}
    assert contact == expected
