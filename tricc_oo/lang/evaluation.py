"""What the build-time evaluators share (RFC SwissTPH/tricc#86, feature/20261226-function-registry.md §1).

The outcomes of a constant evaluation and the type checks of its operands. They live here, not in
``tricc_oo.visitors.constant_eval``, because the function evaluators registered in
``tricc_oo.lang.functions`` raise them too and ``constant_eval`` reads those evaluators.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Callable


class TriccNotConstant(Exception):
    """The expression reads collected data: keep it dynamic."""


class TriccEvalUnsupported(Exception):
    """A constant expression uses an operator the build cannot evaluate.

    Attributes:
        operator: The operator (a ``TriccOperator`` value) or function name, for the message.
    """

    def __init__(self, operator: Any, detail: str = ""):
        self.operator = str(operator)
        super().__init__(f"{self.operator}{': ' + detail if detail else ''}")


class TriccEvalDeferred(TriccEvalUnsupported):
    """A static expression calls a function declared ``@retrieve: false`` that the build cannot
    run: the form computes it."""


def value_kind(value: Any) -> str:
    """``boolean``, ``number`` (a ``Decimal``) or the Python type name of an evaluated value."""
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, Decimal):
        return "number"
    return type(value).__name__


def same_kind(operator: Any, *values: Any) -> None:
    """Raise ``TriccEvalUnsupported`` when the values are not all of one kind."""
    kinds = {value_kind(v) for v in values}
    if len(kinds) > 1:
        raise TriccEvalUnsupported(operator, f"compares {' and '.join(sorted(kinds))}")


def numbers(operator: Any, *values: Any) -> None:
    """Raise ``TriccEvalUnsupported`` unless every value is a number."""
    if any(value_kind(v) != "number" for v in values):
        raise TriccEvalUnsupported(operator, f"needs numbers, got {values!r}")


def nullable(function: Callable[..., Any]) -> Callable[..., Any]:
    """The function, giving null when any operand is null (CQL)."""

    def wrapped(*args):
        return None if any(a is None for a in args) else function(*args)

    wrapped.__name__ = getattr(function, "__name__", "wrapped")
    wrapped.__doc__ = function.__doc__
    return wrapped
