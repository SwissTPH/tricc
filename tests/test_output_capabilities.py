"""Output capability statements against the writers (feature/20261125-output-capabilities.md §1, §4).

The operators and functions of each resolved statement (after ``extends``) are the ones the
strategy registers (``@implements``, feature/20261226-function-registry.md §2), and each registered
writer is fed to the strategy: a writer registered as implementing must write, one registered as
refusing (``@not_implemented``) must raise. The retrieval contexts are probed the same way.
"""

import json
import os

import pytest

from tricc_oo.converters.capabilities import (
    SCHEMA_FILE,
    TriccCapabilityError,
    resolve_statement,
    satisfies,
    validate_statement,
)
from tricc_oo.converters.lang import lang_version
from tricc_oo.lang.functions import FUNCTIONS
from tricc_oo.models.base import TriccNodeType, TriccStatic
from tricc_oo.strategies.output.capabilities import declares_feature
from tricc_oo.strategies.output.registry import implementations
from tricc_oo.strategies.output.statements import strategy_functions, strategy_operators

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKAGES = os.path.join(ROOT, "capabilities")


def _load_packages():
    statements, packages = {}, {}
    for name in sorted(os.listdir(PACKAGES)):
        folder = os.path.join(PACKAGES, name)
        if not os.path.isdir(folder):
            continue
        with open(os.path.join(folder, "statement.json"), encoding="utf-8") as file:
            statement = json.load(file)
        with open(os.path.join(folder, "package.json"), encoding="utf-8") as file:
            packages[statement["id"]] = json.load(file)
        statements[statement["id"]] = statement
    return statements, packages


STATEMENTS, PACKAGE_JSON = _load_packages()


def _strategy_class(name):
    import tricc_oo.strategies  # noqa: F401  (registers the built-in strategies)
    from tricc_oo.strategies.registry import get_output_strategy

    return get_output_strategy(name)


def _bare_instance(cls):
    """An instance without ``__init__`` (no project): the writer methods only format text."""
    abstract = getattr(cls, "__abstractmethods__", ())
    if abstract:
        cls = type(f"{cls.__name__}Probe", (cls,), {name: (lambda *a, **k: None) for name in abstract})
    return cls.__new__(cls)


def _call(method, n):
    """Call a ``tricc_operation_<operator>`` handler the way the writer does: ``(refs, originals)``."""
    refs = [f"x{i}" for i in range(n)]
    return method(refs, [TriccStatic(f"x{i}") for i in range(n)])


def writer_writes(cls, method_name):
    """Whether the writer method writes: a ``NotImplementedError`` is a rejection; a method that needs a
    real graph to finish still writes the operator."""
    method = getattr(_bare_instance(cls), method_name)
    for n in (2, 3, 1, 4):
        try:
            _call(method, n)
            return True
        except NotImplementedError:
            return False
        except (Exception, SystemExit):
            continue
    return True


def helper_functions():
    """Functions the FHIR Helper library defines (the stored-data functions it writes)."""
    import inspect
    import re

    from tricc_oo.converters.fhir import populate_helper, repeat_helper

    source = inspect.getsource(repeat_helper) + inspect.getsource(populate_helper)
    return set(re.findall(r"define function \"?(\w+)", source))


def writer_retrieval_contexts(cls):
    from tricc_oo.converters.retrieval import (
        CQL_LANGUAGE,
        DEFAULT_FUNCTION,
        RETRIEVAL_CONTEXTS,
        XLSFORM_LANGUAGE,
        Retrieval,
    )

    instance = _bare_instance(cls)
    supported = set()
    for context in RETRIEVAL_CONTEXTS:
        retrieval = Retrieval(
            code="#probe", context=context, function=DEFAULT_FUNCTION.get(context), reads_code="probe",
            expressions={CQL_LANGUAGE: '"probe"', XLSFORM_LANGUAGE: "${probe}"},
        )
        try:
            instance.retrieval_expression(retrieval)
            supported.add(context)
        except Exception:
            pass
    return supported


def writer_populate_contexts(cls):
    """CHT reads prefilled values from the contact summary, FHIR from the Helper library."""
    from tricc_oo.converters.fhir.populate_helper import ALLOWED_CONTEXTS

    return set(ALLOWED_CONTEXTS) if hasattr(cls, "get_cht_input") or hasattr(cls, "_populate_reference") else set()


def resolved(statement_id):
    return resolve_statement(statement_id, STATEMENTS)


IDS = sorted(STATEMENTS)


# ---------------------------------------------------------------- packages


@pytest.mark.parametrize("statement_id", IDS)
def test_statement_matches_the_schema(statement_id):
    validate_statement(STATEMENTS[statement_id], statement_id)


@pytest.mark.parametrize("statement_id", IDS)
def test_package_json(statement_id):
    statement, package = STATEMENTS[statement_id], PACKAGE_JSON[statement_id]
    assert package["name"] == statement["id"] and package["version"] == statement["version"]
    parent = statement.get("extends")
    if parent:
        assert package["dependencies"][parent["package"]] == parent["version"]
        assert satisfies(STATEMENTS[parent["package"]]["version"], parent["version"])
    assert os.path.isfile(os.path.join(PACKAGES, statement_id.split("capabilities-")[1], "CHANGELOG.md"))


@pytest.mark.parametrize("statement_id", IDS)
def test_lang_range_covers_this_tricc(statement_id):
    assert satisfies(lang_version(), STATEMENTS[statement_id]["lang"])


