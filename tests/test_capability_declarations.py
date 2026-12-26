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
    with pytest.raises(TriccCapabilityError, match="not loaded"):
        resolve_statement(child["id"], {child["id"]: child})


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
