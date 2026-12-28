"""Output capability statements (feature/20261125-output-capabilities.md).

A statement (``statement.json`` of a ``@tricc/capabilities-<strategy>`` package) says what one
output strategy can write: operators (with the contexts where it can), catalogue functions,
retrieval and prefill contexts, data types, features and limits. A child statement
(``extends``) lists only what it adds and removes.

A project lists its loaded statements in ``tricc.yaml`` ``capabilities`` (a copy of each file in
the project folder, checked by ``sha256``). The runner checks the project against every
**active** statement after it is loaded and before the walk (:func:`check_project`).

A statement's ``options`` describe the ``tricc.yaml`` ``outputs.<key>`` block its strategy reads
(feature/20261217-output-options.md); :func:`check_output_options` checks the blocks of the outputs
being built against them, merged with the options every output has (``$defs.output_options``).

Codes: ``E_CAPABILITY_FILE``, ``E_CAPABILITY_EXTENDS``, ``W_CAPABILITY_EXTENDS``, ``W_CAPABILITY_LANG``,
``E_OUTPUT_UNSUPPORTED``, ``W_OUTPUT_LIMIT``, ``W_OUTPUT_NO_STATEMENT``, ``E_OUTPUT_OPTIONS``,
``I_OUTPUT_OPTIONS_UNUSED``.
"""

from __future__ import annotations

import copy
import functools
import hashlib
import json
import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

logger = logging.getLogger("default")

#: the JSON Schema, part of the lang package ``tricc_oo/lang/`` (``@tricc/lang``);
#: ``capabilities/statement.schema.json`` is a copy for the statements' ``$schema``
SCHEMA_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "lang", "statement.schema.json")

#: statement fields that a child adds to or removes from its parent
SET_FIELDS = ("contexts", "functions", "retrieval_contexts", "populate_contexts", "data_types", "features")

#: operators a call to a decision table becomes (checked as ``decision_table_calls``)
TABLE_OPERATORS = ("DMN", "TUPLE", "ZSCORE", "IZSCORE", "DMN_CALL")

#: node attributes always written in the ``inline`` context by outputs that have one (FHIR:
#: FHIRPath ``enableWhenExpression``); a calculation is written in FHIRPath or CQL as the writer
#: chooses, so it needs the operator in either context; the project libraries' calculates and
#: remote references are written in ``library`` (CQL)
INLINE_ATTRIBUTES = ("relevance", "applicability", "trigger")


def capability_message(code: str, **values: Any) -> str:
    """The ``errors.json`` message of a capability or output code, for the export surface (without the code)."""
    from tricc_oo.converters.lang_data import render_message

    return render_message(code, "export", **values)


def file_error(file: str, reason: str) -> "TriccCapabilityError":
    """``E_CAPABILITY_FILE`` for a statement file (or ``tricc.yaml``) that cannot be used."""
    return TriccCapabilityError("E_CAPABILITY_FILE", capability_message("E_CAPABILITY_FILE", file=file, reason=reason))


def extends_error(statement: str, parent: Dict[str, str], reason: str) -> "TriccCapabilityError":
    """``E_CAPABILITY_EXTENDS``: ``statement`` (label) cannot be resolved against ``parent`` (``extends``)."""
    return TriccCapabilityError("E_CAPABILITY_EXTENDS", capability_message(
        "E_CAPABILITY_EXTENDS", statement=statement, parent=parent["package"], range=parent["version"], reason=reason,
    ))


