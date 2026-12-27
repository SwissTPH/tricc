"""The plan of an intervention with ``segments:`` for one output: its checks, pages and activities."""

from __future__ import annotations

import logging
import re
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from tricc_oo.converters.segments.dispatch import PER_TARGET, _arg_cell, _target_text, resolve_entry
from tricc_oo.converters.segments.errors import TriccSegmentError, render
from tricc_oo.converters.segments.numbering import _entry_targets, number_entries, segment_page_id
from tricc_oo.converters.segments.pages import SegmentPage, segment_pages_yaml
from tricc_oo.converters.segments.scan import ActivityFile
from tricc_oo.models.base import TriccStatic

logger = logging.getLogger("default")

#: the output feature that writes a choice at run time between segments
RUNTIME_SEGMENT_DISPATCH = "runtime_segment_dispatch"
#: the instance numbers of the inline target pages after the first of their entry start above this one, far
#: from the instances authors write and below the automatic ones of snippets (900000 and up)
INLINE_INSTANCE_BASE = 800


@dataclass
class SegmentPlan:
    """The segment pages and the activities one output builds for an intervention."""

    pages: List[SegmentPage] = field(default_factory=list)
    #: ids of the activities to read: the segments', those they reach, the ``activity:`` list
    activities: List[str] = field(default_factory=list)
    #: ``[(code, message)]``, logged by :func:`plan_segments`
    messages: List[Tuple[str, str]] = field(default_factory=list)

    def yaml_text(self) -> str:
        """The segment pages as YAML documents, read by ``YamlStrategy``."""
        return segment_pages_yaml(self.pages)


def _reach(start: Iterable[str], activities: Dict[str, ActivityFile]) -> List[str]:
    """``start`` and every activity its pages call, transitively, in discovery order (a page's Go to / Use
    block may name a block by its name)."""
    by_name = {a.name: a.id for a in activities.values() if a.root_type == "block_start" and a.name}
    seen: List[str] = []
    todo = deque(s for s in start if s)
    while todo:
        current = todo.popleft()
        current = current if current in activities else by_name.get(current, current)
        if current in seen:
            continue
        seen.append(current)
        activity = activities.get(current)
        if activity is not None:
            todo.extend(activity.links)
    return seen


def _applicable(activity: Optional[ActivityFile], ctx: Any) -> bool:
    """False when the activity's applicability folds to false for this output (§2.2)."""
    if activity is None or not activity.applicability or ctx is None:
        return True
    from tricc_oo.converters.static_functions import TriccStaticError, contains_static_call, fold_expression
    from tricc_oo.converters.cql_to_operation import transform_cql_to_operation

    try:
        parsed = transform_cql_to_operation(activity.applicability, quiet=True)  # None: it does not parse
        if not contains_static_call(parsed):
            return True
        value = fold_expression(parsed, ctx, f"activity {activity.id!r} applicability")
    except (TriccStaticError, NotImplementedError):  # reported when the activity is read
        # NotImplementedError: CQL the visitor does not read ("x" as Quantity)
        return True
    return not (isinstance(value, TriccStatic) and value.value is False)


def check_targets(table: Any, activities: Dict[str, ActivityFile], where: str) -> None:
    """Every row target names an activity or block of the project by id (C9), every ``args.<param>`` value a
    parameter its target declares (C12), and the table names no abstract block (C10).

    Raises:
        TriccSegmentError: ``E_DISPATCH_TARGET_UNKNOWN``, ``E_DISPATCH_ARGS``, ``E_DISPATCH_KIND``.
    """
    if table.runtime_abstract:
        # abstract blocks (block-kinds RFC) do not exist yet: no block is one (C10)
        raise TriccSegmentError.of("E_DISPATCH_KIND", where=where, table=table.id, abstract=table.runtime_abstract)
    for r, rule in enumerate(table.rules):
        target = _target_text(table.rule_target(rule))
        if target and target not in activities:
            raise TriccSegmentError.of(
                "E_DISPATCH_TARGET_UNKNOWN", where=where, row=r + 1, table=table.id, target=target
            )
        for param, cell in table.rule_args(rule).items():
            if _arg_cell(cell) is None:
                continue
            if target is None or param not in activities[target].params:
                raise TriccSegmentError.of(
                    "E_DISPATCH_ARGS", table=table.id,
                    reason=f"row {r + 1} gives args.{param}, and "
                    + (f"{target!r} declares no parameter {param!r}" if target else "it calls nothing"),
                )


