"""Load-time checks over every expression of a loaded project, before the walk.

* ``W_CQL_UNKNOWN_FUNCTION`` (feature/20261125-expression-languages.md §2): a call to a function
  that is neither in the catalogue (``tricc_oo/lang/functions.json``), nor declared in a project
  CQL library, nor a decision-table alias. It is still passed through as written (``native``).
* ``E_CQL_MIXED_BRANCH_TYPES`` (fix/20261209-mixed-branch-types.md): an ``if`` / ``ifs`` /
  ``case`` whose result branches have different types (``null`` and untyped calls do not count).
* The output capability check (feature/20261125-output-capabilities.md) walks the same nodes
  (:mod:`tricc_oo.converters.capabilities`).
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Iterator, List, Optional, Tuple

from tricc_oo.converters.decision_table import EXPRESSION_ATTRIBUTES, iter_activity_nodes
from tricc_oo.converters.lang import error_code, load_lang_json
from tricc_oo.models.base import (
    TriccOperation,
    TriccOperator,
    TriccStatic,
    branch_datatype,
    branch_values,
    expression_datatype,
    value_type,
)

logger = logging.getLogger("default")


def catalogue_names() -> Dict[str, Dict[str, Any]]:
    """The catalogue functions by name."""
    return {entry["name"]: entry for entry in load_lang_json("functions.json")["functions"]}


def iter_operations(expr: Any) -> Iterator[TriccOperation]:
    """Every operation of an expression, the expression itself included, depth first."""
    stack = [expr]
    while stack:
        item = stack.pop()
        if isinstance(item, (list, tuple)):
            stack.extend(reversed(item))
        elif isinstance(item, TriccOperation):
            yield item
            stack.extend(reversed(list(item.reference or [])))


def project_nodes(project: Any) -> List[Any]:
    """Every node of the project's pages and library calculates, each once."""
    pages = list((getattr(project, "pages", None) or {}).values())
    return list(iter_activity_nodes(pages + list(getattr(project, "library_calculates", None) or [])))


def iter_node_expressions(project: Any) -> Iterator[Tuple[Any, str, Any]]:
    """``(node, attribute, expression)`` for every expression attribute of every node."""
    for node in project_nodes(project):
        for attribute in EXPRESSION_ATTRIBUTES + ("reference",):
            expr = getattr(node, attribute, None)
            if isinstance(expr, TriccOperation):
                yield node, attribute, expr


def native_name(op: TriccOperation) -> Optional[str]:
    """The function name of a call passed through as written (``native``), else None."""
    if op.operator != TriccOperator.NATIVE or not op.reference:
        return None
    head = op.reference[0]
    name = head.value if isinstance(head, TriccStatic) else head
    return name.strip("'`") if isinstance(name, str) else None


def node_label(node: Any) -> str:
    """``'name' (activity)`` for messages."""
    name = getattr(node, "name", None) or getattr(node, "label", None) or getattr(node, "id", "?")
    activity = getattr(getattr(node, "activity", None), "name", None)
    return f"{name!r}" + (f" ({activity})" if activity else "")


def check_unknown_functions(project: Any) -> Dict[str, List[str]]:
    """Log ``W_CQL_UNKNOWN_FUNCTION`` once per unknown function name.

    Args:
        project: The loaded project (before the decision-table expansion).

    Returns:
        ``{function name: [node labels]}`` of the unknown functions.
    """
    from tricc_oo.converters.cql_library import BUILTIN_FUNCTION_TYPES, function_signature

    known = catalogue_names()
    aliases = getattr(project, "aliases", None) or {}
    unknown: Dict[str, List[str]] = {}
    for node, _attribute, expr in iter_node_expressions(project):
        for op in iter_operations(expr):
            name = native_name(op)
            if (
                name is None
                or name in known
                or name in aliases
                or name.lower() in BUILTIN_FUNCTION_TYPES
                or function_signature(project, name) is not None
            ):
                continue
            labels = unknown.setdefault(name, [])
            if node_label(node) not in labels:
                labels.append(node_label(node))
    code = error_code("unknown_function")
    for name, labels in unknown.items():
        logger.warning(
            f"{code}: {name}() is not a TRICC function nor declared in a project library "
            f"(used by {', '.join(labels[:5])}{'…' if len(labels) > 5 else ''}); it is passed through as written"
        )
    return unknown


