"""YamlStrategy builds what DrawioStrategy builds (fix/20261123-yaml-reader-parity.md).

One fixture per point of the fix, ``tests/data/yaml/yaml_parity_*.yaml``. The form-level tests
build the fixture with ``tests/build.py`` (as the CLI does); the others read the linked model.
"""

import glob
import logging
import os
import subprocess
import sys
import tempfile
from types import SimpleNamespace

import pandas as pd
import pytest

from tests.helpers import load_yaml_project
from tricc_oo.converters.xml_to_tricc import parse_expression
from tricc_oo.models.calculate import TriccNodeBridge, TriccNodeEnd, TriccNodePopulate, TriccNodeProposedDiagnosis
from tricc_oo.models.calculate import TriccNodeWait
from tricc_oo.models.tricc import (
    TriccNodeActivity,
    TriccNodeGoTo,
    TriccNodeLinkIn,
    TriccNodeLinkOut,
    TriccNodeSelectNotAvailable,
)
from tricc_oo.strategies.output.dhis2_form import DHIS2Strategy
from tricc_oo.strategies.output.html_form import HTMLStrategy
from tricc_oo.strategies.output.openmrs_form import OpenMRSStrategy
from tricc_oo.strategies.registry import get_output_strategy

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
YAML_DIR = os.path.join(REPO, "tests", "data", "yaml")


def _path(fixture):
    return os.path.join(YAML_DIR, fixture)


def survey(fixture, output_strategy="XLSFormStrategy"):
    """Build ``fixture`` with tests/build.py and return its XLSForm survey sheet."""
    with tempfile.TemporaryDirectory() as out:
        result = subprocess.run(
            [
                sys.executable, "tests/build.py", "-i", _path(fixture), "-o", out,
                "-I", "YamlStrategy", "-O", output_strategy,
            ],
            cwd=REPO,
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONPATH": REPO},
        )
        assert result.returncode == 0, result.stderr[-3000:]
        (xlsx,) = glob.glob(os.path.join(out, "**", "*.xlsx"), recursive=True)
        return pd.read_excel(xlsx, sheet_name="survey").astype(str).replace("nan", "")


def _activities(project):
    """Every page and activity instance reachable from the project pages."""
    seen, stack = {}, list(project.pages.values())
    while stack:
        activity = stack.pop()
        if id(activity) in seen:
            continue
        seen[id(activity)] = activity
        stack += [n for n in activity.nodes.values() if isinstance(n, TriccNodeActivity)]
    return list(seen.values())


@pytest.fixture(autouse=True)
def _quiet():
    logging.disable(logging.WARNING)
    yield
    logging.disable(logging.NOTSET)


# 1. link_in / link_out


def test_link_in_and_link_out_are_read():
    project = load_yaml_project(_path("yaml_parity_link_in_out.yaml"))
    nodes = project.pages["link_main"].nodes.values()
    assert [n.name for n in nodes if isinstance(n, TriccNodeLinkIn)] == ["to_shared"]
    # the reference is the name of the link in, not an expression
    assert {n.reference for n in project.pages["link_main"].nodes.values()
            if isinstance(n, TriccNodeLinkOut)} <= {"to_shared"}


def test_question_after_a_link_in_is_in_the_form():
    df = survey("yaml_parity_link_in_out.yaml")
    row = df[df["name"] == "q_shared"]
    assert len(row) == 1
    # reached from both link outs
    assert "${q_branch},'')=0" in row["relevance"].iloc[0]
    assert "${q_branch},'')=1" in row["relevance"].iloc[0]


# 2. a goto followed by the calling page's end


def test_goto_next_node_stays_in_the_calling_page():
    project = load_yaml_project(_path("yaml_parity_goto_then_end.yaml"))
    main_end = next(n for n in project.pages["goto_end_main"].nodes.values() if isinstance(n, TriccNodeEnd))
    for activity in _activities(project):
        if activity.id != "goto_end_main":
            assert main_end.id not in activity.nodes, f"{activity.name} holds the start page's end"


