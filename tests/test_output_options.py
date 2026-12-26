"""Output options in the capability statement, and the interventions an output covers.

feature/20261217-output-options.md (SwissTPH/tricc#197): a statement's ``options`` describe the
``tricc.yaml`` ``outputs.<key>`` block its strategy reads; the common ``interventions`` option
(``$defs.output_options``) is merged in. ``check_output_options`` checks the blocks at load
(``E_OUTPUT_OPTIONS``, ``I_OUTPUT_OPTIONS_UNUSED``); an explicit ``output_strategies: []`` is
``E_OUTPUT_NONE``; the runner skips the interventions an output leaves out.

    python -m pytest tests/test_output_options.py -v
"""

from __future__ import annotations

import json
import logging
import os
import shutil

import pytest
import yaml

from tricc_oo.converters.capabilities import (
    SCHEMA_FILE,
    TriccCapabilityError,
    check_output_options,
    output_key,
    output_options_schema,
    report_issues,
    resolve_statement,
    sha256_of,
    validate_statement,
)
from tricc_oo.converters.project_config import TriccOutputNoneError, resolve_output_strategies
from tricc_oo.models.project_config import TriccProjectConfig
from tricc_oo.runner import run_project_build

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CAPABILITIES = os.path.join(ROOT, "capabilities")
FIXTURE = os.path.join(ROOT, "tests", "data", "projects", "capabilities")
VECTORS = os.path.join(ROOT, "tests", "data", "output_options_vectors.json")


def _load_statements():
    found = {}
    for folder in sorted(os.listdir(CAPABILITIES)):
        path = os.path.join(CAPABILITIES, folder, "statement.json")
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as file:
                found[folder] = json.load(file)
    return found


FOLDERS = _load_statements()
STATEMENTS = {s["id"]: s for s in FOLDERS.values()}

#: feature/20261217-output-options.md §1.3
KEYS = {
    "xlsform": "xlsform", "xlsform-cdss": "cdss", "xlsform-cht": "cht", "xlsform-cht-hf": "cht_hf", "fhir": "fhir",
    "opensrp": "opensrp", "html": "html", "dhis2": "dhis2", "openmrs": "openmrs",
}


def _resolved(*folders):
    return [resolve_statement(FOLDERS[f]["id"], STATEMENTS) for f in folders]


def _codes(issues):
    return [i.code for i in issues]


# ---------------------------------------------------------------- the statements and the schema


@pytest.mark.parametrize("folder", sorted(FOLDERS))
def test_the_schema_accepts_every_statement(folder):
    validate_statement(FOLDERS[folder], folder)


@pytest.mark.parametrize("folder", sorted(KEYS))
def test_every_tricc_statement_has_its_key(folder):
    assert FOLDERS[folder]["options"]["key"] == KEYS[folder]
    assert resolve_statement(FOLDERS[folder]["id"], STATEMENTS).options["key"] == KEYS[folder]


def test_a_key_is_lowercase_letters_digits_and_underscore():
    statement = dict(STATEMENTS["@tricc/capabilities-fhir"], options={"key": "FHIR-x"})
    with pytest.raises(TriccCapabilityError) as exc:
        validate_statement(statement)
    assert exc.value.code == "E_CAPABILITY_FILE"


PARENT = {
    "id": "@x/parent", "version": "1.0.0", "strategy": "X", "lang": "^1.0.0", "contexts": ["form"],
    "operators": {}, "functions": [],
    "options": {"key": "parent", "schema": {"type": "object", "properties": {"a": {"type": "string"}}}},
}


def _child(**extra):
    return {
        "id": "@x/child", "version": "1.0.0", "strategy": "Y", "lang": "^1.0.0",
        "extends": {"package": "@x/parent", "version": "^1.0.0"}, **extra,
    }


def test_options_are_replaced_through_extends():
    child = _child(options={"key": "child"})
    validate_statement(child)
    resolved = resolve_statement("@x/child", {"@x/parent": PARENT, "@x/child": child})
    assert resolved.options == {"key": "child"}  # as a whole: the parent's ``a`` is gone
    assert "a" not in output_options_schema(resolved.options)["properties"]


def test_a_child_without_options_has_its_parents():
    resolved = resolve_statement("@x/child", {"@x/parent": PARENT, "@x/child": _child()})
    assert resolved.options["key"] == "parent"


def test_the_common_options_are_merged_in():
    with open(SCHEMA_FILE, encoding="utf-8") as file:
        common = json.load(file)["$defs"]["output_options"]["properties"]
    assert set(common) == {"interventions"}
    opensrp = output_options_schema(_resolved("opensrp")[0].options)
    assert set(opensrp["properties"]) == {"app_id", "interventions"}
    assert opensrp["properties"]["interventions"] == common["interventions"]
    assert output_options_schema({"key": "fhir"}) == {"type": "object", "properties": common}


