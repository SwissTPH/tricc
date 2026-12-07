"""CHT: where a form reads its populate values depends on how it is started.

feature/20261207-cht-populate-by-start.md: a form started by a task (``on: event`` / ``on: task``)
gets its ``requires`` reads and patient populates through ``inputs/contact`` (the task hands them
over); an on-demand form reads them from the contact summary, ``requires`` within ``P1D``.
"""

from __future__ import annotations

import glob
import json
import logging
import shutil

import pandas as pd
import pytest
from pydantic import ValidationError

from tricc_oo.models.project_config import TriccProjectConfig
from tricc_oo.runner import run_project_build

from tests.test_requires import REQUIRES

EVENT_START = """    start:
      "on": event
      intervention: triage
      due: 0 d
"""

PATIENT_POPULATE = (
    "  - {id: pop_sex, type: populate, name: p_sex, label: Sex, context: patient}\n"
    "  - {id: sex_note, type: note, name: sex_note, label: Female, relevance: '\"p_sex\" = ''female'''}\n"
)


def _project(tmp_path, start=None):
    """A copy of the requires fixture; the consult started as given, with a patient populate."""
    root = tmp_path / "project"
    shutil.copytree(REQUIRES, root)
    config = (root / "tricc.yaml").read_text(encoding="utf-8")
    anchor = "    requires: [triage]\n"
    assert anchor in config
    if start:
        config = config.replace(anchor, anchor + start)
    (root / "tricc.yaml").write_text(config, encoding="utf-8")
    consult = root / "activities" / "consult.activity.yaml"
    text = consult.read_text(encoding="utf-8")
    text = text.replace("  - {id: end, type: end", PATIENT_POPULATE + "  - {id: end, type: end")
    text = text.replace(
        "  - {id: e5, source: heavy, target: end}",
        "  - {id: e5, source: heavy, target: pop_sex}\n"
        "  - {id: e6, source: pop_sex, target: sex_note}\n"
        "  - {id: e7, source: sex_note, target: end}",
    )
    consult.write_text(text, encoding="utf-8")
    return root


def _build(root, out):
    logging.disable(logging.WARNING)
    try:
        assert run_project_build(str(root), str(out), cli_output_strategy="XLSFormCHTStrategy") == 0
    finally:
        logging.disable(logging.NOTSET)
    return out


def _survey(out, form="consult"):
    (path,) = glob.glob(str(out / "**" / f"{form}.xlsx"), recursive=True)
    df = pd.read_excel(path, sheet_name="survey", dtype=str).fillna("")
    return df


def _row(df, name):
    rows = df[df["name"] == name]
    assert len(rows) == 1, f"{name}: {len(rows)} rows"
    return rows.iloc[0]


def _contact_group(df):
    """Names of the rows inside the ``inputs/contact`` group."""
    names, inside = [], False
    for _, row in df.iterrows():
        if row["type"] == "begin_group" and row["name"] == "contact":
            inside = True
        elif row["type"] == "end_group" and inside:
            break
        elif inside:
            names.append(row["name"])
    return names


def test_task_started_form_reads_requires_and_patient_from_the_contact(tmp_path):
    out = _build(_project(tmp_path, EVENT_START), tmp_path / "out")
    df = _survey(out)
    contact = _contact_group(df)
    # requires: a hidden field, no calculation, handed over by the task
    assert "weight" in contact and "muac" in contact
    assert _row(df, "weight")["calculation"] == ""
    assert _row(df, "weight_Vv_1")["calculation"] == "../inputs/contact/weight"
    assert _row(df, "load_muac")["calculation"] == "../inputs/contact/muac"
    # a patient populate: from the contact as well
    assert "p_sex" in contact
    assert _row(df, "load_p_sex")["calculation"] == "../inputs/contact/p_sex"
    # the task JS hands the requires reads over, not the patient fields (contact fields)
    (js,) = glob.glob(str(out / "**" / "consult.js"), recursive=True)
    required = open(js, encoding="utf-8").read().split("REQUIRED_DATA = [", 1)[1].split("]", 1)[0]
    assert "'weight'" in required and "'muac'" in required and "p_sex" not in required


def test_on_demand_form_reads_requires_and_patient_from_the_contact_summary(tmp_path):
    out = _build(_project(tmp_path), tmp_path / "out")
    df = _survey(out)
    contact = _contact_group(df)
    assert not {"weight", "muac", "p_sex"} & set(contact)
    assert _row(df, "weight_Vv_1")["calculation"] == "coalesce(instance('contact-summary')/context/weight_P1D,'')"
    assert _row(df, "load_muac")["calculation"] == "coalesce(instance('contact-summary')/context/muac_P1D,'')"
    assert _row(df, "p_sex")["calculation"] == "coalesce(instance('contact-summary')/context/p_sex,'')"
    # the requires reads are listed for the contact-summary script, recorded within a day
    (path,) = glob.glob(str(out / "**" / "consult.contact-summary.json"), recursive=True)
    groups = {g["concept"]: g for g in json.load(open(path, encoding="utf-8"))["concepts"]}
    assert groups["weight"]["window"] == "P1D" and groups["weight"]["fields"]["value"] == "weight_P1D"
    assert groups["muac"]["window"] == "P1D"


def test_one_start_per_intervention():
    with pytest.raises(ValidationError, match="one start"):
        TriccProjectConfig.model_validate(
            {
                "interventions": [
                    {"id": "parent", "title": "P", "activity": ["p/*"]},
                    {
                        "id": "child",
                        "title": "C",
                        "activity": ["c/*"],
                        "start": [
                            {"on": "demand"},
                            {"on": "event", "intervention": "parent", "due": "1 d"},
                        ],
                    },
                ]
            }
        )
