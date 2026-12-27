"""Capability declarations on the output strategy classes and the flattened statements generated from
them (feature/20261226-statements-from-code.md)."""

import json

import pytest

import tricc_oo.strategies  # noqa: F401  (registers the built-in strategies)
from tricc_oo.converters.capabilities import TriccCapabilityError, resolve_statement
from tricc_oo.strategies.output import statements as gen
from tricc_oo.strategies.output.capabilities import (
    CapabilityPart,
    Capabilities,
    Context,
    Feature,
    OutputOptions,
    declared_classes,
    declaring_parent,
    options_model,
    resolve_capabilities,
)
from tricc_oo.strategies.registry import OUTPUT_STRATEGIES

BUILTIN_STRATEGIES = {
    "XLSFormStrategy", "XLSFormCDSSStrategy", "XLSFormCHTStrategy", "XLSFormCHTHFStrategy", "FHIRStrategy",
    "OpenSRPStrategy", "HTMLStrategy", "OpenMRSStrategy", "DHIS2Strategy",
}


def _committed():
    return {package: data for package, (_, data) in gen._load(gen.CAPABILITIES_DIR).items()}


def _flattened():
    files = gen.flattened_files(gen.CAPABILITIES_DIR, builtin=None)
    return {
        data["id"]: data
        for data in (json.loads(c) for p, c in files.items() if p.endswith("statement.json"))
    }


def _resolved(package, statements):
    return resolve_statement(package, statements).as_dict()


# ---------------------------------------------------------------- the declarations


def test_every_builtin_strategy_declares_its_capabilities():
    declared = {resolve_capabilities(k).strategy for k in declared_classes()}
    assert declared == BUILTIN_STRATEGIES


def test_a_misspelt_feature_fails_when_declared():
    with pytest.raises(ValueError, match="unknown feature 'repat'"):
        Capabilities(key="x", description="X.", features=("repat",))
    with pytest.raises(ValueError, match="unknown context 'patients'"):
        CapabilityPart(retrieval_contexts=("patients",))
    with pytest.raises(ValueError, match="not a TriccNodeType"):
        Capabilities(key="x", description="X.", data_types=("intger",))


def test_options_must_be_an_options_model():
    with pytest.raises(TypeError, match="OutputOptions model"):
        Capabilities(key="x", description="X.", options=dict)


def test_a_child_declaration_adds_and_removes_against_its_parent():
    cdss = OUTPUT_STRATEGIES["XLSFormCDSSStrategy"]
    cht = OUTPUT_STRATEGIES["XLSFormCHTStrategy"]
    hf = OUTPUT_STRATEGIES["XLSFormCHTHFStrategy"]
    assert declaring_parent(cht) is cdss and declaring_parent(hf) is cht
    assert Context.PATIENT not in resolve_capabilities(cdss).retrieval_contexts
    assert Context.PATIENT in resolve_capabilities(cht).retrieval_contexts
    # CHT-HF changes no list: it inherits CHT's
    assert resolve_capabilities(hf).retrieval_contexts == resolve_capabilities(cht).retrieval_contexts
    assert Feature.DECISION_TABLE_CALLS in resolve_capabilities(hf).features


def test_a_plugin_declaration_extends_a_builtin_one():
    from tricc_oo.strategies.output.xlsform_cht import XLSFormCHTStrategy

    class PluginStrategy(XLSFormCHTStrategy):
        capabilities = Capabilities(
            key="acme", description="Acme forms.", package="@acme/capabilities-forms",
            remove=CapabilityPart(retrieval_contexts=(Context.HISTORY,)),
        )

    resolved = resolve_capabilities(PluginStrategy)
    assert resolved.parent is XLSFormCHTStrategy
    assert Context.HISTORY not in resolved.retrieval_contexts
    assert Context.PATIENT in resolved.retrieval_contexts
    statement = gen.flattened_statement(PluginStrategy, {"@tricc/capabilities-xlsform-cht": "1.4.2"})
    assert statement["id"] == "@acme/capabilities-forms"
    assert statement["version"] == "1.0.0"
    assert statement["extends"] == {"package": "@tricc/capabilities-xlsform-cht", "version": "^1.0.0"}
    assert "history" not in statement["retrieval_contexts"]
    assert "add" not in statement and "remove" not in statement
    # read as it is: its parent need not be loaded
    assert resolve_statement(statement["id"], {statement["id"]: statement}).retrieval_contexts == set(
        statement["retrieval_contexts"])
    package = gen.package_json(statement, "@acme/capabilities-forms")
    assert package["dependencies"] == {"@tricc/capabilities-xlsform-cht": "^1.0.0"}
    assert package["repository"]["directory"] == "capabilities/capabilities-forms"