def test_expanded_goto_leaves_the_page():
    project = load_yaml_project(_path("yaml_parity_goto_then_end.yaml"))
    caller = [a for a in _activities(project) if a.name == "caller" and a.instance != 0]
    assert caller
    for activity in caller:
        assert not [n for n in activity.nodes.values() if isinstance(n, TriccNodeGoTo)]


# 3. an activity page is not a start page


def test_activity_page_is_not_a_start_page():
    project = load_yaml_project(_path("yaml_parity_activity_page.yaml"))
    starts = project.start_pages["main"]
    assert starts.id != "helper"
    assert all(
        page.id != "helper"
        for pages in project.start_pages.values()
        for page in (pages if isinstance(pages, list) else [pages])
    )


def test_start_page_listed_after_an_activity_page_is_walked():
    names = list(survey("yaml_parity_activity_page.yaml")["name"])
    assert "q_main" in names and "q_helper" in names
    assert names.index("q_main") < names.index("q_helper")


# 4. unlinked calculate-like nodes


def test_unlinked_calculate_like_nodes_are_walked():
    project = load_yaml_project(_path("yaml_parity_unlinked_calculates.yaml"))
    calculates = project.pages["unlinked"].calculates
    assert any(isinstance(n, TriccNodeProposedDiagnosis) for n in calculates)
    assert any(isinstance(n, TriccNodePopulate) for n in calculates)
    assert project.pages["unlinked"].root not in calculates


def test_unlinked_proposed_diagnosis_is_in_the_form():
    assert "dx_fever" in set(survey("yaml_parity_unlinked_calculates.yaml")["name"])


# 5. wait and bridge


def test_wait_and_bridge_are_read():
    project = load_yaml_project(_path("yaml_parity_wait_bridge.yaml"))
    kinds = {type(n) for n in project.pages["wait_bridge"].nodes.values()}
    assert TriccNodeWait in kinds and TriccNodeBridge in kinds


def test_questions_after_wait_and_bridge_are_in_the_form():
    names = set(survey("yaml_parity_wait_bridge.yaml")["name"])
    assert {"q_rr1", "q_rr2"} <= names


# 6. a CQL null argument


def test_null_argument_exports_as_no_value_on_cht():
    df = survey("yaml_parity_null_operand.yaml", "XLSFormCHTStrategy")
    calc = dict(zip(df["name"], df["calculation"]))
    assert calc["diazepam_dose"] == "cht:extension-lib('drugs.js','diazepam',${age_in_months},'')"
    assert calc["age_or_null"] == "number(coalesce(${age_in_months}, ''))"


@pytest.mark.parametrize(
    "strategy, cql, fhirpath",
    [
        ("XLSFormStrategy", "coalesce(${age_in_months}, '')", None),
        ("XLSFormCHTStrategy", "coalesce(${age_in_months}, '')", None),
        ("FHIRStrategy", "Coalesce(Helper.GetObservationValue('age_in_months'), null)", "{}"),
        ("OpenSRPStrategy", "Coalesce(Helper.GetObservationValue('age_in_months'), null)", "{}"),
    ],
)
def test_null_operand_in_each_output(strategy, cql, fhirpath, tmp_path):
    project = load_yaml_project(_path("yaml_parity_null_operand.yaml"))
    output = get_output_strategy(strategy)(project, str(tmp_path))
    assert output.get_tricc_operation_expression(parse_expression("", 'Coalesce("age_in_months", null)')) == cql
    if fhirpath is not None:
        assert output.get_tricc_operation_operand_fhirpath(None) == fhirpath


@pytest.mark.parametrize(
    "strategy, expected",
    [(DHIS2Strategy, "''"), (HTMLStrategy, "null"), (OpenMRSStrategy, "null")],
)
def test_null_operand_in_other_outputs(strategy, expected):
    # the None case comes first and reads nothing from the strategy (HTMLStrategy is abstract)
    assert strategy.get_tricc_operation_operand(SimpleNamespace(), None) == expected


# 7. the ends of two process pages