def test_shipped_schema_is_the_repository_schema():
    with open(os.path.join(PACKAGES, "statement.schema.json"), encoding="utf-8") as a, open(SCHEMA_FILE) as b:
        assert json.load(a) == json.load(b)


# ---------------------------------------------------------------- statements against the writers


@pytest.mark.parametrize("statement_id", IDS)
def test_operators_match_the_writer(statement_id):
    statement = resolved(statement_id)
    cls = _strategy_class(statement.strategy)
    assert statement.contexts == set(cls.expression_contexts)
    assert ("inline" in cls.expression_contexts) == hasattr(cls, "get_tricc_operation_expression_fhirpath")
    assert statement.operators == {op: set(contexts) for op, contexts in strategy_operators(cls).items()}


@pytest.mark.parametrize("statement_id", IDS)
def test_functions_match_the_writer(statement_id):
    statement = resolved(statement_id)
    cls = _strategy_class(statement.strategy)
    assert statement.functions == set(strategy_functions(cls))


#: registered as written although the writer refuses it: the published statement says so
#: (feature/20261226-function-registry.md, Decisions)
KNOWN_MISMATCHES = {("FHIRStrategy", "NATIVE", "inline")}


@pytest.mark.parametrize("statement_id", IDS)
def test_registered_writers_write(statement_id):
    cls = _strategy_class(STATEMENTS[statement_id]["strategy"])
    for (operator, context), found in implementations(cls).items():
        assert found.declared, f"{cls.__name__}.{found.method}: found by its name only"
        if (found.owner.__name__, operator.name, context) in KNOWN_MISMATCHES:
            assert not writer_writes(cls, found.method)
            continue
        assert writer_writes(cls, found.method) is found.supported, (cls.__name__, found.method)


def test_fhir_library_functions_are_the_helper_library():
    cls = _strategy_class("FHIRStrategy")
    no_operator = {name for name, f in FUNCTIONS.items() if f.operator is None}
    assert set(cls.library_functions) == helper_functions() & no_operator


@pytest.mark.parametrize("statement_id", IDS)
def test_retrieval_and_populate_contexts_match_the_writer(statement_id):
    statement = resolved(statement_id)
    cls = _strategy_class(statement.strategy)
    assert statement.retrieval_contexts == writer_retrieval_contexts(cls)
    assert statement.populate_contexts == writer_populate_contexts(cls)


@pytest.mark.parametrize("statement_id", IDS)
def test_features_match_the_class(statement_id):
    statement = resolved(statement_id)
    cls = _strategy_class(statement.strategy)
    # the build switches read the declaration (feature/20261226-statements-from-code.md §1)
    assert ("decision_table_calls" in statement.features) == declares_feature(cls, "decision_table_calls")
    assert ("runtime_segment_dispatch" in statement.features) == declares_feature(
        cls, "runtime_segment_dispatch"
    )  # feature/20261224-dmn-dispatch.md §2.2
    assert ("function_bodies" in statement.features) == declares_feature(cls, "function_bodies")
    for flag in ("decision_table_calls", "runtime_segment_dispatch", "function_bodies", "function_calls"):
        assert flag not in vars(cls), f"{cls.__name__}.{flag}: declare the feature in capabilities instead"
    assert statement.data_types <= set(TriccNodeType.__members__)


# ---------------------------------------------------------------- extends


def _child(add=None, remove=None, version="^1.0.0"):
    return {
        "id": "@x/child", "version": "1.0.0", "strategy": "X", "lang": "^1.0.0",
        "extends": {"package": "@x/parent", "version": version},
        "add": add or {}, "remove": remove or {},
    }


PARENT = {
    "id": "@x/parent", "version": "1.2.0", "strategy": "X", "lang": "^1.0.0", "contexts": ["form"],
    "operators": {"AND": ["form"], "POWER": ["form"]}, "functions": ["Abs", "Round"], "features": ["repeat"],
}


def test_child_adds_and_removes():
    child = _child(add={"operators": {"OR": ["form"]}, "functions": ["Min"]},
                   remove={"operators": {"POWER": []}, "functions": ["Round"], "features": ["repeat"]})
    statement = resolve_statement("@x/child", {"@x/parent": PARENT, "@x/child": child})
    assert set(statement.operators) == {"AND", "OR"}
    assert statement.functions == {"Abs", "Min"}
    assert statement.features == set()
    assert statement.chain == ["@x/child@1.0.0", "@x/parent@1.2.0"]


def test_missing_parent_fails():
    with pytest.raises(TriccCapabilityError) as exc:
        resolve_statement("@x/child", {"@x/child": _child()})
    assert exc.value.code == "E_CAPABILITY_EXTENDS"


def test_parent_out_of_range_fails():
    with pytest.raises(TriccCapabilityError) as exc:
        resolve_statement("@x/child", {"@x/parent": PARENT, "@x/child": _child(version="^2.0.0")})
    assert exc.value.code == "E_CAPABILITY_EXTENDS"


@pytest.mark.parametrize(
    "version, version_range, ok",
    [("1.4.0", "^1.0.0", True), ("2.0.0", "^1.0.0", False), ("1.4.0", "~1.4.0", True), ("1.5.0", "~1.4.0", False),
     ("1.0.0", ">=1.0.0 <2.0.0", True), ("0.2.1", "^0.2.0", True), ("0.3.0", "^0.2.0", False), ("1.2.3", "1.x", True),
     ("3.0.0", "^1.0.0 || ^3.0.0", True), ("1.0.0", "1.0.0", True)],
)
def test_satisfies(version, version_range, ok):
    assert satisfies(version, version_range) is ok