class TriccCapabilityError(ValueError):
    """A statement cannot be used (``E_CAPABILITY_FILE``, ``E_CAPABILITY_EXTENDS``), or the
    project uses constructs an active statement does not support (``E_OUTPUT_UNSUPPORTED``)."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


# ---------------------------------------------------------------- semver


_VERSION = re.compile(r"^\s*v?(\d+)(?:\.(\d+|[xX*]))?(?:\.(\d+|[xX*]))?(?:-[0-9A-Za-z.-]+)?\s*$")


def parse_version(text: str) -> Tuple[int, int, int]:
    """``1.4.0`` -> ``(1, 4, 0)`` (a pre-release suffix is ignored)."""
    match = _VERSION.match(text or "")
    if not match:
        raise ValueError(f"not a version: {text!r}")
    return tuple(int(p) if p and p.isdigit() else 0 for p in match.groups())  # type: ignore[return-value]


def _comparator(version: Tuple[int, int, int], text: str) -> bool:
    text = text.strip()
    if text in ("", "*", "x", "X"):
        return True
    for op in (">=", "<=", ">", "<", "="):
        if text.startswith(op):
            other = parse_version(text[len(op):])
            return {
                ">=": version >= other, "<=": version <= other, ">": version > other, "<": version < other,
                "=": version == other,
            }[op]
    if text[0] in "^~":
        low = parse_version(text[1:])
        if text[0] == "^":
            high = (low[0] + 1, 0, 0) if low[0] else ((0, low[1] + 1, 0) if low[1] else (0, 0, low[2] + 1))
        else:
            high = (low[0], low[1] + 1, 0)
        return low <= version < high
    match = _VERSION.match(text)
    if match and any(p in ("x", "X", "*") or p is None for p in match.groups()[1:]):
        parts = match.groups()
        major = int(parts[0])
        if parts[1] is None or not parts[1].isdigit():
            return version[0] == major
        return version[:2] == (major, int(parts[1]))
    return version == parse_version(text)


def satisfies(version: str, version_range: str) -> bool:
    """Whether ``version`` is in an npm-style range: ``1.2.3``, ``^1.2.0``, ``~1.2.0``, ``1.x``,
    ``>=1.0.0 <2.0.0``, alternatives with ``||``."""
    parsed = parse_version(version)
    return any(
        all(_comparator(parsed, part) for part in alternative.split())
        for alternative in (version_range or "*").split("||")
    )


# ---------------------------------------------------------------- statements


@functools.lru_cache(maxsize=1)
def _schema() -> Dict[str, Any]:
    with open(SCHEMA_FILE, encoding="utf-8") as file:
        return json.load(file)


def validate_statement(data: Any, where: str = "statement") -> None:
    """Check a statement against ``statement.schema.json``.

    Raises:
        TriccCapabilityError: ``E_CAPABILITY_FILE`` naming the first schema error.
    """
    import jsonschema

    validator = jsonschema.Draft202012Validator(_schema())
    errors = sorted(validator.iter_errors(data), key=lambda e: list(e.absolute_path))
    if errors:
        error = errors[0]
        path = "/".join(str(p) for p in error.absolute_path) or "(root)"
        raise file_error(where, f"{path}: {error.message}")


def sha256_of(path: str) -> str:
    """The sha256 (hex) of a file's bytes."""
    with open(path, "rb") as file:
        return hashlib.sha256(file.read()).hexdigest()


def load_statement_file(path: str, sha256: Optional[str] = None) -> Dict[str, Any]:
    """Read and validate one statement file.

    Args:
        path: The file.
        sha256: The expected checksum (``tricc.yaml``), checked when given.

    Raises:
        TriccCapabilityError: ``E_CAPABILITY_FILE`` (missing, bad JSON, bad checksum, schema).
    """
    if not os.path.isfile(path):
        raise file_error(path, "file not found")
    if sha256 and sha256_of(path) != sha256.lower():
        raise file_error(path, "sha256 does not match tricc.yaml")
    try:
        with open(path, encoding="utf-8") as file:
            data = json.load(file)
    except ValueError as exc:
        raise file_error(path, f"not JSON ({exc})") from None
    validate_statement(data, path)
    return data


