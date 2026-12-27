"""Output implementations registered by decorator and the statement parts generated from them
(feature/20261226-function-registry.md §2, §3)."""

import json
import os
import shutil
import subprocess
import sys
import warnings

import pytest

import tricc_oo.strategies  # noqa: F401  (registers the built-in strategies)
from tricc_oo.models.base import TriccOperator
from tricc_oo.strategies.output import statements
from tricc_oo.strategies.output.base_output_strategy import BaseOutPutStrategy
from tricc_oo.strategies.output.capabilities import declared_classes
from tricc_oo.strategies.output.registry import (
    implementation,
    implementations,
    implements,
    not_implemented,
    operator_docs,
    supported_operators,
)
from tricc_oo.strategies.registry import OUTPUT_STRATEGIES, register_output_strategy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _Parent(BaseOutPutStrategy):
    @implements(TriccOperator.AGE_MONTH, doc="parent text")
    def write_age(self, refs, original_references=None):
        return "parent"

    @implements(TriccOperator.AND)
    def tricc_operation_and(self, refs, original_references=None):
        return " and ".join(refs)


class _Child(_Parent):
    @implements(TriccOperator.AGE_MONTH, doc="child text")
    def write_age_differently(self, refs, original_references=None):
        return "child"


class _Refuses(_Parent):
    @not_implemented(TriccOperator.AND)
    def tricc_operation_and(self, refs, original_references=None):
        raise NotImplementedError("no and here")


class _Inherits(_Parent):
    pass


def _bare(cls):
    """An instance without ``__init__``; the abstract methods stubbed (the writers only format text)."""
    abstract = getattr(cls, "__abstractmethods__", ())
    if abstract:
        cls = type(f"{cls.__name__}Probe", (cls,), {name: (lambda *a, **k: None) for name in abstract})
    return cls.__new__(cls)


# ---------------------------------------------------------------- MRO


def test_an_inherited_operator_keeps_its_doc():
    found = implementation(_Inherits, TriccOperator.AGE_MONTH)
    assert found.owner is _Parent and found.doc == "parent text"
    assert _bare(_Inherits).operator_method(TriccOperator.AGE_MONTH)([]) == "parent"


def test_a_subclass_registration_replaces_method_and_doc():
    found = implementation(_Child, TriccOperator.AGE_MONTH)
    assert found.owner is _Child and found.doc == "child text" and found.method == "write_age_differently"
    assert _bare(_Child).operator_method(TriccOperator.AGE_MONTH)([]) == "child"
    assert operator_docs(_Child) == {TriccOperator.AGE_MONTH: "child text"}


def test_not_implemented_takes_an_inherited_operator_away():
    assert TriccOperator.AND not in supported_operators(_Refuses)
    assert TriccOperator.AND in supported_operators(_Parent)
    with pytest.raises(NotImplementedError, match="no and here"):
        _bare(_Refuses).operator_method(TriccOperator.AND)(["a", "b"])


def test_unregistered_operator_has_no_writer():
    assert _bare(_Parent).operator_method(TriccOperator.OR) is None


def test_the_naming_convention_still_counts_with_a_warning():
    class _Old(BaseOutPutStrategy):
        def tricc_operation_or(self, refs, original_references=None):
            return " or ".join(refs)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        found = implementation(_Old, TriccOperator.OR)
    assert found is not None and not found.declared and found.doc is None
    assert any(issubclass(w.category, DeprecationWarning) and "@implements" in str(w.message) for w in caught)


def test_one_operator_registered_twice_in_a_class_fails():
    class _Twice(BaseOutPutStrategy):
        @implements(TriccOperator.OR)
        def a(self, refs, original_references=None):
            return ""

        @implements(TriccOperator.OR)
        def b(self, refs, original_references=None):
            return ""

    with pytest.raises(TypeError, match="OR"):
        implementations(_Twice)


def test_contexts_are_separate():
    fhir = OUTPUT_STRATEGIES["FHIRStrategy"]
    assert implementation(fhir, TriccOperator.AGE_MONTH, "library").supported
    assert not implementation(fhir, TriccOperator.AGE_MONTH, "inline").supported
    assert supported_operators(fhir)[TriccOperator.AND] == ["inline", "library"]


