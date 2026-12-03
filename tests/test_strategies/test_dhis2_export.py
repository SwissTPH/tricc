"""DHIS2 export defects found in the DHIS2 2.42 test bed (fix/20261203-dhis2-export-defects.md).

The fixture project ``tests/data/projects/dhis2_export`` is built once with ``-O DHIS2Strategy``;
each test reads the metadata file.
"""

import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PROJECT = os.path.join(REPO, "tests", "data", "projects", "dhis2_export")


def _build(project_dir):
    out = tempfile.mkdtemp(prefix="dhis2_export_")
    result = subprocess.run(
        [sys.executable, "tests/build.py", "-i", project_dir, "-o", out, "-O", "DHIS2Strategy"],
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    files = glob.glob(os.path.join(out, "**", "*_metadata.json"), recursive=True)
    assert files, result.stdout + result.stderr
    with open(files[0], encoding="utf-8") as file:
        metadata = json.load(file)
    log = ""
    log_file = os.path.join(out, "debug.log")
    if os.path.exists(log_file):
        with open(log_file, encoding="utf-8") as file:
            log = file.read()
    shutil.rmtree(out, ignore_errors=True)
    return metadata, log + result.stdout + result.stderr


@pytest.fixture(scope="module")
def metadata():
    return _build(PROJECT)[0]


def _data_element(metadata, name):
    return next(de for de in metadata.get("dataElements", []) if de["name"] == name)


def _rules_for_element(metadata, name, action_type="HIDEFIELD"):
    """The (rule, action) pairs of ``action_type`` that target the data element ``name``."""
    de_id = _data_element(metadata, name)["id"]
    rules = {rule["id"]: rule for rule in metadata.get("programRules", [])}
    return [
        (rules[action["programRule"]["id"]], action)
        for action in metadata.get("programRuleActions", [])
        if action["programRuleActionType"] == action_type and action.get("dataElement", {}).get("id") == de_id
    ]


def _hide_condition(metadata, name):
    pairs = _rules_for_element(metadata, name)
    assert len(pairs) == 1, pairs
    return pairs[0][0]["condition"]


# (a) HIDEFIELD hides when the relevance is false -------------------------------------------


def test_hidefield_condition_is_the_negated_relevance(metadata):
    # relevance "weight" > 30: hide when the weight is 30 or less
    assert _hide_condition(metadata, "weight_check") == "#{weight} <= 30"


# (c) no rule on a node without a data element ----------------------------------------------


def test_no_hidefield_on_a_calculate(metadata):
    element_ids = {de["id"] for de in metadata["dataElements"]}
    for action in metadata.get("programRuleActions", []):
        if action["programRuleActionType"] in ("HIDEFIELD", "SETMANDATORYFIELD"):
            assert action["dataElement"]["id"] in element_ids, action
    assert not any("is_heavy" in rule["name"] for rule in metadata.get("programRules", []))


# (b) conditions on select answers use the stored option code -------------------------------


def test_option_codes_are_the_option_names(metadata):
    codes = {option["shortName"]: option["code"] for option in metadata["options"]}
    assert codes == {"dry": "dry", "wet": "wet"}


def test_option_set_variable_reads_the_code(metadata):
    de_id = _data_element(metadata, "cough_kind")["id"]
    variable = next(
        v for v in metadata["programRuleVariables"] if v.get("dataElement", {}).get("id") == de_id
    )
    assert variable["useCodeForOptionSet"] is True


def test_select_one_condition_compares_the_code(metadata):
    assert _hide_condition(metadata, "wet_days") == "!(#{cough_kind} == 'wet')"


def test_yes_no_with_written_options_is_boolean(metadata):
    fever = _data_element(metadata, "fever")
    assert fever["valueType"] == "BOOLEAN"
    assert "optionSet" not in fever
    assert _hide_condition(metadata, "fever_days") == "!(#{fever} == true)"


def test_options_reference_their_option_set(metadata):
    # DHIS2 2.42 keeps the link on the option: an update without it empties the option set
    options = {option["id"]: option for option in metadata["options"]}
    for option_set in metadata["optionSets"]:
        for order, ref in enumerate(option_set["options"], start=1):
            assert options[ref["id"]]["optionSet"] == {"id": option_set["id"]}
            assert options[ref["id"]]["sortOrder"] == order


def test_select_with_option_set_has_option_set_value(metadata):
    for de in metadata["dataElements"]:
        assert bool(de.get("optionSet")) == bool(de.get("optionSetValue")), de


# (d) notes are text, not data elements -----------------------------------------------------


def test_notes_are_not_data_elements(metadata):
    names = {de["name"] for de in metadata["dataElements"]}
    assert not names & {"note_intro", "note_positive", "note_negative"}
    assert not any(de["valueType"] == "LONG_TEXT" for de in metadata["dataElements"])


def test_conditional_note_is_a_displaytext_rule(metadata):
    rules = {rule["id"]: rule for rule in metadata["programRules"]}
    shown = {
        action["content"]: rules[action["programRule"]["id"]]["condition"]
        for action in metadata["programRuleActions"]
        if action["programRuleActionType"] == "DISPLAYTEXT"
    }
    assert shown == {
        "Positive case - follow protocol": "#{has_symptom} == true",
        "Negative - routine care": "!(#{has_symptom} == true)",
    }
    for action in metadata["programRuleActions"]:
        if action["programRuleActionType"] == "DISPLAYTEXT":
            assert action["location"] == "feedback"


def test_static_note_is_the_section_description(metadata):
    (section,) = metadata["programStageSections"]
    assert section["description"] == "Weigh the child without clothes"


# (e) help and hint ---------------------------------------------------------------------------


def test_help_and_hint_are_the_data_element_description(metadata):
    weight = _data_element(metadata, "weight")
    assert weight["description"] == "e.g. 12.5 \u2014 Enter the weight in kilograms"


# (f) org units, compulsory -----------------------------------------------------------------


def test_program_org_units_from_tricc_yaml(metadata):
    assert metadata["programs"][0]["organisationUnits"] == [{"id": "TrBedOrgU01"}]


def test_program_without_org_units_warns():
    with tempfile.TemporaryDirectory() as tmp:
        project = os.path.join(tmp, "dhis2_export")
        shutil.copytree(PROJECT, project)
        config = os.path.join(project, "tricc.yaml")
        with open(config, encoding="utf-8") as file:
            text = file.read()
        text = text.replace("parameters:\n  dhis2_org_units:\n    - TrBedOrgU01\n", "")
        with open(config, "w", encoding="utf-8") as file:
            file.write(text)
        metadata, log = _build(project)
    assert "organisationUnits" not in metadata["programs"][0]
    assert "dhis2_org_units" in log


def _compulsory(metadata, name):
    de_id = _data_element(metadata, name)["id"]
    (stage,) = metadata["programStages"]
    return next(p["compulsory"] for p in stage["programStageDataElements"] if p["dataElement"]["id"] == de_id)


def test_required_false_is_not_compulsory(metadata):
    assert _compulsory(metadata, "comment") is False
    assert _compulsory(metadata, "weight") is True


def _mandatory_conditions(metadata, name):
    return [rule["condition"] for rule, _ in _rules_for_element(metadata, name, "SETMANDATORYFIELD")]


def test_conditional_required_is_a_setmandatoryfield_rule(metadata):
    # required "weight" > 30, shown when fever (the relevance it inherits from fever_days)
    assert _compulsory(metadata, "temperature") is False
    assert _mandatory_conditions(metadata, "temperature") == ["#{fever} == true && #{weight} > 30"]


def test_required_field_with_a_relevance_is_not_compulsory(metadata):
    # Capture does not hide a compulsory field: required while shown, through a rule
    assert _compulsory(metadata, "weight_check") is False
    assert _mandatory_conditions(metadata, "weight_check") == ["#{weight} > 30"]
    assert _mandatory_conditions(metadata, "wet_days") == ["#{cough_kind} == 'wet'"]
    assert _compulsory(metadata, "cough_kind") is True
    assert _mandatory_conditions(metadata, "cough_kind") == []


# program-owned UIDs ------------------------------------------------------------------------


def _program_owned_ids(metadata):
    ids = {metadata["programs"][0]["id"]}
    for key in ("programStages", "programStageSections", "programRules", "programRuleActions", "programRuleVariables"):
        ids |= {obj["id"] for obj in metadata.get(key, [])}
    for stage in metadata["programStages"]:
        ids |= {psde["id"] for psde in stage["programStageDataElements"]}
    return ids


def test_two_programs_with_the_same_questions_share_no_program_uid(metadata):
    with tempfile.TemporaryDirectory() as tmp:
        project = os.path.join(tmp, "dhis2_export")
        shutil.copytree(PROJECT, project)
        config = os.path.join(project, "tricc.yaml")
        with open(config, encoding="utf-8") as file:
            text = file.read()
        with open(config, "w", encoding="utf-8") as file:
            file.write(text.replace("name: dhis2_export", "name: dhis2_other"))
        other, _ = _build(project)
    assert other["programs"][0]["name"] == "dhis2_other"
    assert not _program_owned_ids(metadata) & _program_owned_ids(other)
    # the data elements are shared: same question, same data element
    assert {de["id"] for de in metadata["dataElements"]} == {de["id"] for de in other["dataElements"]}


def test_program_uids_are_unique(metadata):
    ids = sorted(_program_owned_ids(metadata))
    assert len(ids) == len(set(ids))
    (stage,) = metadata["programStages"]
    assert stage["id"] != metadata["programs"][0]["id"]
