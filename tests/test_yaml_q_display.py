"""Questionnaire texts come from the concept's ``q-display`` designation, else its ``display``,
per language; formatted texts from ``designation-doc``
(feature/20261218-concept-texts-q-display-and-message-tree.md)."""

from __future__ import annotations

import glob
import json
import logging

import pandas as pd

from tricc_oo.runner import run_project_build
from tricc_oo.text import from_html

HL7 = "http://terminology.hl7.org/CodeSystem/designation-usage"
TRICC = "https://tricc.org/CodeSystem/designation-use"
DOC = "https://tricc.org/StructureDefinition/designation-doc"
SCOPE = "https://tricc.org/StructureDefinition/designation-intervention"


def _d(lang, code, value, system=TRICC, **extra):
    return {"language": lang, "use": {"system": system, "code": code}, "value": value, **extra}


def _doc(lang, html, markdown):
    """A formatted q-display: its Markdown ``value`` and its ``designation-doc``."""
    doc = json.dumps(from_html(html), separators=(",", ":"))
    return _d(lang, "q-display", markdown, extension=[{"url": DOC, "valueString": doc}])


CODESYSTEM = {
    "resourceType": "CodeSystem",
    "id": "demo",
    "name": "demo",
    "url": "http://example.com/fhir/CodeSystem/demo",
    "status": "draft",
    "content": "complete",
    "concept": [
        {
            "code": "warn_n",
            "display": "Danger sign warning",
            "designation": [
                _doc("en", '<span style="color:red"><b>Danger</b></span> sign', "**Danger** sign"),
                _doc("fr", '<span style="color:red"><b>Danger</b></span> grave', "**Danger** grave"),
            ],
        },
        {
            "code": "age",
            "display": "Age",
            "designation": [
                _d("en", "q-display", "How old is the child?"),
                _d("fr", "display", "Âge", system=HL7),
                _d("fr", "q-display", "  "),  # empty: falls back to the French display
                _d("en", "hint", "Completed years"),
                _d("fr", "hint", "Années révolues"),
                _d("en", "help", "Ask the caregiver"),
                _d("fr", "help", "Demander à la personne"),
            ],
        },
        {"code": "fever", "display": "Fever", "designation": [_d("en", "q-display", "Does the child have fever?")]},
        {
            "code": "fever_yes",
            "display": "Fever: yes",
            "designation": [_d("en", "q-display", "Yes, fever"), _d("fr", "q-display", "Oui, fièvre")],
        },
        {
            "code": "intro",
            "display": "Welcome",
            # a text for one intervention is not read
            "designation": [_d("en", "q-display", "Scoped", extension=[{"url": SCOPE, "valueCode": "other"}])],
        },
    ],
}

MAIN_YAML = """
id: qd_main
title: Q-display main
process: main
nodes:
  - {id: start, type: start, label: Q-display demo, name: start_qd}
  - {id: intro, type: note, name: intro}
  - {id: warn, type: note, name: warn_n}
  - {id: age, type: integer, name: age, required: true}
  - id: fev
    type: select_one
    name: fever
    options:
      - {id: o1, name: fever_yes}
  - {id: end, type: end, name: end_qd, label: End}
edges:
  - {source: start, target: intro}
  - {source: intro, target: warn}
  - {source: warn, target: age}
  - {source: age, target: fev}
  - {source: fev, target: end}
"""


def _build(tmp_path, output="XLSFormStrategy", languages=None):
    (tmp_path / "yaml").mkdir()
    (tmp_path / "terminology").mkdir()
    (tmp_path / "yaml" / "main.yaml").write_text(MAIN_YAML, encoding="utf-8")
    (tmp_path / "terminology" / "demo.json").write_text(json.dumps(CODESYSTEM), encoding="utf-8")
    lines = [
        "title: Q-display demo",
        "input_strategy: YamlStrategy",
        f"output_strategies: [{output}]",
        "terminology: [terminology/*]",
        "interventions:",
        "  - id: qd",
        "    name: qd_demo",
        "    title: Q-display",
        "    activity: [yaml/*]",
    ]
    if languages:
        lines.insert(3, f"parameters: {{languages: {languages}}}")
    (tmp_path / "tricc.yaml").write_text("\n".join(lines), encoding="utf-8")
    logging.disable(logging.WARNING)
    try:
        assert run_project_build(str(tmp_path), str(tmp_path / "out")) == 0
    finally:
        logging.disable(logging.NOTSET)
    (form,) = glob.glob(str(tmp_path / "out" / "**" / "*.xlsx"), recursive=True)
    survey = pd.read_excel(form, sheet_name="survey", dtype=str).fillna("")
    choices = pd.read_excel(form, sheet_name="choices", dtype=str).fillna("")
    return survey, choices


def _row(df, column, value):
    rows = df[df[column] == value]
    assert len(rows) == 1, f"{value}: {list(df[column])}"
    return rows.iloc[0]


TWO_LANGUAGES = "{default: en, available: [en, fr]}"
RED_DANGER = '<span style="color: red">**Danger**</span>'


def test_q_display_wins_over_display(tmp_path):
    survey, choices = _build(tmp_path)
    assert _row(survey, "name", "age")["label"] == "How old is the child?"
    assert _row(survey, "name", "fever")["label"] == "Does the child have fever?"
    assert _row(choices, "value", "fever_yes")["label"] == "Yes, fever"


def test_scoped_q_display_is_not_read(tmp_path):
    survey, _ = _build(tmp_path)
    assert _row(survey, "name", "intro")["label"] == "Welcome"


def test_odk_formatted_q_display_has_no_colour(tmp_path):
    survey, _ = _build(tmp_path)
    assert _row(survey, "name", "warn_n")["label"] == "**Danger** sign"


def test_cht_formatted_q_display_keeps_colour(tmp_path):
    survey, _ = _build(tmp_path, output="XLSFormCHTStrategy")
    assert _row(survey, "name", "warn_n")["label"] == f"{RED_DANGER} sign"


def test_translations_per_language(tmp_path):
    survey, choices = _build(tmp_path, languages=TWO_LANGUAGES)
    age = _row(survey, "name", "age")
    assert (age["label::en"], age["label::fr"]) == ("How old is the child?", "Âge")  # empty q-display
    assert (age["hint::en"], age["hint::fr"]) == ("Completed years", "Années révolues")
    assert (age["help::en"], age["help::fr"]) == ("Ask the caregiver", "Demander à la personne")
    warn = _row(survey, "name", "warn_n")
    assert (warn["label::en"], warn["label::fr"]) == ("**Danger** sign", "**Danger** grave")
    option = _row(choices, "value", "fever_yes")
    assert (option["label::en"], option["label::fr"]) == ("Yes, fever", "Oui, fièvre")


def test_cht_translations_keep_colour(tmp_path):
    survey, _ = _build(tmp_path, output="XLSFormCHTStrategy", languages=TWO_LANGUAGES)
    warn = _row(survey, "name", "warn_n")
    assert (warn["label::en"], warn["label::fr"]) == (f"{RED_DANGER} sign", f"{RED_DANGER} grave")