@dataclass
class ResolvedStatement:
    """A statement with its ``extends`` chain applied."""

    id: str
    version: str
    strategy: str
    lang: str
    chain: List[str] = field(default_factory=list)
    contexts: Set[str] = field(default_factory=set)
    operators: Dict[str, Set[str]] = field(default_factory=dict)
    functions: Set[str] = field(default_factory=set)
    retrieval_contexts: Set[str] = field(default_factory=set)
    populate_contexts: Set[str] = field(default_factory=set)
    data_types: Set[str] = field(default_factory=set)
    features: Set[str] = field(default_factory=set)
    limits: Dict[str, Any] = field(default_factory=dict)
    #: ``{key, description?, schema?}``: the ``outputs.<key>`` block the strategy reads; the
    #: nearest in the ``extends`` chain (a child's replaces its parent's as a whole)
    options: Optional[Dict[str, Any]] = None

    @property
    def label(self) -> str:
        """``@tricc/capabilities-fhir@1.0.0``."""
        return f"{self.id}@{self.version}"

    def writes(self, operator: str, context: Optional[str] = None) -> bool:
        """Whether the output writes ``operator`` (in ``context`` when given)."""
        contexts = self.operators.get(operator)
        return bool(contexts) and (context is None or context in contexts)

    def context_of(self, attribute: str, in_library: bool = False) -> Optional[str]:
        """The context an expression of a node attribute is written in by this output; None when
        the writer chooses (any context of the operator will do)."""
        if len(self.contexts) == 1:
            return next(iter(self.contexts))
        if in_library or attribute == "remote_reference":
            return "library"
        return "inline" if attribute in INLINE_ATTRIBUTES else None

    def as_dict(self) -> Dict[str, Any]:
        """The resolved statement as plain JSON data (sorted), for comparisons and summaries."""
        return {
            "contexts": sorted(self.contexts),
            "operators": {k: sorted(v) for k, v in sorted(self.operators.items())},
            "functions": sorted(self.functions),
            "retrieval_contexts": sorted(self.retrieval_contexts),
            "populate_contexts": sorted(self.populate_contexts),
            "data_types": sorted(self.data_types),
            "features": sorted(self.features),
            "limits": dict(sorted(self.limits.items())),
        }


def _apply(target: ResolvedStatement, part: Dict[str, Any], remove: bool) -> None:
    for name in SET_FIELDS:
        values = set(part.get(name) or [])
        current = getattr(target, name)
        setattr(target, name, current - values if remove else current | values)
    for operator, contexts in (part.get("operators") or {}).items():
        current = target.operators.get(operator, set())
        updated = current - set(contexts) if remove else current | set(contexts)
        if remove and not contexts:
            updated = set()
        if updated:
            target.operators[operator] = updated
        else:
            target.operators.pop(operator, None)


def _is_delta(statement: Dict[str, Any]) -> bool:
    """True when the statement is written against its parent (``add`` / ``remove``, or no lists of its own);
    False for a flattened statement, which holds its lists."""
    return "add" in statement or "remove" in statement or "operators" not in statement


def _declared_parent(current: Dict[str, Any], parent: Dict[str, str]) -> Dict[str, Any]:
    """The parent of a project statement that the project does not load: the statement a registered strategy of
    this TRICC declares in code for that package (2026-12-27). Its version outside the range is a warning: the
    code is what this TRICC writes, whatever version the project statement was written against.

    Raises:
        TriccCapabilityError: ``E_CAPABILITY_EXTENDS`` when no registered strategy declares the package.
    """
    from tricc_oo.strategies.output.statements import code_statements

    declared = code_statements().get(parent["package"])
    if declared is None:
        raise extends_error(
            f"{current['id']}@{current['version']}", parent,
            "it is not loaded in this project nor declared by an output strategy of this TRICC",
        )
    if not satisfies(declared["version"], parent["version"]):
        logger.warning("W_CAPABILITY_EXTENDS: " + capability_message(
            "W_CAPABILITY_EXTENDS", statement=f"{current['id']}@{current['version']}", parent=parent["package"],
            range=parent["version"], declared=declared["version"],
        ))
    return declared


def resolve_statement(statement_id: str, statements: Dict[str, Dict[str, Any]]) -> ResolvedStatement:
    """Apply the ``extends`` chain of a statement.

    A statement with ``add`` / ``remove`` (or without lists of its own) is written against its parent:
    the chain is followed. A flattened statement (the built-in ones, statements-from-code §2) holds its
    whole lists and is read as it is: its ``extends`` only says where it comes from, so its parent need not be loaded.

    Args:
        statement_id: The package name of the statement to resolve.
        statements: The loaded statements by package name (parents included).

    Raises:
        TriccCapabilityError: ``E_CAPABILITY_EXTENDS`` when a parent is neither loaded nor declared in code
            (:func:`_declared_parent`), a loaded parent's version is outside the range, or the chain loops.
    """
    chain: List[Dict[str, Any]] = []
    current = statements[statement_id]
    while True:
        chain.append(current)
        parent = current.get("extends")
        if not parent or not _is_delta(current):
            break
        if parent["package"] in [c["id"] for c in chain]:
            raise extends_error(f"{current['id']}@{current['version']}", parent,
                                f"the extends chain of {statement_id} loops at {parent['package']}")
        loaded = statements.get(parent["package"])
        if loaded is None:
            loaded = _declared_parent(current, parent)
        elif not satisfies(loaded["version"], parent["version"]):
            raise extends_error(f"{current['id']}@{current['version']}", parent,
                                f"the project has {loaded['version']}")
        current = loaded
    top = chain[0]
    resolved = ResolvedStatement(
        id=top["id"], version=top["version"], strategy=top["strategy"], lang=top["lang"],
        chain=[f"{c['id']}@{c['version']}" for c in chain],
    )
    for statement in reversed(chain):
        if statement.get("extends") and _is_delta(statement):
            _apply(resolved, statement.get("add") or {}, remove=False)
            _apply(resolved, statement.get("remove") or {}, remove=True)
        else:
            _apply(resolved, {k: statement.get(k) for k in SET_FIELDS + ("operators",)}, remove=False)
        resolved.limits.update(statement.get("limits") or {})
    resolved.options = next((copy.deepcopy(c["options"]) for c in chain if c.get("options")), None)
    return resolved


