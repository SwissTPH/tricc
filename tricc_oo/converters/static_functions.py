"""Static functions: export settings read in an expression (feature/20261224-dmn-dispatch.md §1.3).

========================  ==========================================================================
``Output()``              the key of the output's capability statement (``cht``, ``fhir``, …)
``HasCapability(name)``   true when ``name`` is in the statement's ``features``, ``retrieval_contexts``
                          or ``populate_contexts``
``OutputOption(path)``    the value of ``outputs.<key>.<path>`` after the statement's defaults, or null
========================  ==========================================================================

They are known when a questionnaire is built, one value per output, like a parameter. They are
allowed in any expression and folded wherever they appear (:func:`fold_project`): the call is
replaced by its value, then each enclosing operation that became constant is replaced by its value
(opportunistic folding). A call whose argument is not a text literal does not fold:
``E_STATIC_UNRESOLVED``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, Optional, Sequence

from tricc_oo.models.base import TriccNull, TriccOperation, TriccOperator, TriccStatic

logger = logging.getLogger("default")

STATIC_FUNCTIONS = ("Output", "HasCapability", "OutputOption")
E_STATIC_UNRESOLVED = "E_STATIC_UNRESOLVED"

#: the ``outputs`` key of each built-in strategy, when the project loads no statement for it
#: (the ``options.key`` of ``capabilities/<package>/statement.json``)
BUILTIN_OUTPUT_KEYS: Dict[str, str] = {
    "XLSFormStrategy": "xlsform",
    "XLSFormCDSSStrategy": "cdss",
    "XLSFormCHTStrategy": "cht",
    "XLSFormCHTHFStrategy": "cht_hf",
    "FHIRStrategy": "fhir",
    "OpenSRPStrategy": "opensrp",
    "HTMLStrategy": "html",
    "OpenMRSStrategy": "openmrs",
    "DHIS2Strategy": "dhis2",
}


class TriccStaticError(ValueError):
    """A static function that cannot be folded.

    Attributes:
        code: ``E_STATIC_UNRESOLVED``.
        message: The message without the code.
    """

    def __init__(self, code: str, message: str, where: str = ""):
        from tricc_oo.converters.lang_data import render_message

        self.reason = message
        self.where = where
        rendered = render_message(code, "export", where=where or "static function", reason=message.rstrip("."))
        super().__init__(f"{code}: {rendered}")
        self.code = code
        self.message = rendered


def _schema_defaults(schema: Any) -> Dict[str, Any]:
    """The ``default`` of each property of an object schema, nested objects included."""
    out: Dict[str, Any] = {}
    if not isinstance(schema, dict):
        return out
    for name, prop in (schema.get("properties") or {}).items():
        if not isinstance(prop, dict):
            continue
        if "default" in prop:
            out[name] = prop["default"]
        elif prop.get("type") == "object" and prop.get("properties"):
            nested = _schema_defaults(prop)
            if nested:
                out[name] = nested
    return out


def _merge(defaults: Dict[str, Any], block: Dict[str, Any]) -> Dict[str, Any]:
    merged = dict(defaults)
    for key, value in (block or {}).items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge(merged[key], value)
        else:
            merged[key] = value
    return merged


@dataclass
class StaticContext:
    """What the static functions read for one output.

    Attributes:
        strategy: The output strategy name.
        key: The output key (``Output()``).
        statement: The output's active capability statement (resolved), if the project loads one.
        options: The ``outputs.<key>`` block after the statement's defaults.
    """

    strategy: str
    key: Optional[str]
    statement: Any = None
    options: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def for_output(
        cls, strategy: str, statements: Sequence[Any] = (), outputs: Optional[Dict[str, Any]] = None
    ) -> "StaticContext":
        """The context of ``strategy``: its first active statement of the project, else the statement TRICC
        ships for it (C14: ``HasCapability()`` is never unresolved for a known output); its key is the
        statement's ``options.key``, else the built-in key of the strategy (or its name, for a plugin
        strategy)."""
        statement = next((s for s in statements or () if s.strategy == strategy), None)
        if statement is None:
            from tricc_oo.converters.capabilities import builtin_statement

            statement = builtin_statement(strategy)
        key = None
        if statement is not None and statement.options:
            key = statement.options.get("key")
        key = key or BUILTIN_OUTPUT_KEYS.get(strategy) or strategy
        block = (outputs or {}).get(key) or {}
        defaults: Dict[str, Any] = {}
        if statement is not None and statement.options:
            from tricc_oo.converters.capabilities import output_options_schema

            defaults = _schema_defaults(output_options_schema(statement.options))
        return cls(strategy=strategy, key=key, statement=statement, options=_merge(defaults, block))

    # ------------------------------------------------------------------ the functions

    def output(self) -> str:
        return self.key

    def has_capability(self, name: str) -> bool:
        """``HasCapability(name)``.

        Raises:
            TriccStaticError: ``E_STATIC_UNRESOLVED`` when no capability statement is known for this output
                (a plugin strategy the project loads no statement for): what it supports is not known.
        """
        if self.statement is None:
            raise TriccStaticError(
                E_STATIC_UNRESOLVED,
                f"HasCapability('{name}'): no capability statement is known for {self.strategy} (the project loads "
                "none and TRICC ships none), so what it supports is not known",
            )
        statement = self.statement
        return name in statement.features or name in statement.retrieval_contexts or name in statement.populate_contexts

    def output_option(self, path: str) -> Any:
        value: Any = self.options
        for part in [p for p in path.split(".") if p]:
            if not isinstance(value, dict) or part not in value:
                return None
            value = value[part]
        return value

    def call(self, name: str, args: Sequence[Any]) -> Any:
        """The value of ``name(args)`` (``args``: python values).

        Raises:
            TriccStaticError: ``E_STATIC_UNRESOLVED``: wrong arguments, or no statement for ``HasCapability``.
        """
        if name == "Output":
            if args:
                raise TriccStaticError(E_STATIC_UNRESOLVED, "Output() takes no argument.")
            return self.output()
        if len(args) != 1 or not isinstance(args[0], str):
            raise TriccStaticError(E_STATIC_UNRESOLVED, f"{name}() takes one text literal, e.g. {name}('patient').")
        if name == "HasCapability":
            return self.has_capability(args[0])
        return self.output_option(args[0])


# ---------------------------------------------------------------------- folding


def static_call_name(op: Any) -> Optional[str]:
    """``Output`` / ``HasCapability`` / ``OutputOption`` when ``op`` calls one, else None."""
    if not isinstance(op, TriccOperation) or op.operator != TriccOperator.NATIVE or not op.reference:
        return None
    head = op.reference[0]
    name = head.value if isinstance(head, TriccStatic) else head
    return name if isinstance(name, str) and name in STATIC_FUNCTIONS else None


def contains_static_call(expr: Any) -> bool:
    stack = [expr]
    while stack:
        item = stack.pop()
        if isinstance(item, (list, tuple)):
            stack.extend(item)
        elif isinstance(item, TriccOperation):
            if static_call_name(item):
                return True
            stack.extend(item.reference or [])
    return False


def _as_static(value: Any) -> Any:
    if value is None:
        return TriccNull()
    if isinstance(value, (str, int, float, bool)):
        return TriccStatic(value=value)
    # a list or an object option: its text, as a parameter value would be written
    return TriccStatic(value=str(value))


def _literal(arg: Any, call: str) -> Any:
    if isinstance(arg, TriccStatic) and isinstance(arg.value, (str, int, float, bool)):
        return arg.value
    raise TriccStaticError(
        E_STATIC_UNRESOLVED,
        f"{call}(…): its argument must be a text literal known at export, not {arg!r}.",
    )


def fold_expression(expr: Any, ctx: StaticContext, where: str = "") -> Any:
    """``expr`` with every static call replaced by its value, and each enclosing operation that became
    constant folded (the rest is kept as it is).

    Raises:
        TriccStaticError: ``E_STATIC_UNRESOLVED``, the place named by ``where``.
    """
    if not contains_static_call(expr):
        return expr
    try:
        return _fold(expr, ctx)
    except TriccStaticError as exc:
        if exc.where or not where:
            raise
        raise TriccStaticError(exc.code, exc.reason, where) from None


def _fold(expr: Any, ctx: StaticContext) -> Any:
    if isinstance(expr, list):
        return [_fold(e, ctx) for e in expr]
    if not isinstance(expr, TriccOperation):
        return expr
    name = static_call_name(expr)
    if name:
        args = [_literal(a, name) for a in list(expr.reference)[1:]]
        return _as_static(ctx.call(name, args))
    if not contains_static_call(expr):
        return expr
    folded = TriccOperation(expr.operator, [_fold(r, ctx) for r in expr.reference or []])
    folded.retrieves_stored_data = getattr(expr, "retrieves_stored_data", False)
    return _evaluate(folded)


def _evaluate(op: TriccOperation) -> Any:
    """The value of ``op`` when it is now constant, else ``op``."""
    from tricc_oo.visitors.constant_eval import TriccEvalUnsupported, TriccNotConstant, evaluate_constant

    try:
        value = evaluate_constant(op)
    except (TriccNotConstant, TriccEvalUnsupported):
        return op
    return TriccNull() if value is None else value


def fold_text(text: str, ctx: StaticContext, where: str = "") -> Any:
    """Parse CQL ``text`` and fold it: a ``TriccStatic`` / ``TriccNull`` when it is constant, else the
    parsed expression."""
    from tricc_oo.converters.cql_to_operation import transform_cql_to_operation

    parsed = transform_cql_to_operation(text, context=where or "static expression")
    folded = fold_expression(parsed, ctx, where)
    if isinstance(folded, (TriccStatic, TriccNull)) or folded is None:
        return folded if folded is not None else TriccNull()
    return _evaluate(folded) if isinstance(folded, TriccOperation) else folded


#: node attributes holding an expression where a static call may appear
def _expression_attributes() -> Iterable[str]:
    from tricc_oo.converters.decision_table import EXPRESSION_ATTRIBUTES

    return tuple(EXPRESSION_ATTRIBUTES) + ("reference",)


def fold_project(project: Any, ctx: Optional[StaticContext]) -> int:
    """Fold the static calls of every expression of the loaded project, and of each page's applicability.

    Args:
        project: The loaded project (before the checks and the walk).
        ctx: The output being built; None (no output, e.g. a required intervention's walk): nothing is
            folded.

    Returns:
        The number of expressions changed.

    Raises:
        TriccStaticError: ``E_STATIC_UNRESOLVED``.
    """
    if ctx is None:
        return 0
    from tricc_oo.visitors.expression_checks import node_label, project_nodes

    changed = 0
    for node in project_nodes(project):
        for attribute in _expression_attributes():
            expr = getattr(node, attribute, None)
            if not isinstance(expr, TriccOperation) or not contains_static_call(expr):
                continue
            folded = fold_expression(expr, ctx, f"{node_label(node)} {attribute}")
            try:
                setattr(node, attribute, folded)
            except (ValueError, TypeError):
                # a field that only takes an operation keeps a constant operation
                setattr(node, attribute, TriccOperation(TriccOperator.PARENTHESIS, [folded]))
            changed += 1
    for page in (getattr(project, "pages", None) or {}).values():
        expr = getattr(page, "applicability", None)
        if isinstance(expr, TriccOperation) and contains_static_call(expr):
            page.applicability = fold_expression(expr, ctx, f"activity {page.id!r} applicability")
            changed += 1
    if changed:
        logger.info(f"static functions folded in {changed} expression(s) for output {ctx.key}")
    return changed