# ---------------------------------------------------------------- the flattened statements


def test_generated_statements_say_what_the_committed_ones_say():
    """Migration step 1: the flattened statements resolve to what the committed statements resolve to."""
    committed = _committed()
    flattened = _flattened()
    assert set(flattened) == set(committed)
    for package, statement in flattened.items():
        assert _resolved(package, {package: statement}) == _resolved(package, committed), package
        assert statement["options"]["key"] == committed[package]["options"]["key"]
        assert statement["options"].get("schema") == committed[package]["options"].get("schema"), package
        for key in ("id", "version", "strategy", "description", "lang", "extends"):
            assert statement.get(key) == committed[package].get(key), (package, key)
        if "contexts" in committed[package]:  # a child statement inherits them (checked resolved above)
            assert statement["contexts"] == committed[package]["contexts"], package


def test_flattened_statements_have_no_add_or_remove():
    for package, statement in _flattened().items():
        assert "add" not in statement and "remove" not in statement, package
        for key in ("contexts", "operators", "functions", "retrieval_contexts", "populate_contexts",
                    "data_types", "features"):
            assert key in statement, (package, key)


def test_a_project_statement_with_add_and_remove_is_still_resolved_against_its_parent():
    committed = _committed()
    parent = committed["@tricc/capabilities-xlsform-cht"]
    child = {
        "id": "@acme/capabilities-forms", "version": "1.0.0", "strategy": "AcmeStrategy", "lang": "^1.0.0",
        "extends": {"package": parent["id"], "version": "^1.0.0"},
        "add": {"features": ["repeat"]}, "remove": {"retrieval_contexts": ["history"]},
    }
    statements = {**committed, child["id"]: child}
    resolved = resolve_statement(child["id"], statements)
    expected = resolve_statement(parent["id"], committed)
    assert resolved.features == expected.features | {"repeat"}
    assert resolved.retrieval_contexts == expected.retrieval_contexts - {"history"}
    assert resolved.operators == expected.operators


def test_an_unloaded_builtin_parent_is_the_code_declaration(caplog):
    """2026-12-27: a project statement's parent that the project does not load resolves to the statement this
    TRICC declares in code for that package; a version outside the range is a warning, an unknown package an
    error."""
    from tricc_oo.converters.capabilities import declared_statement

    child = {
        "id": "@acme/capabilities-forms", "version": "1.0.0", "strategy": "AcmeStrategy", "lang": "^1.0.0",
        "extends": {"package": "@tricc/capabilities-xlsform-cht", "version": "^1.0.0"},
        "add": {"features": ["repeat"]},
    }
    code = declared_statement("XLSFormCHTStrategy")
    resolved = resolve_statement(child["id"], {child["id"]: child})
    assert resolved.features == code.features | {"repeat"}
    assert resolved.operators == code.operators
    assert resolved.chain == [child["id"] + "@1.0.0", code.label]
    assert "W_CAPABILITY_EXTENDS" not in caplog.text

    resolve_statement(child["id"], {child["id"]: {**child, "extends": {**child["extends"], "version": "^9.0.0"}}})
    assert "W_CAPABILITY_EXTENDS" in caplog.text and code.version in caplog.text

    unknown = {**child, "extends": {"package": "@acme/capabilities-other", "version": "^1.0.0"}}
    with pytest.raises(TriccCapabilityError, match="E_CAPABILITY_EXTENDS.*not loaded in this project nor declared"):
        resolve_statement(child["id"], {child["id"]: unknown})


def test_a_loaded_parent_out_of_range_is_still_an_error():
    committed = _committed()
    parent = committed["@tricc/capabilities-xlsform-cht"]
    child = {
        "id": "@acme/capabilities-forms", "version": "1.0.0", "strategy": "AcmeStrategy", "lang": "^1.0.0",
        "extends": {"package": parent["id"], "version": "^9.0.0"}, "add": {},
    }
    with pytest.raises(TriccCapabilityError, match="the project has"):
        resolve_statement(child["id"], {parent["id"]: parent, child["id"]: child})