# ---------------------------------------------------------------- the statements declared in code


def declared_statement(strategy: str) -> Optional[ResolvedStatement]:
    """The statement the registered output strategy ``strategy`` declares in code, resolved: built from its own
    ``capabilities`` and its registered writers (feature/20261226-statements-from-code.md, 2026-12-27), not read
    from the generated ``statement.json`` copies, which are only the published form. Read by the static functions
    when the project loads no statement for the output (feature/20261224-dmn-dispatch.md §1.3, C14).

    None for a strategy that is not registered or has no declaration of its own (a subclass that declares
    none does not take its parent's statement, as it does not take its key).
    """
    from tricc_oo.strategies.output.statements import code_statement

    data = code_statement(strategy)
    return resolve_statement(data["id"], {data["id"]: data}) if data is not None else None


# ---------------------------------------------------------------- the project's statements


def load_project_statements(project_root: str, entries: Sequence[Any], lang: Optional[str] = None
                            ) -> List[ResolvedStatement]:
    """Load the ``tricc.yaml`` ``capabilities`` entries and resolve the active ones.

    Every entry is loaded (an inactive one may be the parent of an active one); only the active
    ones are returned. Nothing is read from the network.

    Args:
        project_root: The folder of ``tricc.yaml`` (``file`` is relative to it).
        entries: ``TriccCapabilityEntry`` items.
        lang: The ``@tricc/lang`` version in use (default ``tricc_oo/lang/VERSION``).

    Raises:
        TriccCapabilityError: ``E_CAPABILITY_FILE`` or ``E_CAPABILITY_EXTENDS``.
    """
    from tricc_oo.converters.lang import lang_version

    lang = lang or lang_version()
    statements: Dict[str, Dict[str, Any]] = {}
    for entry in entries:
        path = os.path.normpath(os.path.join(project_root, entry.file))
        if os.path.commonpath([os.path.abspath(path), os.path.abspath(project_root)]) != os.path.abspath(project_root):
            raise file_error(entry.file, "outside the project folder")
        data = load_statement_file(path, entry.sha256)
        if data["id"] != entry.package or data["version"] != entry.version:
            raise file_error(
                entry.file, f"it holds {data['id']}@{data['version']}, tricc.yaml says {entry.package}@{entry.version}",
            )
        statements[entry.package] = data
    resolved = []
    for entry in entries:
        if not entry.active:
            continue
        statement = resolve_statement(entry.package, statements)
        if not satisfies(lang, statement.lang):
            logger.warning("W_CAPABILITY_LANG: " + capability_message(
                "W_CAPABILITY_LANG", statement=statement.label, range=statement.lang, lang=lang,
            ))
        resolved.append(statement)
    return resolved


# ---------------------------------------------------------------- the check


@dataclass
class CapabilityIssue:
    """One finding of the check."""

    code: str
    statement: str
    strategy: str
    node: str
    construct: str
    message: str

    def __str__(self) -> str:
        return f"{self.code}: {self.message}"


def _unsupported(statement: ResolvedStatement, node: str, construct: str, what: str) -> CapabilityIssue:
    """``E_OUTPUT_UNSUPPORTED``: ``node`` uses ``what`` (as an author reads it; ``construct`` is its key)."""
    return CapabilityIssue(
        "E_OUTPUT_UNSUPPORTED", statement.label, statement.strategy, node, construct,
        capability_message("E_OUTPUT_UNSUPPORTED", node=node, construct=what, strategy=statement.strategy,
                           statement=statement.label),
    )


