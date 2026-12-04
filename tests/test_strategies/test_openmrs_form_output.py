"""OpenMRS O3 form output checked against what the O3 form engine runs (issues #143-#146).

Each test builds a YAML fixture with ``-O OpenMRSStrategy`` and inspects the written form.
"""

import glob
import json
import os
import re
import subprocess
import sys
import tempfile

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FIXTURES = os.path.join(REPO, "tests", "data", "yaml")


def build(fixture, out):
    """Build ``fixture`` into ``out`` and return the form JSON."""
    subprocess.run(
        [
            sys.executable, "tests/build.py", "-i", os.path.join(FIXTURES, fixture), "-o", out,
            "-I", "YamlStrategy", "-O", "OpenMRSStrategy",
        ],
        cwd=REPO,
        check=True,
        capture_output=True,
    )
    forms = glob.glob(os.path.join(out, "*.json"))
    assert len(forms) == 1, forms
    with open(forms[0], encoding="utf-8") as file:
        return json.load(file)


def all_questions(form):
    for page in form["pages"]:
        for section in page["sections"]:
            yield from section["questions"]


@pytest.fixture(scope="module")
def edge_labels():
    with tempfile.TemporaryDirectory() as out:
        yield build("edge_labels.yaml", out), out


def by_id(form):
    return {question["id"]: question for question in all_questions(form)}


# --- #145: version() is not a form-engine function ---------------------------------------------

def test_version_is_a_build_time_literal(edge_labels):
    form, _ = edge_labels
    version = by_id(form)["version"]["questionOptions"]["calculate"]["calculateExpression"]
    assert "version()" not in json.dumps(form)
    assert re.fullmatch(r"'\d{12}'", version), version
    # the form record carries the same build version
    assert form["version"] == version.strip("'")


# --- #143: conditions on a select compare with the answer concept UUID -------------------------

UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|\d+A{20,}"


def answers(question, label):
    return {a["label"]: a["concept"] for a in question["questionOptions"]["answers"]}[label]


def test_select_one_condition_uses_the_answer_concept(edge_labels):
    form, _ = edge_labels
    questions = by_id(form)
    no = answers(questions["cough"], "No")
    weight = questions["weight"]["hide"]["hideWhenExpression"]
    # select_one: one value, compared with ===, which does not throw while the field is empty
    assert f"cough === '{no}'" in weight, weight
    assert "includes('no')" not in weight


def test_select_multiple_condition_uses_the_answer_concept(edge_labels):
    form, _ = edge_labels
    questions = by_id(form)
    rash = answers(questions["signs"], "Rash")
    pain = answers(questions["signs"], "Pain")
    assert f"(signs ?? []).includes('{rash}')" in questions["rash_size"]["hide"]["hideWhenExpression"]
    # calculated fields: the option name is no longer quoted (the engine read 'rash' as the field id)
    calculations = {q["id"]: q["questionOptions"]["calculate"]["calculateExpression"] for q in all_questions(form)
                    if "calculate" in q.get("questionOptions", {})}
    assert calculations["rash"] == f"((signs ?? []).includes('{rash}'))"
    assert calculations["pain"] == f"((signs ?? []).includes('{pain}'))"


def test_every_quoted_select_value_is_a_concept(edge_labels):
    form, _ = edge_labels
    text = json.dumps(form)
    for literal in re.findall(r"(?:includes\(|=== )'([^']*)'", text):
        assert re.fullmatch(UUID, literal) or re.fullmatch(r"\d{12}", literal), literal


# --- #144: dropdown / multi-select + a calculation reading it freezes the O3 form engine --------

def test_selects_render_as_radio_and_checkbox(edge_labels):
    form, _ = edge_labels
    questions = by_id(form)
    renderings = {q["questionOptions"].get("rendering") for q in all_questions(form)}
    assert questions["fever"]["questionOptions"]["rendering"] == "radio"  # select_yesno
    assert questions["cough"]["questionOptions"]["rendering"] == "radio"  # select_one
    assert questions["signs"]["questionOptions"]["rendering"] == "checkbox"  # select_multiple
    assert not renderings & {"select", "multiCheckbox"}


# --- #146: the metadata the form needs, as an OpenMRS Initializer configuration -----------------

def read_csv(path):
    import csv

    with open(path, encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def test_initializer_configuration_is_written(edge_labels):
    form, out = edge_labels
    config = os.path.join(out, "configuration")
    # the form itself, for the Initializer ampathforms domain, same content as the top-level form
    with open(os.path.join(config, "ampathforms", "my_project.json"), encoding="utf-8") as file:
        assert json.load(file) == form
    types = read_csv(os.path.join(config, "encountertypes", "my_project.csv"))
    # the ampathforms loader finds the encounter type by the form's "encounter" name
    assert [(t["Uuid"], t["Name"]) for t in types] == [(form["encounterType"], form["encounter"])]


def test_initializer_concepts(edge_labels):
    form, out = edge_labels
    rows = read_csv(os.path.join(out, "configuration", "concepts", "my_project.csv"))
    concepts = {row["Uuid"]: row for row in rows}
    questions = by_id(form)
    obs = [q for q in all_questions(form) if q.get("type") == "obs" and q["questionOptions"].get("concept")]
    # every concept an obs question uses is defined, with a datatype that fits its rendering
    for question in obs:
        row = concepts[question["questionOptions"]["concept"]]
        assert row["Data class"] == "Question"
        rendering = question["questionOptions"]["rendering"]
        expected = {"number": "Numeric", "radio": "Coded", "checkbox": "Coded"}[rendering]
        assert row["Data type"] == expected, question["id"]
        if expected == "Coded":
            answers_ = [a["concept"] for a in question["questionOptions"]["answers"]]
            assert row["Answers"].split(";") == answers_
    # integer fields do not allow decimals (TRICC writes integer and decimal as rendering number)
    assert concepts[questions["weight"]["questionOptions"]["concept"]]["Allow decimals"] == "No"
    # generated answer concepts are defined before the questions that list them; CIEL ones are not
    order = [row["Uuid"] for row in rows]
    for answer in questions["cough"]["questionOptions"]["answers"] + questions["signs"]["questionOptions"]["answers"]:
        assert concepts[answer["concept"]]["Data type"] == "N/A"
        assert order.index(answer["concept"]) < order.index(questions["cough"]["questionOptions"]["concept"])
    assert "1065AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" not in concepts
    # fully specified names are unique (OpenMRS refuses duplicates)
    names = [row["Fully specified name:en"] for row in rows]
    assert len(names) == len(set(names))


def test_decimal_concept_allows_decimals():
    # as_group_page_wins.yaml: m_temp is a decimal
    with tempfile.TemporaryDirectory() as out:
        form = build("as_group_page_wins.yaml", out)
        rows = read_csv(glob.glob(os.path.join(out, "configuration", "concepts", "*.csv"))[0])
    concept = by_id(form)["m_temp"]["questionOptions"]["concept"]
    row = {row["Uuid"]: row for row in rows}[concept]
    assert (row["Data type"], row["Allow decimals"]) == ("Numeric", "Yes")


def test_form_is_published(edge_labels):
    # O3 lists only published forms in the patient chart's Clinical forms
    form, _ = edge_labels
    assert form["published"] is True and form["retired"] is False


def test_integer_fields_disallow_decimals(edge_labels):
    # the concept has allowDecimal false: the server refuses 38.5 on save, the engine checks it on entry
    form, _ = edge_labels
    assert by_id(form)["weight"]["questionOptions"]["disallowDecimals"] is True