def test_output_key_comes_from_the_statement():
    statements = _resolved("xlsform-cht", "xlsform-cht-hf")
    assert output_key("XLSFormCHTStrategy", statements) == "cht"
    assert output_key("XLSFormCHTHFStrategy", statements) == "cht_hf"
    assert output_key("FHIRStrategy", statements) is None


# ---------------------------------------------------------------- the check


def test_a_bad_app_id_fails_and_a_list_passes():
    statements = _resolved("opensrp")
    issues = check_output_options({"opensrp": {"app_id": "bad id"}}, ["OpenSRPStrategy"], statements)
    assert _codes(issues) == ["E_OUTPUT_OPTIONS"]
    assert issues[0].message.startswith("outputs.opensrp.app_id: 'bad id' is not valid")
    assert f"@tricc/capabilities-opensrp@{FOLDERS['opensrp']['version']}" in issues[0].message
    assert check_output_options({"opensrp": {"app_id": ["bkm", "cdss"]}}, ["OpenSRPStrategy"], statements) == []


def test_an_unknown_intervention_fails():
    issues = check_output_options(
        {"cht": {"interventions": ["community", "nope"]}}, ["XLSFormCHTStrategy"], _resolved("xlsform-cht"),
        ["community", "facility"],
    )
    assert [str(i) for i in issues] == [
        "E_OUTPUT_OPTIONS: outputs.cht.interventions[1]: 'nope' is not an intervention of the project "
        "(community, facility). Correct it in tricc.yaml: XLSFormCHTStrategy reads outputs.cht, whose options its "
        f"capability statement @tricc/capabilities-xlsform-cht@{FOLDERS['xlsform-cht']['version']} describes."
    ]


def test_interventions_in_a_project_without_interventions_fails():
    issues = check_output_options({"fhir": {"interventions": ["a"]}}, ["FHIRStrategy"], _resolved("fhir"), [])
    assert _codes(issues) == ["E_OUTPUT_OPTIONS"]
    assert "outputs.fhir.interventions: the project has no interventions." in issues[0].message


def test_an_unused_block_gives_the_info():
    issues = check_output_options(
        {"cht": {}, "opensrp": {"app_id": "bkm"}}, ["XLSFormCHTStrategy"], _resolved("xlsform-cht")
    )
    assert [str(i) for i in issues] == [
        "I_OUTPUT_OPTIONS_UNUSED: outputs.opensrp is not read: no output being built has the key 'opensrp' "
        "(outputs: XLSFormCHTStrategy). Remove the block from tricc.yaml, or add its output to output_strategies."
    ]


def test_no_unused_info_when_an_output_built_has_no_statement():
    # OpenSRPStrategy is built unchecked (W_OUTPUT_NO_STATEMENT): it may read outputs.opensrp
    issues = check_output_options(
        {"opensrp": {"app_id": "bkm"}}, ["XLSFormCHTStrategy", "OpenSRPStrategy"], _resolved("xlsform-cht")
    )
    assert issues == []


def test_an_output_without_statement_is_not_checked():
    assert check_output_options({"opensrp": {"app_id": "bad id"}}, ["OpenSRPStrategy"], []) == []


def test_an_inactive_or_unbuilt_statement_is_not_checked():
    issues = check_output_options({"opensrp": {"app_id": "bad id"}}, ["FHIRStrategy"], _resolved("fhir", "opensrp"))
    assert _codes(issues) == ["I_OUTPUT_OPTIONS_UNUSED"]


def test_report_raises_e_output_options_and_logs_the_info(caplog):
    caplog.set_level(logging.INFO, logger="default")
    issues = check_output_options(
        {"opensrp": {"app_id": "bad id"}, "cht": {}}, ["OpenSRPStrategy"], _resolved("opensrp")
    )
    with pytest.raises(TriccCapabilityError) as exc:
        report_issues(issues, code="E_OUTPUT_OPTIONS")
    assert exc.value.code == "E_OUTPUT_OPTIONS"
    levels = {r.getMessage().split(":")[0]: r.levelno for r in caplog.records}
    assert levels == {"E_OUTPUT_OPTIONS": logging.ERROR, "I_OUTPUT_OPTIONS_UNUSED": logging.INFO}


with open(VECTORS, encoding="utf-8") as _file:
    VECTOR_CASES = json.load(_file)["vectors"]