def _entry_where(intervention: Any, index: int) -> str:
    return f"intervention {intervention.id!r} segment {index + 1}"


def _check_entries(intervention: Any, activities: Dict[str, ActivityFile], tables: Dict[str, Any]) -> None:
    """Every entry names an activity, or a dispatch table with valid targets, of the project. Checked before
    the processes are derived from them, so that a wrong name is not reported as a missing process.

    Raises:
        TriccSegmentError: ``E_SEGMENT_ENTRY``, ``E_DISPATCH_TABLE_UNKNOWN``, and those of
            :func:`check_targets`.
    """
    for i, entry in enumerate(intervention.segments or []):
        where = _entry_where(intervention, i)
        if entry.activity:
            if entry.activity not in activities:
                raise TriccSegmentError.of(
                    "E_SEGMENT_ENTRY", where=where, reason=f"no activity {entry.activity!r} in the project"
                )
            continue
        table = tables.get(entry.dispatch)
        if table is None or not table.is_dispatch:
            known = ", ".join(sorted(t for t, v in tables.items() if v.is_dispatch)) or "none"
            raise TriccSegmentError.of("E_DISPATCH_TABLE_UNKNOWN", where=where, table=entry.dispatch, known=known)
        check_targets(table, activities, where)


def check_mixed(intervention: Any, explicit: Iterable[str], activities: Dict[str, ActivityFile],
                tables: Dict[str, Any]) -> None:
    """``E_SEGMENT_MIXED``: a page rooted by ``start`` in the ``activity:`` list that no entry runs (C4).

    A ``start`` root of an activity an entry runs is read as ``activity_start``.
    """
    targets = {t for entry in intervention.segments or [] for t in _entry_targets(entry, tables) if t}
    for activity_id in explicit:
        activity = activities.get(activity_id)
        if activity is not None and activity.root_type == "start" and activity_id not in targets:
            raise TriccSegmentError.of("E_SEGMENT_MIXED", intervention=intervention.id, activity=activity_id)