@pytest.mark.parametrize("name", sorted(OUTPUT_STRATEGIES))
def test_built_in_writers_are_all_declared(name):
    cls = OUTPUT_STRATEGIES[name]
    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecationWarning)
        assert all(found.declared for found in implementations(cls).values())


# ---------------------------------------------------------------- generated statements


def test_generated_statements_are_the_committed_files():
    assert statements.stale() == []


@pytest.fixture
def capabilities_copy(tmp_path):
    shutil.copytree(statements.CAPABILITIES_DIR, tmp_path / "capabilities")
    return tmp_path / "capabilities"


def test_drift_check_fails_on_a_stale_statement(capabilities_copy):
    path = capabilities_copy / "xlsform" / "statement.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["functions"].remove("Abs")
    path.write_text(statements.dump_statement(data), encoding="utf-8")
    # a root other than the repository's names the strategies it holds (statements-from-code §2)
    classes = declared_classes()
    assert statements.stale(str(capabilities_copy), None, classes) == [str(path)]
    assert statements.write(str(capabilities_copy), None, classes) == [str(path)]
    assert "Abs" in json.loads(path.read_text(encoding="utf-8"))["functions"]


def test_gen_capabilities_script_check_passes_on_the_repository():
    result = subprocess.run(
        [sys.executable, os.path.join(ROOT, "scripts", "gen-capabilities.py"), "--check"], capture_output=True,
        text=True, cwd=ROOT,
    )
    assert result.returncode == 0, result.stderr[-2000:]


def test_a_plugin_strategy_generates_its_statement(tmp_path):
    from tricc_oo.strategies.output.capabilities import Capabilities, CapabilityPart

    fhir = OUTPUT_STRATEGIES["FHIRStrategy"]

    @register_output_strategy("TestPluginStrategy")
    class _Plugin(fhir):
        capabilities = Capabilities(
            key="plugin", description="A plugin output.", package="@acme/capabilities-plugin",
            add=CapabilityPart(features=("repeat",)),
        )

        @implements(TriccOperator.MATCHES)
        def tricc_operation_matches(self, refs, original_references=None):
            return f"Matches({refs[0]}, {refs[1]})"

        @not_implemented(TriccOperator.POWER)
        def tricc_operation_power(self, refs, original_references=None):
            raise NotImplementedError("no power")

    try:
        path = tmp_path / "capabilities-plugin" / "statement.json"
        assert str(path) in statements.write(str(tmp_path), None, [_Plugin])
        written = json.loads(path.read_text(encoding="utf-8"))
        assert "add" not in written and "remove" not in written  # flattened (statements-from-code §2)
        assert written["extends"] == {"package": "@tricc/capabilities-fhir", "version": "^1.0.0"}
        assert "MATCHES" in written["operators"] and "Matches" in written["functions"]
        assert "library" not in written["operators"].get("POWER", [])
        assert "repeat" in written["features"]
        assert statements.stale(str(tmp_path), None, [_Plugin]) == []
    finally:
        OUTPUT_STRATEGIES.pop("TestPluginStrategy", None)
        OUTPUT_STRATEGIES.pop("_Plugin", None)


def test_a_hand_written_statement_is_not_generated(tmp_path):
    """2026-12-27: statements come from code; a statement under the root no strategy declares is an error, not
    #209's generated ``add`` / ``remove``."""
    folder = tmp_path / "plugin"
    folder.mkdir()
    skeleton = {
        "$schema": "../statement.schema.json", "id": "@acme/capabilities-plugin", "version": "0.1.0",
        "strategy": "FHIRStrategy", "lang": "^1.0.0",
        "extends": {"package": "@tricc/capabilities-fhir", "version": "^1.0.0"}, "add": {}, "remove": {},
    }
    (folder / "statement.json").write_text(json.dumps(skeleton), encoding="utf-8")
    assert statements.undeclared_statements(str(tmp_path)) == [str(folder / "statement.json")]
    with pytest.raises(ValueError, match="no output strategy declares"):
        statements.stale(str(tmp_path), None)
    result = subprocess.run(
        [sys.executable, os.path.join(ROOT, "scripts", "gen-capabilities.py"), "--check", "--root", str(tmp_path),
         "--no-builtin-copies"], capture_output=True, text=True, cwd=ROOT,
    )
    assert result.returncode == 1 and "no output strategy declares" in result.stderr