def _table_call(project: Any, op: Any) -> Tuple[Optional[str], Any, str]:
    """The table id, the table (None when unknown) and the hit policy of a ``DMN`` call."""
    from tricc_oo.models.base import TriccStatic

    refs = list(op.reference or [])
    function = refs[0].value if refs and isinstance(refs[0], TriccStatic) else None
    args = refs[1:] if function in ("DMN", "DMNFirst", "DMNList") else refs
    head = args[0] if args else None
    table_id = head.value if isinstance(head, TriccStatic) else None
    table = (getattr(project, "decision_tables", None) or {}).get(table_id) if table_id else None
    policy = {"DMNFirst": "first", "DMNList": "rule_order"}.get(function, getattr(table, "hit_policy", "first"))
    return table_id, table, policy


def _written_inline(
    statement: ResolvedStatement, project: Any, table: Any, policy: str, context: Optional[str]
) -> bool:
    """Whether the output writes a call to ``table`` inline (its expansion in the expression).

    An output without ``decision_table_calls`` writes every call inline. One that keeps the calls
    (FHIR) writes them inline in CQL (the ``library`` context), for a ``rule_order`` call, and for a
    table of at most ``decision_table_max_inline_rows`` rows; otherwise FHIRPath reads the table
    from the contained ``Parameters`` (``FHIRStrategy.table_call_expression``).
    """
    from tricc_oo.serializers.dmn_instance import valid_row_count

    if "decision_table_calls" not in statement.features or context == "library" or policy == "rule_order":
        return True
    return valid_row_count(table) <= getattr(project, "decision_table_max_inline_rows", 10)


def _check_expression(statement: ResolvedStatement, project: Any, node_label: str, attribute: str,
                      expr: Any, in_library: bool) -> List[CapabilityIssue]:
    from tricc_oo.models.base import TriccOperator
    from tricc_oo.visitors.expression_checks import catalogue_names, iter_operations, native_name

    issues: List[CapabilityIssue] = []
    context = statement.context_of(attribute, in_library)
    catalogue = catalogue_names()
    for op in iter_operations(expr):
        name = op.operator.name
        if name in TABLE_OPERATORS:
            limit = statement.limits.get("inline_decision_table_rows")
            if op.operator != TriccOperator.DMN or limit is None:
                continue
            table_id, table, policy = _table_call(project, op)
            rows = len(getattr(table, "rules", None) or [])
            if rows > limit and _written_inline(statement, project, table, policy, context):
                issues.append(CapabilityIssue(
                    "W_OUTPUT_LIMIT", statement.label, statement.strategy, node_label, f"DMN({table_id})",
                    capability_message("W_OUTPUT_LIMIT", node=node_label, table=table_id, rows=rows,
                                       strategy=statement.strategy, limit=limit, statement=statement.label),
                ))
            continue
        if op.operator == TriccOperator.NATIVE:
            function = native_name(op)
            if function in catalogue and function not in statement.functions:
                issues.append(_unsupported(statement, node_label, function, f"{function}()"))
            continue
        if not statement.writes(name, context):
            where = f" in {context} expressions" if context and len(statement.contexts) > 1 else ""
            label = name.replace("_", " ").title().replace(" ", "")
            issues.append(_unsupported(statement, node_label, name, f"{label}{where}"))
    return issues