def test_the_declared_statement_is_the_published_one():
    """The runtime reads the code (2026-12-27); the generated copies are the published form of the same thing."""
    from tricc_oo.converters.capabilities import declared_statement

    committed = _committed()
    for cls in declared_classes():
        resolved = resolve_capabilities(cls)
        code = declared_statement(resolved.strategy)
        package = gen.package_id(resolved.package)
        published = resolve_statement(package, committed)
        assert code.as_dict() == published.as_dict(), package
        assert (code.id, code.version, code.lang, code.options) == (
            published.id, published.version, published.lang, published.options), package


def test_a_subclass_without_its_own_declaration_has_no_declared_statement(caplog):
    from tricc_oo.converters.capabilities import declared_statement
    from tricc_oo.strategies.registry import register_output_strategy

    saved = dict(OUTPUT_STRATEGIES)
    try:
        @register_output_strategy("TestUndeclaredStrategy")
        class _Undeclared(OUTPUT_STRATEGIES["FHIRStrategy"]):
            pass

        assert "W_OUTPUT_NO_CAPABILITIES: output strategy 'TestUndeclaredStrategy'" in caplog.text
        assert declared_statement("TestUndeclaredStrategy") is None
    finally:
        OUTPUT_STRATEGIES.clear()
        OUTPUT_STRATEGIES.update(saved)


def test_the_options_model_is_the_declared_one():
    opensrp = OUTPUT_STRATEGIES["OpenSRPStrategy"]
    assert options_model(opensrp).__name__ == "OpenSRPOptions"
    assert options_model(OUTPUT_STRATEGIES["FHIRStrategy"]) is OutputOptions


def test_every_option_a_strategy_reads_is_in_its_schema():
    """An option read by the code is a field of the options model, so it is in the generated schema."""
    for cls in declared_classes():
        model = options_model(cls)
        schema = model.own_schema() or {"properties": {}}
        own = set(model.model_fields) - set(OutputOptions.model_fields)
        assert own == set(schema["properties"]), cls.__name__


def test_the_common_options_match_the_schema():
    with open(gen.os.path.join(gen.CAPABILITIES_DIR, "statement.schema.json"), encoding="utf-8") as file:
        schema = json.load(file)
    assert OutputOptions.common_schema() == schema["$defs"]["output_options"]


def test_the_schema_enums_are_the_python_names():
    with open(gen.os.path.join(gen.CAPABILITIES_DIR, "statement.schema.json"), encoding="utf-8") as file:
        schema = json.load(file)
    assert schema["$defs"]["contexts"]["items"]["enum"] == [c.value for c in Context]
    assert schema["$defs"]["features"]["items"]["enum"] == [f.value for f in Feature]


def test_the_runner_reads_interventions_through_the_options_model():
    from types import SimpleNamespace

    from tricc_oo.runner import output_interventions

    committed = _committed()
    statements = [resolve_statement(p, committed) for p in committed]
    config = SimpleNamespace(outputs={"cht": {"interventions": ["a", "b"]}, "opensrp": {"app_id": "x"}})
    assert output_interventions(config, "XLSFormCHTStrategy", statements) == {"a", "b"}
    assert output_interventions(config, "OpenSRPStrategy", statements) is None
    config = SimpleNamespace(outputs={"cht": {"interventions": ["a", "a"]}})  # invalid: read as written
    assert output_interventions(config, "XLSFormCHTStrategy", statements) == {"a"}


def test_a_plugin_declaration_generates_its_flattened_statement(tmp_path):
    from tricc_oo.strategies.output.xlsform_cht import XLSFormCHTStrategy
    from tricc_oo.strategies.registry import register_output_strategy

    @register_output_strategy("AcmeFormsStrategy")
    class AcmeFormsStrategy(XLSFormCHTStrategy):
        capabilities = Capabilities(
            key="acme", description="Acme forms.", package="@acme/capabilities-forms",
            remove=CapabilityPart(features=(Feature.DECISION_TABLE_CALLS,)),
        )

    try:
        written = gen.write(str(tmp_path), None, [AcmeFormsStrategy])
        folder = tmp_path / "capabilities-forms"
        assert sorted(written) == [str(folder / "package.json"), str(folder / "statement.json")]
        statement = json.loads((folder / "statement.json").read_text(encoding="utf-8"))
        assert statement["strategy"] == "AcmeFormsStrategy"
        assert statement["features"] == []
        assert statement["description_key"] == "output.acme.description"
        assert gen.stale(str(tmp_path), None, [AcmeFormsStrategy]) == []
        # without the class list, another root gets no built-in statement
        assert gen.stale(str(tmp_path), None) == []
    finally:
        OUTPUT_STRATEGIES.pop("AcmeFormsStrategy", None)