#: an if / ifs / case whose result branches have different types (fix/20261209-mixed-branch-types.md)
E_CQL_MIXED_BRANCH_TYPES = "E_CQL_MIXED_BRANCH_TYPES"

_BRANCHING = (TriccOperator.IF, TriccOperator.IFS, TriccOperator.CASE)


class ExpressionTypeError(ValueError):
    """An expression whose types do not fit together (``E_CQL_MIXED_BRANCH_TYPES``).

    Attributes:
        code: The error code.
        message: The message without the code.
    """

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


def call_datatype(project: Any, op: TriccOperation) -> Optional[str]:
    """The declared result type of an unexpanded call, ``None`` when its definition declares none.

    * a decision table call (``DMN``, ``DMNFirst``, an alias such as ``DrugDosage``): the type of
      the output column read, when the table YAML gives one (a built-in table: ``decimal``);
      ``DMNList``: ``list``;
    * a function called as written: the ``returns`` of a project CQL function, the ``dataType``
      of a calculate function, :data:`~tricc_oo.converters.cql_library.BUILTIN_FUNCTION_TYPES`;
      an extension or native function nobody declares is untyped.

    A call is never typed from its arguments.
    """
    from tricc_oo.converters.call_binding import split_named
    from tricc_oo.converters.cql_library import BUILTIN_FUNCTION_TYPES, function_signature
    from tricc_oo.converters.decision_table import _bind, _call_name
    from tricc_oo.data.anthro import builtin_decision_table
    from tricc_oo.models.decision_table import effective_aliases

    aliases = effective_aliases(getattr(project, "aliases", None))
    name = _call_name(op, aliases)
    if name is not None:
        try:
            function, table_arg, _ = _bind(name, split_named(list(op.reference[1:]))[0], aliases)
        except (KeyError, ValueError):
            return None
        if function == "DMNList":
            return "list"
        if not (isinstance(table_arg, TriccStatic) and isinstance(table_arg.value, str)):
            return None
        table_id, _, output = table_arg.value.partition(".")
        tables = getattr(project, "decision_tables", None) or {}
        table = tables.get(table_id) or builtin_decision_table(table_id)
        at = table.output_index(output or None) if table else None
        if at is None:
            return None
        column = table.outputs[at]
        return value_type(column.type) if column.typed else None
    name = native_name(op)
    if name is None:
        return None
    signature = function_signature(project, name)
    if signature is not None:
        return value_type(signature.return_type) if signature.typed else None
    return value_type(BUILTIN_FUNCTION_TYPES.get(name.lower()))


def mixed_branch_types(op: TriccOperation, call_type: Any = None) -> Optional[List[str]]:
    """The value types of the result branches of ``op`` when they differ, else None."""
    if op.operator not in _BRANCHING or branch_datatype(branch_values(op), call_type) != "mixed":
        return None
    types = {value_type(expression_datatype(v, call_type)) for v in branch_values(op)}
    return sorted(t for t in types if t)


def check_branch_types(project: Any) -> List[str]:
    """Report every ``if`` / ``ifs`` / ``case`` whose result branches have different types.

    ``null``, a call whose definition declares no type and a node or reference branch do not
    count (fix/20261209-mixed-branch-types.md). Each finding is logged as an error.

    Args:
        project: The loaded project (before the walk and the decision-table expansion).

    Returns:
        The messages (empty when there is nothing to report).

    Raises:
        ExpressionTypeError: ``E_CQL_MIXED_BRANCH_TYPES``, listing every finding.
    """

    def call_type(op):
        return call_datatype(project, op)

    findings: List[str] = []
    for node, _attribute, expr in iter_node_expressions(project):
        for op in iter_operations(expr):
            types = mixed_branch_types(op, call_type)
            if types:
                message = (
                    f"{node_label(node)}: the {op.operator.lower()} expression has branches of different types "
                    f"({', '.join(types)}); make the branches the same type, or use null for \"no value\""
                )
                if message not in findings:
                    findings.append(message)
    for message in findings:
        logger.error(f"{E_CQL_MIXED_BRANCH_TYPES}: {message}")
    if findings:
        raise ExpressionTypeError(E_CQL_MIXED_BRANCH_TYPES, "; ".join(findings))
    return findings