@pytest.mark.parametrize("vector", VECTOR_CASES, ids=[v["name"] for v in VECTOR_CASES])
def test_shared_vectors(vector):
    statements = [resolve_statement(i, STATEMENTS) for i in vector["statements"]]
    issues = check_output_options(
        vector["outputs"], [s.strategy for s in statements], statements, vector["interventions"]
    )
    assert sorted(set(_codes(issues))) == vector["expected"]


def test_the_vectors_ship_in_test_data():
    with open(os.path.join(ROOT, "tests", "package.json"), encoding="utf-8") as file:
        assert "data/output_options_vectors.json" in json.load(file)["files"]


# ---------------------------------------------------------------- E_OUTPUT_NONE


def test_an_explicit_empty_list_is_e_output_none():
    config = TriccProjectConfig.model_validate({"output_strategies": []})
    with pytest.raises(TriccOutputNoneError) as exc:
        resolve_output_strategies(None, config)
    assert str(exc.value).startswith("E_OUTPUT_NONE: No output chosen")
    assert resolve_output_strategies("FHIRStrategy", config) == ["FHIRStrategy"]


def test_an_absent_key_builds_the_default():
    assert resolve_output_strategies(None, TriccProjectConfig.model_validate({})) == ["XLSFormCHTStrategy"]


# ---------------------------------------------------------------- the runner


def _project(tmp_path, built, outputs=None, interventions=("check",), active=None):
    """A copy of the capabilities fixture with the repository statements (with ``options``) of the
    ``built`` folders and their parents, active for the strategies built, and ``interventions``
    (all reading the fixture's activity)."""
    folder = tmp_path / "project"
    shutil.copytree(FIXTURE, folder)
    path = folder / "tricc.yaml"
    data = yaml.safe_load(path.read_text())
    entries, needed = [], []
    for name in built:
        statement = FOLDERS[name]
        while statement is not None:
            if statement["id"] not in [s["id"] for s in needed]:
                needed.append(statement)
            parent = statement.get("extends")
            statement = STATEMENTS[parent["package"]] if parent else None
    strategies = [FOLDERS[name]["strategy"] for name in built]
    for statement in needed:
        rel = f"capabilities/{statement['id']}@{statement['version']}.json"
        target = folder / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(os.path.join(CAPABILITIES, statement["id"].split("capabilities-", 1)[1], "statement.json"), target)
        entries.append({
            "package": statement["id"], "version": statement["version"], "source": "file", "file": rel,
            "sha256": sha256_of(str(target)),
            "active": statement["strategy"] in strategies if active is None else statement["id"] in active,
        })
    data["capabilities"] = entries
    data["output_strategies"] = strategies
    template = data["interventions"][0]
    data["interventions"] = [dict(template, id=i, name=i, title=i.title()) for i in interventions]
    if outputs is not None:
        data["outputs"] = outputs
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    return str(folder)


def _build(folder, tmp_path, caplog, output=None, level=logging.INFO):
    caplog.set_level(level, logger="default")
    return run_project_build(folder, str(tmp_path / "out"), cli_output_strategy=output)


def _logged(caplog, prefix):
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith(prefix)]


def test_runner_stops_on_e_output_options(tmp_path, caplog):
    folder = _project(tmp_path, ["xlsform-cht"], outputs={"cht": {"interventions": ["nope"]}})
    assert _build(folder, tmp_path, caplog) == 1
    assert _logged(caplog, "E_OUTPUT_OPTIONS: outputs.cht.interventions[0]: 'nope'")
    assert not os.path.exists(tmp_path / "out")


def test_runner_logs_the_unused_block_and_builds(tmp_path, caplog):
    folder = _project(tmp_path, ["xlsform-cht"], outputs={"opensrp": {"app_id": "bkm"}})
    assert _build(folder, tmp_path, caplog) == 0
    assert len(_logged(caplog, "I_OUTPUT_OPTIONS_UNUSED: outputs.opensrp is not read")) == 1


def test_runner_app_id_option_is_checked_after_cli_app_id(tmp_path, caplog):
    folder = _project(tmp_path, ["opensrp"], outputs={"opensrp": {"app_id": "bkm"}})
    caplog.set_level(logging.INFO, logger="default")
    code = run_project_build(folder, str(tmp_path / "out"), cli_app_ids=["bad id"])
    assert code == 1
    assert _logged(caplog, "E_OUTPUT_OPTIONS: outputs.opensrp.app_id: ['bad id'] is not valid")


def test_runner_explicit_empty_output_strategies(tmp_path, caplog):
    folder = _project(tmp_path, [])
    assert yaml.safe_load(open(os.path.join(folder, "tricc.yaml")))["output_strategies"] == []
    assert _build(folder, tmp_path, caplog) == 1
    assert [r.levelno for r in caplog.records if "E_OUTPUT_NONE" in r.getMessage()] == [logging.CRITICAL]