def test_gen_capabilities_refuses_a_plugin_strategy_without_capabilities(tmp_path):
    (tmp_path / "undeclared_plugin.py").write_text(
        "from tricc_oo.strategies.output.base_output_strategy import BaseOutPutStrategy\n"
        "from tricc_oo.strategies.registry import register_output_strategy\n\n\n"
        "@register_output_strategy('UndeclaredPluginStrategy')\n"
        "class UndeclaredPluginStrategy(BaseOutPutStrategy):\n"
        "    pass\n",
        encoding="utf-8",
    )
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(tmp_path), ROOT, os.environ.get("PYTHONPATH", "")])}
    result = subprocess.run(
        [sys.executable, os.path.join(ROOT, "scripts", "gen-capabilities.py"), "--import", "undeclared_plugin",
         "--root", str(tmp_path / "capabilities"), "--no-builtin-copies"],
        capture_output=True, text=True, cwd=ROOT, env=env,
    )
    assert result.returncode == 1
    assert "W_OUTPUT_NO_CAPABILITIES: output strategy 'UndeclaredPluginStrategy'" in result.stderr


# ---------------------------------------------------------------- docs (§4)


def _statement(package, strategy, key, extends=None):
    data = {"id": package, "version": "1.0.0", "strategy": strategy, "lang": "^1.0.0", "options": {"key": key}}
    if extends:
        data["extends"] = {"package": extends, "version": "^1.0.0"}
    return data


def test_identical_texts_share_the_first_outputs_key():
    fhir = OUTPUT_STRATEGIES["FHIRStrategy"]

    @register_output_strategy("TestSameTextStrategy")
    class _Same(fhir):
        pass

    @register_output_strategy("TestOtherTextStrategy")
    class _Other(fhir):
        @implements(TriccOperator.AGE_MONTH, doc="another text")
        def tricc_operation_age_month(self, refs, original_references=None):
            return "x"

    try:
        loaded = {
            "@x/capabilities-fhir": _statement("@x/capabilities-fhir", "FHIRStrategy", "fhir"),
            "@x/capabilities-same": _statement("@x/capabilities-same", "TestSameTextStrategy", "same",
                                               "@x/capabilities-fhir"),
            "@x/capabilities-other": _statement("@x/capabilities-other", "TestOtherTextStrategy", "other",
                                                "@x/capabilities-fhir"),
        }
        docs, texts = statements.function_docs(loaded)
        fhir_ages = next(e for e in docs["@x/capabilities-fhir"] if "AgeInDays" in e["functions"])
        # one text for three functions: one entry, the key of its first function and of the first output
        assert fhir_ages == {"key": "cql_function.AgeInDays.docs.fhir",
                             "functions": ["AgeInDays", "AgeInMonths", "AgeInYears"]}
        assert docs["@x/capabilities-same"] == docs["@x/capabilities-fhir"]
        other = docs["@x/capabilities-other"]
        assert {"key": "cql_function.AgeInMonths.docs.other", "functions": ["AgeInMonths"]} in other
        assert {"key": "cql_function.AgeInDays.docs.fhir", "functions": ["AgeInDays", "AgeInYears"]} in other
        assert texts["cql_function.AgeInMonths.docs.other"] == "another text"
        assert len(set(texts.values())) == len(texts)  # one key per distinct text
    finally:
        OUTPUT_STRATEGIES.pop("TestSameTextStrategy", None)
        OUTPUT_STRATEGIES.pop("TestOtherTextStrategy", None)


def test_every_doc_key_has_its_english_text():
    from tricc_oo.converters.lang import load_lang_json
    from tricc_oo.lang.functions import FUNCTIONS

    english = load_lang_json("texts/en.json")
    for name, (folder, data) in statements._load(statements.CAPABILITIES_DIR).items():
        for entry in data.get("function_docs", []):
            assert english[entry["key"]], entry["key"]
            assert set(entry["functions"]) <= set(data.get("functions") or FUNCTIONS)
    assert english["cql_function.AgeInDays.docs.cht"].startswith("From the patient's date of birth that the CHT")
    assert english["cql_function.HasCapability.docs"]


def test_a_refused_operator_has_no_output_text():
    cht_hf = OUTPUT_STRATEGIES["XLSFormCHTHFStrategy"]
    assert "AgeInDays" not in statements.output_texts(cht_hf)
    assert "AgeInDays" in statements.output_texts(OUTPUT_STRATEGIES["XLSFormCHTStrategy"])