def check_project(project: Any, statements: Iterable[ResolvedStatement]) -> List[CapabilityIssue]:
    """Check every expression, decision-table call, retrieval and prefill node against each statement.

    Args:
        project: The loaded project (before the decision-table expansion and the walk).
        statements: The active, resolved statements.

    Returns:
        The issues (``E_OUTPUT_UNSUPPORTED``, ``W_OUTPUT_LIMIT``), one per construct, node and
        statement.
    """
    from tricc_oo.models.base import TriccNodeType
    from tricc_oo.visitors.expression_checks import iter_node_expressions, node_label

    statements = list(statements)
    if not statements:
        return []
    library = {id(n) for n in (getattr(project, "library_calculates", None) or [])}
    expressions = list(iter_node_expressions(project))
    populates = [
        n for n in _project_nodes(project)
        if getattr(n, "tricc_type", None) == TriccNodeType.populate and not hasattr(n, "retrieval")
    ]
    retrievals = _used_retrievals(project)
    issues: List[CapabilityIssue] = []
    for statement in statements:
        seen: Set[Tuple[str, str]] = set()
        for node, attribute, expr in expressions:
            label = node_label(node)
            for issue in _check_expression(statement, project, label, attribute, expr, id(node) in library):
                if (issue.node, issue.construct) not in seen:
                    seen.add((issue.node, issue.construct))
                    issues.append(issue)
        for node in populates:
            context = getattr(node, "context", None) or "patient"
            if context not in statement.populate_contexts:
                issues.append(_unsupported(statement, node_label(node), f"populate:{context}",
                                           f"a prefilled value from the {context} context"))
        for retrieval in retrievals:
            if retrieval.context not in statement.retrieval_contexts:
                issues.append(_unsupported(statement, f"retrieval {retrieval.code}", f"retrieval:{retrieval.context}",
                                           f"a retrieval from the {retrieval.context} context"))
    return issues


def _project_nodes(project: Any) -> List[Any]:
    from tricc_oo.visitors.expression_checks import project_nodes

    return project_nodes(project)


def _used_retrievals(project: Any) -> List[Any]:
    from tricc_oo.converters.retrieval import build_used_retrievals, iter_retrievals

    try:
        build_used_retrievals(project)
    except Exception as exc:  # an unknown #code is reported by the build itself
        logger.debug(f"capability check: retrievals not read ({exc})")
        return []
    return list(iter_retrievals(project))


def check_output_statements(output_strategies: Sequence[str], statements: Sequence[ResolvedStatement]) -> None:
    """``W_OUTPUT_NO_STATEMENT`` for each output to build with no active statement for its strategy."""
    if not statements:
        return
    covered = {s.strategy for s in statements}
    for strategy in output_strategies:
        if strategy not in covered:
            logger.warning(
                f"W_OUTPUT_NO_STATEMENT: {strategy} has no active capability statement; it is built unchecked"
            )


def report_issues(issues: Sequence[CapabilityIssue], code: str = "E_OUTPUT_UNSUPPORTED") -> None:
    """Log every issue (``E_`` error, ``W_`` warning, ``I_`` info); raise when one is an error.

    Args:
        issues: The issues of one check.
        code: The code of the error raised.

    Raises:
        TriccCapabilityError: ``code`` when any issue is an error.
    """
    errors = [i for i in issues if i.code.startswith("E_")]
    for issue in issues:
        log = logger.error if issue.code.startswith("E_") else logger.info if issue.code.startswith("I_") \
            else logger.warning
        log(str(issue))
    if errors:
        what = ("construct(s) not supported by the active capability statements"
                if code == "E_OUTPUT_UNSUPPORTED" else "problem(s)")
        raise TriccCapabilityError(code, f"{len(errors)} {what}; first: {errors[0].message}")


# ---------------------------------------------------------------- output options


def common_output_options() -> Dict[str, Any]:
    """The options every output has: ``statement.schema.json`` ``$defs.output_options``."""
    return copy.deepcopy(_schema()["$defs"]["output_options"])