def test_later_end_version_is_linked_in_its_own_page():
    project = load_yaml_project(_path("yaml_parity_end_versions.yaml"))
    registration = project.pages["registration"]
    testing_end = next(n for n in project.pages["testing"].nodes.values() if isinstance(n, TriccNodeEnd))
    assert testing_end.id not in registration.nodes


def test_two_process_pages_with_an_end_build():
    df = survey("yaml_parity_end_versions.yaml")
    calc = dict(zip(df["name"], df["calculation"]))
    # the form ends when either page ends it: the later end ORs the earlier version
    assert calc["end_testing_end"] == (
        "number(coalesce(${test_ordered},'')=1 or ${end_registration_end_Vv_1}>=1)"
    )
    relevance = dict(zip(df["name"], df["relevance"]))
    tests_group = next(n for n in df["name"] if n.startswith("testing_") and not n.endswith("_end"))
    assert relevance[tests_group] == "${end_registration_end_Vv_1}<1"


# 8. a not-available node belongs to the question before it


def test_not_available_gets_its_parent():
    project = load_yaml_project(_path("not_available_titled.yaml"))
    page = project.pages["not_available_titled"]
    (not_available,) = [n for n in page.nodes.values() if isinstance(n, TriccNodeSelectNotAvailable)]
    assert not_available.parent is page.nodes["weight"]


def test_not_available_is_shown_while_its_question_is_empty():
    df = survey("not_available_titled.yaml")
    row = df[df["name"] == "weight_na"].iloc[0]
    assert row["relevance"] == "coalesce(${weight},'')=''"
    assert row["constraint"] == "coalesce(${weight},'')=''"


# 9. a save target read before its question is walked

SAVE_PROJECT = os.path.join(REPO, "tests", "data", "projects", "yaml_parity_save")


def test_save_target_is_a_known_concept():
    from tricc_oo.converters.datadictionnary import find_concept
    from tricc_oo.models.tricc import TriccIntervention
    from tricc_oo.strategies.input.yaml import YamlStrategy

    def read(*parts):
        with open(os.path.join(SAVE_PROJECT, *parts), encoding="utf-8") as f:
            return f.read()

    project = TriccIntervention()
    YamlStrategy.load_terminology(project, [("demo", read("terminology", "demo.codesystem.json"))])
    pages = [read("activities", f"{name}.activity.yaml") for name in ("main", "first", "second")]
    YamlStrategy([]).load(pages, "", project)
    concept = find_concept(project.code_systems, "saved_flag")
    assert concept is not None
    assert find_concept(project.code_systems, "q_flag") is not None  # the authored ones stay


def test_calculate_reading_a_later_save_target_builds(tmp_path):
    from tricc_oo.runner import run_project_build

    assert run_project_build(SAVE_PROJECT, str(tmp_path), cli_output_strategy="XLSFormStrategy") == 0
    (xlsx,) = glob.glob(os.path.join(str(tmp_path), "**", "*.xlsx"), recursive=True)
    df = pd.read_excel(xlsx, sheet_name="survey").astype(str)
    calc = dict(zip(df["name"], df["calculation"]))
    assert calc["saved_flag"] == "number(selected(${q_flag}, '1'))"
    assert calc["uses_saved"] == "number(${saved_flag}>=1)"


# 10. an option label read while only the prefilled value is processed


def test_option_label_is_read_from_the_question_not_the_prefilled_value():
    with tempfile.TemporaryDirectory() as out:
        result = subprocess.run(
            [
                sys.executable, "tests/build.py", "-i", _path("yaml_parity_option_label_prefilled.yaml"),
                "-o", out, "-I", "YamlStrategy", "-O", "XLSFormCHTStrategy",
            ],
            cwd=REPO,
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONPATH": REPO},
        )
        assert result.returncode == 0, result.stderr[-3000:]
        assert "has no options" not in result.stdout + result.stderr
        (xlsx,) = glob.glob(os.path.join(out, "**", "*.xlsx"), recursive=True)
        df = pd.read_excel(xlsx, sheet_name="survey").astype(str)
    relevance = dict(zip(df["name"], df["relevance"]))
    assert relevance["note_breathing"] == "selected(${symptoms_Vv_2}, 'sym_breathing')"
