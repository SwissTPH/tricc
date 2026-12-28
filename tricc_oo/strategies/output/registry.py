"""What an output strategy implements (feature/20261226-function-registry.md §2).

``@implements(TriccOperator.AGE_MONTH, doc="…")`` on the method that writes an operator registers
it, with an optional English text saying how this output does it. The operators of a strategy
are looked up through its class MRO: one implemented by a parent (``BaseOutPutStrategy`` or a
shared parent) is inherited with its doc; a subclass registering the same operator replaces both.
``@not_implemented(op)`` on a method that refuses the operator takes an inherited one away (and
keeps the method's own message when the writer meets it).

An expression is written in a context (``form``; FHIR: ``inline`` = FHIRPath, ``library`` = CQL).
``context=None`` is the strategy's ``default_context``.

Migration: a method named by the old convention (``tricc_operation_<operator>``, or the prefix
of a context in ``operation_prefixes``) still counts as implementing, with no doc. That naming is
deprecated: a ``DeprecationWarning`` names it.
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from tricc_oo.models.base import TriccOperator

#: the attribute the decorators set on a method: a list of ``(operator, context, doc, supported)``
MARK = "__tricc_implements__"

#: the default naming convention (``tricc_operation_<operator value>``)
CONVENTION_PREFIX = "tricc_operation_"


@dataclass(frozen=True)
class Implementation:
    """One operator a strategy writes (or refuses) in one context.

    Attributes:
        operator: The operator.
        context: The expression context (``form``, ``inline``, ``library``).
        method: The name of the method that writes it.
        owner: The class whose method registered it.
        doc: The English text saying how this output writes it; None: the function's common text.
        supported: False for ``@not_implemented``: the operator is refused in this context.
        declared: False when only the naming convention says so (deprecated).
    """

    operator: TriccOperator
    context: str
    method: str
    owner: type
    doc: Optional[str] = None
    supported: bool = True
    declared: bool = True


def _mark(operator: TriccOperator, context: Optional[str], doc: Optional[str], supported: bool):
    if not isinstance(operator, TriccOperator):
        raise TypeError(f"@implements needs a TriccOperator, got {operator!r}")

    def decorate(method: Callable[..., Any]) -> Callable[..., Any]:
        marks = list(getattr(method, MARK, ()))
        marks.append((operator, context, doc, supported))
        setattr(method, MARK, marks)
        return method

    return decorate


def implements(operator: TriccOperator, *, context: Optional[str] = None, doc: Optional[str] = None):
    """Register the decorated method as the writer of ``operator``.

    Args:
        operator: The operator it writes.
        context: The expression context; None: the strategy's ``default_context``.
        doc: English text, how this output does it (``cql_function.<name>.docs.<output key>``);
            None to show only the function's common text.
    """
    return _mark(operator, context, doc, True)


def not_implemented(operator: TriccOperator, *, context: Optional[str] = None):
    """The decorated method refuses ``operator`` (it raises ``NotImplementedError``): an operator a
    parent implements is taken away, and the dispatch still calls the method for its message."""
    return _mark(operator, context, None, False)


def _convention(cls: type, name: str) -> Optional[Tuple[TriccOperator, str]]:
    """``(operator, context)`` a method name means by the naming convention, None otherwise."""
    prefixes = sorted(getattr(cls, "operation_prefixes", {}).items(), key=lambda item: -len(item[1]))
    for context, prefix in prefixes:
        if name.startswith(prefix):
            try:
                return TriccOperator(name[len(prefix):]), context
            except ValueError:
                return None
    return None


_CACHE: Dict[type, Dict[Tuple[TriccOperator, str], Implementation]] = {}


def implementations(cls: type) -> Dict[Tuple[TriccOperator, str], Implementation]:
    """``{(operator, context): Implementation}`` of a strategy class, parents first (MRO)."""
    cls = cls if isinstance(cls, type) else type(cls)
    cached = _CACHE.get(cls)
    if cached is not None:
        return cached
    default = getattr(cls, "default_context", "form")
    table: Dict[Tuple[TriccOperator, str], Implementation] = {}
    for klass in reversed(cls.__mro__):
        own: Dict[Tuple[TriccOperator, str], Implementation] = {}
        convention: Dict[Tuple[TriccOperator, str], Implementation] = {}
        seen = set()  # a method bound to a second name (an alias) registers once, under its first name
        for name, value in vars(klass).items():
            marks = getattr(value, MARK, None)
            if marks and id(value) in seen:
                continue
            seen.add(id(value))
            if marks:
                for operator, context, doc, supported in marks:
                    key = (operator, context or default)
                    if key in own:
                        raise TypeError(
                            f"{klass.__name__}: {operator.name} ({key[1]}) is registered by {own[key].method} "
                            f"and {name}"
                        )
                    own[key] = Implementation(operator, key[1], name, klass, doc, supported)
            elif callable(value):
                found = _convention(cls, name)
                if found is not None:
                    convention[found] = Implementation(found[0], found[1], name, klass, declared=False)
        for key, implementation in convention.items():
            if key not in own:
                warnings.warn(
                    f"{klass.__name__}.{implementation.method}: an operator writer found by its name only; "
                    f"register it with @implements(TriccOperator.{key[0].name})",
                    DeprecationWarning,
                    stacklevel=3,
                )
                own[key] = implementation
        table.update(own)
    _CACHE[cls] = table
    return table


def implementation(cls: Any, operator: TriccOperator, context: Optional[str] = None) -> Optional[Implementation]:
    """The implementation (or refusal) of ``operator`` in ``context`` for a strategy class or instance."""
    cls = cls if isinstance(cls, type) else type(cls)
    return implementations(cls).get((operator, context or getattr(cls, "default_context", "form")))


def supported_operators(cls: Any) -> Dict[TriccOperator, List[str]]:
    """``{operator: [contexts]}`` a strategy writes, the contexts in the order of ``expression_contexts``."""
    cls = cls if isinstance(cls, type) else type(cls)
    order = list(getattr(cls, "expression_contexts", ("form",)))
    out: Dict[TriccOperator, List[str]] = {}
    for (operator, context), found in implementations(cls).items():
        if found.supported:
            out.setdefault(operator, []).append(context)
    return {
        op: sorted(ctx, key=lambda c: order.index(c) if c in order else len(order)) for op, ctx in out.items()
    }


def operator_docs(cls: Any) -> Dict[TriccOperator, str]:
    """``{operator: English text}`` of this strategy's own texts (any context; the first one found)."""
    cls = cls if isinstance(cls, type) else type(cls)
    order = list(getattr(cls, "expression_contexts", ("form",)))
    out: Dict[TriccOperator, str] = {}
    for (operator, context), found in sorted(
        implementations(cls).items(), key=lambda item: order.index(item[0][1]) if item[0][1] in order else 99
    ):
        if found.supported and found.doc and operator not in out:
            out[operator] = found.doc
    return out