def output_options_schema(options: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """The JSON Schema of an ``outputs.<key>`` block: the statement's ``options.schema`` with the
    common options (``$defs.output_options``) merged into its ``properties``.

    Args:
        options: A statement's ``options`` (``schema`` may be absent: the common options only).

    Returns:
        A draft 2020-12 schema; a common option replaces a statement property of the same name.
    """
    schema = copy.deepcopy((options or {}).get("schema") or {})
    schema.setdefault("type", "object")
    schema.setdefault("properties", {}).update(common_output_options()["properties"])
    return schema


def output_key(strategy: str, statements: Sequence[ResolvedStatement]) -> Optional[str]:
    """The ``outputs`` key of a strategy: the ``options.key`` of its first active statement that has
    one; None when it has no statement (it builds every intervention)."""
    return next((s.options["key"] for s in statements if s.strategy == strategy and s.options), None)


def registered_output_key(strategy: str) -> Optional[str]:
    """The ``key`` of the ``capabilities`` the registered output strategy ``strategy`` declares; None when it
    declares none or is not registered. The class's own declaration only: a subclass that declares none does
    not take its parent's key."""
    import tricc_oo.strategies  # noqa: F401 — the built-in strategies register on import
    from tricc_oo.strategies.registry import OUTPUT_STRATEGIES

    cls = OUTPUT_STRATEGIES.get(strategy)
    declared = cls.__dict__.get("capabilities") if cls is not None else None
    return getattr(declared, "key", None)


def strategy_output_key(strategy: str, statement: Optional[ResolvedStatement] = None) -> str:
    """The ``outputs`` key the static functions use for ``strategy`` (``OutputStrategy()``,
    feature/20261224-dmn-dispatch.md §1.3): the ``options.key`` of ``statement`` (the project's or
    the built-in one), else the key of the strategy's ``capabilities``, else the strategy name."""
    key = statement.options.get("key") if statement is not None and statement.options else None
    return key or registered_output_key(strategy) or strategy


def _path(parts: Iterable[Any]) -> str:
    return "".join(f"[{p}]" if isinstance(p, int) else f".{p}" for p in parts)


def _options_issue(code: str, statement: ResolvedStatement, where: str, **values: Any) -> CapabilityIssue:
    from tricc_oo.converters.lang_data import render_message

    key = statement.options["key"]
    message = render_message(
        code, "export", where=where, key=key, strategy=statement.strategy, statement=statement.label, **values
    )
    return CapabilityIssue(code, statement.label, statement.strategy, f"outputs.{key}", where, message)


def check_output_options(
    outputs: Dict[str, Any],
    output_strategies: Sequence[str],
    statements: Sequence[ResolvedStatement],
    interventions: Optional[Sequence[str]] = None,
) -> List[CapabilityIssue]:
    """Check the ``tricc.yaml`` ``outputs`` blocks of the outputs being built (feature/20261217-output-options.md §1.4).

    Each output built that has an active statement with ``options`` has its ``outputs.<key>`` block
    validated (``jsonschema``) against :func:`output_options_schema`; an output with no statement
    is not checked. ``interventions`` must name interventions of the project.

    ``I_OUTPUT_OPTIONS_UNUSED`` is given for a block no output being built reads, only when every
    output being built has a statement with ``options`` (otherwise an unchecked output may read it).

    Args:
        outputs: ``tricc.yaml`` ``outputs`` (after ``--app-id``).
        output_strategies: The output strategies being built.
        statements: The active, resolved statements.
        interventions: The project's intervention ids; None or empty when it has none.

    Returns:
        ``E_OUTPUT_OPTIONS`` and ``I_OUTPUT_OPTIONS_UNUSED`` issues.
    """
    import jsonschema

    built = [s for s in statements if s.strategy in output_strategies and s.options]
    issues: List[CapabilityIssue] = []
    seen: Set[str] = set()
    for statement in built:
        key = statement.options["key"]
        block = outputs.get(key)
        block = {} if block is None else block
        found: List[CapabilityIssue] = []
        validator = jsonschema.Draft202012Validator(output_options_schema(statement.options))
        for error in sorted(validator.iter_errors(block), key=lambda e: list(e.absolute_path)):
            found.append(_options_issue("E_OUTPUT_OPTIONS", statement, f"outputs.{key}{_path(error.absolute_path)}",
                                        reason=error.message))
        chosen = block.get("interventions") if isinstance(block, dict) else None
        if isinstance(chosen, list) and not found:
            if not interventions:
                found.append(_options_issue("E_OUTPUT_OPTIONS", statement, f"outputs.{key}.interventions",
                                            reason="the project has no interventions"))
            else:
                for index, item in enumerate(chosen):
                    if item not in interventions:
                        found.append(_options_issue(
                            "E_OUTPUT_OPTIONS", statement, f"outputs.{key}.interventions[{index}]",
                            reason=f"{item!r} is not an intervention of the project ({', '.join(interventions)})",
                        ))
        for issue in found:
            if issue.message not in seen:
                seen.add(issue.message)
                issues.append(issue)
    keys = {s.options["key"] for s in built}
    covered = {s.strategy for s in built}
    if output_strategies and all(name in covered for name in output_strategies):
        from tricc_oo.converters.lang_data import render_message

        for key in outputs:
            if key not in keys:
                message = render_message("I_OUTPUT_OPTIONS_UNUSED", "export", key=key,
                                         built=", ".join(output_strategies))
                issues.append(CapabilityIssue("I_OUTPUT_OPTIONS_UNUSED", "", "", f"outputs.{key}", "", message))
    return issues