def test_the_statements_carry_translation_keys():
    from tricc_oo.lang.generate import english_texts

    texts = english_texts()
    for package, statement in _flattened().items():
        assert texts[statement["description_key"]] == statement["description"], package
        for name in statement["retrieval_contexts"] + statement["populate_contexts"]:
            assert f"capability.context.{name}" in texts
        for name in statement["features"]:
            assert f"capability.feature.{name}" in texts
        for prop in (statement["options"].get("schema") or {}).get("properties", {}).values():
            assert texts[prop["description_key"]] == prop["description"]


def test_a_generated_change_without_a_version_bump_fails_the_package_check(tmp_path):
    """check-npm-packages.mjs --worktree runs on the generated files (§2 Versions)."""
    import os
    import shutil
    import subprocess

    if not shutil.which("node") or not shutil.which("npm") or not shutil.which("git"):
        pytest.skip("needs node, npm and git")
    from tricc_oo.strategies.output.xlsform_cht import XLSFormCHTStrategy
    from tricc_oo.strategies.registry import register_output_strategy

    repo = tmp_path / "repo"
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    (repo / "scripts").mkdir(parents=True)
    shutil.copy(os.path.join(root, "scripts", "check-npm-packages.mjs"), repo / "scripts")
    for folder, name in (("tricc_oo/lang", "@x/lang"), ("tests", "@x/test-data")):
        (repo / folder).mkdir(parents=True)
        (repo / folder / "package.json").write_text(
            json.dumps({"name": name, "version": "1.0.0", "files": ["VERSION"]}), encoding="utf-8")
        (repo / folder / "VERSION").write_text("1.0.0\n", encoding="utf-8")
    capabilities = repo / "capabilities"

    def run(*args, check=True):
        return subprocess.run(args, cwd=repo, capture_output=True, text=True, check=check)

    def declare(features):
        @register_output_strategy("AcmeFormsStrategy")
        class AcmeFormsStrategy(XLSFormCHTStrategy):
            capabilities = Capabilities(
                key="acme", description="Acme forms.", package="acme-forms", features=features,
            )
        return AcmeFormsStrategy

    try:
        gen.write(str(capabilities), None, [declare(())])
        run("git", "init", "-q", "-b", "main")
        run("git", "add", "-A")
        run("git", "-c", "user.name=t", "-c", "user.email=t@example.org", "commit", "-q", "-m", "base")
        run("git", "checkout", "-q", "-b", "change")
        # the declaration changes: the regenerated statement differs, its version does not
        gen.write(str(capabilities), None, [declare((Feature.REPEAT,))])
        result = run("node", "scripts/check-npm-packages.mjs", "--base", "main", "--worktree", check=False)
        assert result.returncode == 1, result.stdout + result.stderr
        assert "@tricc/capabilities-acme-forms" in result.stderr and "bump" in result.stderr
        # bumped in the statement, the generator carries it into package.json
        path = capabilities / "acme-forms" / "statement.json"
        path.write_text(path.read_text(encoding="utf-8").replace('"1.0.0"', '"1.1.0"', 1), encoding="utf-8")
        gen.write(str(capabilities), None, [declare((Feature.REPEAT,))])
        assert json.loads((capabilities / "acme-forms" / "package.json").read_text())["version"] == "1.1.0"
        run("git", "add", "-A")  # packed files must be tracked
        result = run("node", "scripts/check-npm-packages.mjs", "--base", "main", "--worktree", check=False)
        assert result.returncode == 0, result.stdout + result.stderr
        assert "1.0.0 -> 1.1.0" in result.stdout
    finally:
        OUTPUT_STRATEGIES.pop("AcmeFormsStrategy", None)


def test_a_feature_switch_follows_the_declaration():
    """The runner's build switches (decision table calls, runtime segment dispatch) read the declared
    features, inherited through ``extends``; a class with no declaration has none."""
    from tricc_oo.strategies.output.capabilities import Feature, declares_feature
    from tricc_oo.strategies.output.xlsform_cht import XLSFormCHTStrategy
    from tricc_oo.strategies.output.opensrp import OpenSRPStrategy

    assert declares_feature(XLSFormCHTStrategy, Feature.DECISION_TABLE_CALLS)
    assert not declares_feature(XLSFormCHTStrategy, Feature.RUNTIME_SEGMENT_DISPATCH)
    assert declares_feature(OpenSRPStrategy, "runtime_segment_dispatch")
    assert not declares_feature(object, Feature.DECISION_TABLE_CALLS)
    with pytest.raises(ValueError):
        declares_feature(OpenSRPStrategy, "decision_table_call")