# ---------------------------------------------------------------- phase 2: interventions per output


def test_each_output_builds_only_its_interventions(tmp_path, caplog):
    folder = _project(
        tmp_path, ["xlsform-cht", "xlsform-cht-hf"], interventions=("community", "facility"),
        outputs={"cht": {"interventions": ["community"]}, "cht_hf": {"interventions": ["facility"]}},
    )
    assert _build(folder, tmp_path, caplog) == 0
    assert _logged(caplog, "XLSFormCHTStrategy: skips") == [
        "XLSFormCHTStrategy: skips facility (outputs.cht.interventions)"
    ]
    assert _logged(caplog, "XLSFormCHTHFStrategy: skips") == [
        "XLSFormCHTHFStrategy: skips community (outputs.cht_hf.interventions)"
    ]
    out = tmp_path / "out"
    assert sorted(p for p in os.listdir(out) if not p.startswith(".")) == ["XLSFormCHTHFStrategy", "XLSFormCHTStrategy"]
    assert os.listdir(out / "XLSFormCHTStrategy") == ["community"]
    assert os.listdir(out / "XLSFormCHTHFStrategy") == ["facility"]


def test_without_the_option_every_intervention_is_built(tmp_path, caplog):
    folder = _project(
        tmp_path, ["xlsform-cht", "xlsform-cht-hf"], interventions=("community", "facility"),
        outputs={"cht": {"interventions": ["community", "facility"]}},
    )
    assert _build(folder, tmp_path, caplog) == 0
    assert not _logged(caplog, "XLSFormCHTStrategy: skips") and not _logged(caplog, "XLSFormCHTHFStrategy: skips")
    out = tmp_path / "out"
    assert sorted(os.listdir(out / "XLSFormCHTStrategy")) == ["community", "facility"]
    assert sorted(os.listdir(out / "XLSFormCHTHFStrategy")) == ["community", "facility"]


def test_a_strategy_without_statement_builds_every_intervention(tmp_path, caplog):
    # the cht_hf statement is loaded but not active: XLSFormCHTHFStrategy has no key
    folder = _project(
        tmp_path, ["xlsform-cht", "xlsform-cht-hf"], interventions=("community", "facility"),
        outputs={"cht": {"interventions": ["community"]}, "cht_hf": {"interventions": ["facility"]}},
        active={"@tricc/capabilities-xlsform-cht"},
    )
    assert _build(folder, tmp_path, caplog) == 0
    assert _logged(caplog, "XLSFormCHTStrategy: skips") == [
        "XLSFormCHTStrategy: skips facility (outputs.cht.interventions)"
    ]
    assert not _logged(caplog, "XLSFormCHTHFStrategy: skips")
    assert sorted(os.listdir(tmp_path / "out" / "XLSFormCHTHFStrategy")) == ["community", "facility"]


def test_the_capability_check_runs_for_an_intervention_only_another_output_builds(tmp_path):
    from tricc_oo import runner

    folder = _project(
        tmp_path, ["xlsform-cht", "xlsform-cht-hf"], interventions=("community", "facility"),
        outputs={"cht": {"interventions": ["community"]}, "cht_hf": {"interventions": ["facility"]}},
    )
    calls = []
    original = runner.run_grouped_export

    def spy(groups, out_dir, strategy, config, intervention, **kwargs):
        calls.append((strategy, intervention.id, bool(kwargs.get("capability_statements"))))
        return original(groups, out_dir, strategy, config, intervention, **kwargs)

    runner.run_grouped_export = spy
    try:
        assert run_project_build(folder, str(tmp_path / "out")) == 0
    finally:
        runner.run_grouped_export = original
    assert calls == [("XLSFormCHTStrategy", "community", True), ("XLSFormCHTHFStrategy", "facility", True)]


def test_a_follow_up_whose_parent_this_output_skips_is_not_linked(caplog):
    from tricc_oo.runner import _link_follow_ups

    config = TriccProjectConfig.model_validate({"interventions": [
        {"id": "parent", "title": "P", "activity": ["p/*"]},
        {"id": "child", "title": "C", "activity": ["c/*"],
         "start": {"on": "event", "intervention": "parent", "due": "3 d"}},
    ]})
    caplog.set_level(logging.WARNING, logger="default")
    _link_follow_ups(config, {"child": object()}, {"parent"}, "FHIRStrategy")
    assert "FHIRStrategy: follow-up 'child' is built without its parent 'parent'" in caplog.text
    with pytest.raises(ValueError, match="parent 'parent' was not built"):
        _link_follow_ups(config, {"child": object()}, set(), "FHIRStrategy")