def _safe(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", text)


def _page_id(base_id: str, target: Any, count: int) -> str:
    """The page id of one target of an entry: the entry's id when it builds one page, else
    ``<entry id>__<activity>``, and ``__r<row>`` when rows call that activity with different arguments."""
    if count == 1:
        return base_id
    page_id = f"{base_id}__{_safe(target.target)}"
    return f"{page_id}__r{target.row}" if target.row is not None else page_id


def _check_page_ids(pages: Sequence[SegmentPage], where: str) -> None:
    """The pages of one entry have different ids (:func:`_safe` may write two targets alike).

    Raises:
        TriccSegmentError: ``E_SEGMENT_ENTRY``, naming both targets.
    """
    seen: Dict[str, str] = {}
    for page in pages:
        other = seen.setdefault(page.id, page.activity)
        if other != page.activity:
            raise TriccSegmentError.of(
                "E_SEGMENT_ENTRY", where=where,
                reason=f"the targets {other!r} and {page.activity!r} give the same segment page id {page.id!r}; "
                "rename one of the activities",
            )


def plan_segments(
    intervention: Any,
    activities: Dict[str, ActivityFile],
    tables: Dict[str, Any],
    ctx: Any,
    runtime_dispatch: bool,
    explicit: Sequence[str] = (),
    output: str = "",
    custom: Optional[Dict[str, int]] = None,
) -> SegmentPlan:
    """The segment pages and activities one output builds for an intervention with ``segments:``.

    Args:
        intervention: The ``TriccInterventionConfig`` (``segments`` set).
        activities: The project's activities by id (:func:`scan_activity_files`).
        tables: The project's decision tables by id.
        ctx: The output's ``StaticContext``.
        runtime_dispatch: Whether the output has the feature ``runtime_segment_dispatch``.
        explicit: The ids of the activities of the intervention's ``activity:`` list.
        output: The output strategy name, for messages.
        custom: The custom processes of tricc.yaml ``processes:``, by number.

    Raises:
        TriccSegmentError: ``E_SEGMENT_*``, ``E_DISPATCH_*``, ``E_CALL_ARG_UNKNOWN``, ``E_STATIC_UNRESOLVED``.
    """
    plan = SegmentPlan()
    _check_entries(intervention, activities, tables)
    check_mixed(intervention, explicit, activities, tables)
    numbered = number_entries(intervention, activities, tables, custom)
    left_out: List[str] = []
    scopes = 0

    def resolved(where: str, chosen: str, left: Iterable[str]) -> None:
        plan.messages.append(("I_DISPATCH_RESOLVED", render(
            "I_DISPATCH_RESOLVED", output=output, where=where, chosen=chosen,
            left=", ".join(dict.fromkeys(left)) or "nothing",
        )))

    for item in numbered:
        entry = item.entry
        where = _entry_where(intervention, item.index)
        base_id = segment_page_id(intervention.id, item.number, item.process)
        if entry.activity:
            if not _applicable(activities[entry.activity], ctx):
                resolved(where, "no segment (its applicability is false for this output)", [entry.activity])
                left_out.append(entry.activity)
                continue
            plan.pages.append(SegmentPage(id=base_id, number=item.number, process=item.process,
                                          activity=entry.activity, args=dict(entry.args),
                                          title=activities[entry.activity].title))
            continue
        table = tables[entry.dispatch]
        all_targets = [t for t in _entry_targets(entry, tables) if t]
        unavailable = [t for t in dict.fromkeys(all_targets) if not _applicable(activities.get(t), ctx)]
        result = resolve_entry(table, entry.inputs, ctx, runtime_dispatch, where, unavailable)
        rows = result.rows
        if unavailable:
            resolved(where, f"table {table.id!r}: target(s) whose applicability is false for this output call "
                     "nothing", unavailable)
        kept = list(dict.fromkeys(t.target for t in result.targets))
        left = [t for t in all_targets if t not in kept]
        left_out += left
        if not rows:
            chosen = f"table {table.id!r}: no row, the segment is skipped (on_no_match: skip)"
        else:
            chosen = (f"table {table.id!r} ({result.kind}) " + ("rows " if len(rows) > 1 else "row ")
                      + ", ".join(f"{r.row + 1} ({r.target or 'null'})" for r in rows))
        resolved(where, chosen, left)
        pages = [
            SegmentPage(
                id=_page_id(base_id, target, len(result.targets)),
                number=item.number, process=item.process, activity=target.target,
                args={**dict(entry.args), **target.args}, relevance=target.condition,
                title=activities[target.target].title if target.target in activities else None,
            )
            for target in result.targets
        ]
        _check_page_ids(pages, where)
        if result.kind in PER_TARGET:
            # each target page after the first keeps its own instance of every activity it reaches, so
            # that an activity two targets reach is asked in each, under that target's relevance (one shared
            # instance would wait for both targets, which never both run)
            for page in pages[1:]:
                scopes += 1
                page.instance_scope = INLINE_INSTANCE_BASE + scopes
        plan.pages += pages
        if result.kind in PER_TARGET:
            _warn_provides(plan, kept, activities, where, output, table.id)
    reached = _reach([p.activity for p in plan.pages] + list(explicit), activities)
    plan.activities = [a for a in reached if a in activities]
    only_left = [a for a in _reach(left_out, activities) if a not in reached and a in activities]
    if only_left:
        resolved(f"intervention {intervention.id!r}", "activities reached only from the targets left out are not "
                 "built", only_left)
    for code, message in plan.messages:
        (logger.warning if code.startswith("W_") else logger.info)(f"{code}: {message}")
    return plan


def _warn_provides(plan: SegmentPlan, targets: List[str], activities: Dict[str, ActivityFile], where: str,
                   output: str, table: str) -> None:
    """``W_DISPATCH_PROVIDES``: per target of a switch or an inline dispatch, the concepts the other targets
    ask and it does not."""
    asked = {t: {f for a in _reach([t], activities) if a in activities for f in activities[a].fields} for t in targets}
    missing = {}
    for target in targets:
        others = set().union(*(asked[o] for o in targets if o != target)) if len(targets) > 1 else set()
        gap = sorted(others - asked[target])
        if gap:
            missing[target] = gap
    if missing:
        plan.messages.append(("W_DISPATCH_PROVIDES", render(
            "W_DISPATCH_PROVIDES", output=output, where=where, table=table,
            missing="; ".join(f"{t}: {', '.join(g)}" for t, g in missing.items()),
        )))