# ---------------------------------------------------------------- the shared messages (errors.json)

#: the capability and output codes whose text is defined once in errors.json (tricc_oo and DrawTRICC)
SHARED_CODES = ("E_OUTPUT_UNSUPPORTED", "W_OUTPUT_LIMIT", "E_CAPABILITY_FILE", "E_CAPABILITY_EXTENDS",
                "W_CAPABILITY_EXTENDS", "W_CAPABILITY_LANG", "E_OUTPUT_UNKNOWN")


@pytest.mark.parametrize("code", SHARED_CODES)
def test_capability_messages_are_shared_with_cases_for_both_surfaces(code):
    from tricc_oo.converters.lang_data import load_lang_json, message_severity

    data = load_lang_json("errors.json")
    assert set(data["messages"][code]["fix"]) == {"export", "editor"}
    assert message_severity(code) == {"E": "error", "W": "warning"}[code[0]]
    assert {c["surface"] for c in data["message_cases"] if c["code"] == code} == {"export", "editor"}


def test_plugin_developer_codes_are_not_shared():
    from tricc_oo.converters.lang_data import load_lang_json

    messages = load_lang_json("errors.json")["messages"]
    assert "W_OUTPUT_NO_CAPABILITIES" not in messages and "W_OUTPUT_NO_STATEMENT" not in messages


def test_extends_messages_render_from_errors_json(caplog):
    from tricc_oo.converters.capabilities import declared_statement
    from tricc_oo.converters.lang_data import render_message

    code = declared_statement("XLSFormCHTStrategy")
    child = {
        "id": "@acme/capabilities-forms", "version": "1.0.0", "strategy": "AcmeStrategy", "lang": "^1.0.0",
        "extends": {"package": "@tricc/capabilities-xlsform-cht", "version": "^9.0.0"},
        "add": {"features": ["repeat"]},
    }
    resolve_statement(child["id"], {child["id"]: child})
    assert "W_CAPABILITY_EXTENDS: " + render_message(
        "W_CAPABILITY_EXTENDS", statement="@acme/capabilities-forms@1.0.0", parent="@tricc/capabilities-xlsform-cht",
        range="^9.0.0", declared=code.version,
    ) in caplog.text

    unknown = {**child, "extends": {"package": "@acme/capabilities-other", "version": "^1.0.0"}}
    with pytest.raises(TriccCapabilityError) as exc:
        resolve_statement(child["id"], {child["id"]: unknown})
    assert exc.value.message == render_message(
        "E_CAPABILITY_EXTENDS", statement="@acme/capabilities-forms@1.0.0", parent="@acme/capabilities-other",
        range="^1.0.0", reason="it is not loaded in this project nor declared by an output strategy of this TRICC",
    )


def test_lang_and_file_messages_render_from_errors_json(tmp_path, caplog):
    from types import SimpleNamespace

    from tricc_oo.converters.capabilities import load_project_statements
    from tricc_oo.converters.lang_data import render_message

    entry = SimpleNamespace(file="capabilities/missing.json", sha256=None, package="@acme/x", version="1.0.0",
                            active=True)
    with pytest.raises(TriccCapabilityError) as exc:
        load_project_statements(str(tmp_path), [entry])
    assert exc.value.code == "E_CAPABILITY_FILE"
    assert exc.value.message == render_message(
        "E_CAPABILITY_FILE", file=str(tmp_path / "capabilities" / "missing.json"), reason="file not found")

    statement = {
        "id": "@acme/x", "version": "1.0.0", "strategy": "AcmeStrategy", "lang": "^99.0.0",
        "contexts": ["form"], "operators": {}, "functions": [], "retrieval_contexts": [], "populate_contexts": [],
        "data_types": [], "features": [],
    }
    (tmp_path / "capabilities").mkdir()
    (tmp_path / "capabilities" / "x.json").write_text(json.dumps(statement))
    entry.file = "capabilities/x.json"
    load_project_statements(str(tmp_path), [entry], lang="1.8.0")
    assert "W_CAPABILITY_LANG: " + render_message(
        "W_CAPABILITY_LANG", statement="@acme/x@1.0.0", range="^99.0.0", lang="1.8.0") in caplog.text
