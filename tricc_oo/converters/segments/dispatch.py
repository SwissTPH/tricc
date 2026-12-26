"""Dispatch entries: the reference algorithm (:func:`resolve_entry`), tested by
``tests/data/dispatch_vectors.json``. No file is read here."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from tricc_oo.converters.segments.errors import TriccSegmentError
from tricc_oo.models.base import TriccNull, TriccStatic
from tricc_oo.models.decision_table import EMPTY_CELLS


def _target_text(cell: Any) -> Optional[str]:
    """A cell of the ``activity`` column: an id, or None for an empty cell, ``null`` or ``-`` (C9)."""
    if cell is None:
        return None
    text = str(cell).strip()
    return None if text in EMPTY_CELLS else text


def _arg_cell(value: Any) -> Optional[Any]:
    """The value of an ``args.<param>`` cell, as written; None (no argument) for an empty cell, ``null``
    or ``-``, as for a target."""
    return None if value is None or (isinstance(value, str) and value.strip() in EMPTY_CELLS) else value


@dataclass
class DispatchRow:
    """A row left after folding: its target (None: nothing is called), the CQL condition on the inputs
    that did not fold (None: it always holds) and its ``args.<param>`` values."""

    row: int
    target: Optional[str]
    condition: Optional[str] = None
    args: Dict[str, Any] = field(default_factory=dict)


def _cql_literal(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        # never an exponent, which CQL does not read: 1e-07 is 0.0000001
        return str(int(value)) if value.is_integer() else format(Decimal(repr(value)), "f")
    if isinstance(value, int):
        return str(value)
    return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"


def _cql_test(test: Any, value: str) -> Optional[str]:
    """CQL for a cell test on the input expression ``value``; None for ``-``."""
    if test.kind == "any":
        return None
    if test.kind == "null":
        return f"{value} is not null" if test.negated else f"{value} is null"
    if test.kind == "list":
        parts = [_cql_test(t, value) for t in test.items]
        return "(" + " or ".join(p for p in parts if p) + ")"
    if test.kind == "range":
        low = ">=" if test.low_in else ">"
        high = "<=" if test.high_in else "<"
        return f"({value} {low} {_cql_literal(test.low)} and {value} {high} {_cql_literal(test.high)})"
    return f"{value} {test.op} {_cql_literal(test.value)}"


def bind_dispatch_inputs(table: Any, inputs: Dict[str, Any], where: str) -> List[Optional[str]]:
    """The CQL text bound to each input of the table, in input order, by name
    (``DMN(…, Tuple{…})`` rules, feature/20261123-dmn-named-overrides.md): a bound input takes its
    expression (an explicit ``null`` is a bound null), an unbound one its column concept. Names match
    exactly, case included (C11).

    Raises:
        TriccSegmentError: ``E_CALL_ARG_UNKNOWN`` for a name that is no input of the table;
            ``E_DISPATCH_INPUT_UNBOUND`` for an unbound input with no concept (C7).
    """
    names = [c.name for c in table.inputs]
    bound: List[Optional[str]] = [None] * len(names)
    given = [False] * len(names)
    for key, value in (inputs or {}).items():
        at = next((i for i, n in enumerate(names) if n == key), None)
        if at is None:
            raise TriccSegmentError(
                "E_CALL_ARG_UNKNOWN",
                f"{where}: table {table.id!r} has no input {key!r} (inputs: {', '.join(names) or 'none'}).",
            )
        given[at] = True
        if value is None:
            bound[at] = "null"
        elif isinstance(value, bool):
            bound[at] = "true" if value else "false"
        else:
            bound[at] = str(value)
    for i, column in enumerate(table.inputs):
        if given[i]:
            continue
        if column.concept:
            bound[i] = '"' + column.concept.replace('"', '\\"') + '"'
        else:
            raise TriccSegmentError.of("E_DISPATCH_INPUT_UNBOUND", where=where, table=table.id, input=column.name)
    return bound


def resolve_dispatch(table: Any, bound: Sequence[Optional[str]], ctx: Any, where: str) -> List[DispatchRow]:
    """The rows of a dispatch table left for one output, in row order.

    Each input that folds (static functions, literals) is tested at export; the others give the row
    a condition. With hit policy ``first`` the rows after the first one that always holds are dropped.

    Raises:
        TriccSegmentError: ``E_STATIC_UNRESOLVED`` (a static function that cannot be folded).
    """
    from tricc_oo.converters.static_functions import TriccStaticError, fold_text
    from tricc_oo.models.decision_table import cell_matches, compile_table, normalize_input

    statics: List[Tuple[bool, Any]] = []
    for column, text in zip(table.inputs, bound):
        try:
            value = fold_text(text, ctx, f"{where} input {column.name!r}") if text is not None else TriccNull()
        except TriccStaticError as exc:
            raise TriccSegmentError(exc.code, exc.message) from None  # already rendered
        if isinstance(value, TriccNull) or value is None:
            statics.append((True, None))
        elif isinstance(value, TriccStatic) and isinstance(value.value, (str, int, float, bool)):
            statics.append((True, normalize_input(value.value, column)))
        else:
            statics.append((False, None))
    compiled = compile_table(table)
    at = table.target_index()
    args_at = table.args_columns()
    rows: List[DispatchRow] = []
    for r, row in enumerate(compiled.rows):
        if not row.valid:
            continue
        conditions: List[str] = []
        possible = True
        for i, test in enumerate(row.tests):
            static, value = statics[i]
            if static:
                if not cell_matches(test, value):
                    possible = False
                    break
                continue
            text = _cql_test(test, f"({bound[i]})")
            if text:
                conditions.append(text)
        if not possible:
            continue
        rows.append(
            DispatchRow(
                row=r,
                target=_target_text(row.outputs[at]),
                condition=" and ".join(conditions) if conditions else None,
                args={param: row.outputs[j] for param, j in args_at.items() if _arg_cell(row.outputs[j]) is not None},
            )
        )
        if not conditions and table.hit_policy == "first":
            break
    return rows


def exclusive_conditions(rows: Sequence[DispatchRow], policy: str) -> List[Optional[str]]:
    """The condition each row is chosen under at run time: with ``first``, its own and none of the earlier
    ones (an unknown earlier condition counts as not met); with ``unique`` the rows cannot overlap."""
    out: List[Optional[str]] = []
    earlier: List[str] = []
    for row in rows:
        parts = [f"({row.condition})"] if row.condition else []
        if policy == "first":
            parts += [f"not Coalesce(({c}), false)" for c in earlier]
        out.append(" and ".join(parts) if parts else None)
        if row.condition:
            earlier.append(row.condition)
    return out


def _or(conditions: Sequence[Optional[str]]) -> Optional[str]:
    """The disjunction of row conditions; None (always) when one of them always holds."""
    if any(c is None for c in conditions):
        return None
    unique = list(dict.fromkeys(conditions))
    return unique[0] if len(unique) == 1 else " or ".join(f"({c})" for c in unique)


def _args_key(args: Dict[str, Any]) -> Tuple[Tuple[str, Any], ...]:
    """The ``args.<param>`` values of a row, comparable: two rows that call one target with the same
    arguments are one page (a copied row), with different ones two pages."""
    return tuple(sorted(args.items()))


#: the kinds of :class:`DispatchResolution` (feature/20261224-dmn-dispatch.md §2.2, contract C1, C8)
STATIC, ONOFF, SWITCH, FIRST = "static", "onoff", "switch", "first"


@dataclass
class DispatchTarget:
    """A target the output builds: its activity, the condition it runs under (None: always) and its row's
    ``args.<param>`` values.

    ``row`` (1-based, the first row of its arguments) is set only when rows left call the same activity
    with different arguments: each set of arguments is its own segment page, and the row number tells
    their page ids apart."""

    target: str
    condition: Optional[str] = None
    args: Dict[str, Any] = field(default_factory=dict)
    row: Optional[int] = None


@dataclass
class DispatchResolution:
    """What a dispatch entry gives one output.

    Attributes:
        kind: ``static`` (one target or nothing, known at export), ``onoff`` (one target or nothing, chosen by
            patient data: the target's row condition starts its segment), ``switch`` (2+ targets chosen by
            patient data, the output has ``runtime_segment_dispatch``) or ``first`` (the same without the
            feature: the first row left, ``W_DISPATCH_FIRST``).
        targets: The targets built, in row order (none: nothing is called).
        rows: The rows left after folding.
    """

    kind: str
    targets: List[DispatchTarget] = field(default_factory=list)
    rows: List[DispatchRow] = field(default_factory=list)

    def expected(self) -> Dict[str, Any]:
        """The ``expected`` value of a case of ``tests/data/dispatch_vectors.json``."""
        if self.kind == SWITCH:
            out = {"kind": SWITCH, "targets": [t.target for t in self.targets]}
            if any(t.row is not None for t in self.targets):
                out["rows"] = [t.row for t in self.targets]
            return out
        out: Dict[str, Any] = {"kind": self.kind, "target": self.targets[0].target if self.targets else None}
        if self.kind == FIRST:
            out["warning"] = "W_DISPATCH_FIRST"
        return out


def resolve_entry(
    table: Any,
    entry_inputs: Dict[str, Any],
    ctx: Any,
    runtime_dispatch: bool,
    where: str = "dispatch",
    unavailable: Iterable[str] = (),
) -> DispatchResolution:
    """Resolve a dispatch entry for one output: the reference algorithm (contract C1, C8; shared with the
    editor through ``tests/data/dispatch_vectors.json``).

    1. The inputs are bound by name (C7, C11) and folded for the output; the rows left are kept in order
       (under ``first``, up to the first one that always holds).
    2. A target in ``unavailable`` (its applicability folds to false for the output) counts as ``null``.
    3. No row left: ``on_no_match: error`` is ``E_DISPATCH_NO_MATCH``, ``skip`` calls nothing (``static``).
    4. Each row's run-time condition is made exclusive under ``first`` (not any earlier row).
    5. No real target: ``static`` null. One: ``static`` when it always runs, else ``onoff`` with the
       disjunction of its rows' conditions (the alternative is nothing: a ``null`` row, or no row matching;
       a run-time no match cannot raise ``E_DISPATCH_NO_MATCH``, so it skips too). Two or more:
       ``switch`` with ``runtime_dispatch``, else ``first`` (the first row left, which may be ``null``).
    6. A target is an activity with one set of ``args.<param>`` values: rows that call the same activity
       with the same arguments are one target (a copied row), with different arguments two targets, each
       its own segment page (``row`` set, for its page id).

    Raises:
        TriccSegmentError: ``E_CALL_ARG_UNKNOWN``, ``E_DISPATCH_INPUT_UNBOUND``, ``E_STATIC_UNRESOLVED``,
            ``E_DISPATCH_NO_MATCH``.
    """
    unavailable = set(unavailable)
    bound = bind_dispatch_inputs(table, entry_inputs, where)
    rows = resolve_dispatch(table, bound, ctx, where)
    for row in rows:
        if row.target in unavailable:
            row.target = None
    if not rows:
        if table.on_no_match == "error":
            raise TriccSegmentError.of(
                "E_DISPATCH_NO_MATCH", where=where, table=table.id, output=getattr(ctx, "key", None) or "this output"
            )
        return DispatchResolution(STATIC, [], rows)
    conditions = exclusive_conditions(rows, table.hit_policy)
    targets = list(dict.fromkeys((r.target, _args_key(r.args)) for r in rows if r.target))
    if not targets:
        return DispatchResolution(STATIC, [], rows)
    split = {t for t, _ in targets if sum(1 for o, _ in targets if o == t) > 1}

    def built(key: Tuple[str, Tuple[Tuple[str, Any], ...]]) -> DispatchTarget:
        mine = [(r, c) for r, c in zip(rows, conditions) if (r.target, _args_key(r.args)) == key]
        first = mine[0][0]
        return DispatchTarget(
            first.target, _or([c for _, c in mine]), dict(first.args), first.row + 1 if first.target in split else None
        )

    if len(targets) == 1:
        one = built(targets[0])
        return DispatchResolution(STATIC if one.condition is None else ONOFF, [one], rows)
    if runtime_dispatch:
        return DispatchResolution(SWITCH, [built(t) for t in targets], rows)
    first = rows[0]
    return DispatchResolution(
        FIRST, [DispatchTarget(first.target, None, dict(first.args))] if first.target else [], rows
    )
