"""Intervention segments and dispatch entries (feature/20261224-dmn-dispatch.md §2.1, §2.2).

An intervention with ``segments:`` lists which activity runs in which process, in order. For each
output being built, before the input strategies read the files:

1. the activity files of the project are scanned (ids, root, labels, the pages they call);
2. every entry gets its process (its own, else the activity's one process label) and its number
   (:data:`~tricc_oo.visitors.utils.PROCESS_ORDER`, + 1 for each earlier entry of the same process);
3. a dispatch entry is resolved: its inputs are bound by name and folded for the output, the table's
   rows evaluated, and the entry replaced by the chosen target (or dropped: no row with
   ``on_no_match: skip``, a ``null`` target). When patient data leaves several rows, an output with the
   feature ``runtime_segment_dispatch`` gets one segment page per remaining target, each started by
   its row condition; any other output takes the first row left (``W_DISPATCH_FIRST``);
4. one segment page per entry is written (YAML, read by ``YamlStrategy``): a main start with the
   entry's process, a Go to the activity with the entry's ``args``, an activity end. Its id is
   ``<intervention>__<number>_<process>``, the same in every build;
5. the files to read are computed: the segments' activities, the activities they reach, and the
   intervention's ``activity:`` list (activities reached otherwise).
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import yaml

from tricc_oo.models.base import TriccNull, TriccStatic
from tricc_oo.visitors.utils import PROCESS_ORDER

logger = logging.getLogger("default")

#: the key that marks a segment page built here (the input strategies keep its ``start`` root)
SEGMENT_MARK = "x-tricc-segment"
#: more entries of one process than this is E_SEGMENT_PROCESS_FULL (the numbers stay in the process's ten)
MAX_ENTRIES_PER_PROCESS = 9
#: the output feature that writes a choice at run time between segments
RUNTIME_SEGMENT_DISPATCH = "runtime_segment_dispatch"

_ROOT_TYPES = ("start", "activity_start", "block_start")
_TYPE_ALIASES = {"snippet_start": "block_start", "snippet": "block"}
_CALL_TYPES = ("goto", "block")
_FIELD_TYPES = (
    "integer", "decimal", "quantity", "text", "date", "select_one", "select_multiple", "select_yesno",
    "calculate", "add", "count", "diagnosis", "proposed_diagnosis",
)


def render(code: str, **values: Any) -> str:
    """A message of ``tricc_oo/lang/errors.json`` for the export (shared with DrawTRICC)."""
    from tricc_oo.converters.lang_data import render_message

    return render_message(code, "export", **values)


class TriccSegmentError(ValueError):
    """An intervention's segments that cannot be built.

    Attributes:
        code: ``E_SEGMENT_*`` / ``E_DISPATCH_*``.
        message: The message without the code.
    """

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message

    @classmethod
    def of(cls, code: str, **values: Any) -> "TriccSegmentError":
        """The error with its ``errors.json`` message."""
        return cls(code, render(code, **values))


def is_process_label(label: Any) -> bool:
    """Whether ``label`` is a CPG process name (a key of ``PROCESS_ORDER``, exact match)."""
    return isinstance(label, str) and label in PROCESS_ORDER


def process_labels(labels: Iterable[Any]) -> List[str]:
    """The process labels among ``labels``, each once, in order."""
    out: List[str] = []
    for label in labels or ():
        if is_process_label(label) and label not in out:
            out.append(label)
    return out


def activity_labels(raw: Dict[str, Any]) -> List[str]:
    """An activity's labels: ``labels``, then an old ``process`` (on the activity or its root), read as a
    label (feature/20261224-dmn-dispatch.md §2.1)."""
    labels = [str(x).strip() for x in raw.get("labels") or [] if str(x).strip()]
    olds = [raw.get("process")]
    for node in raw.get("nodes") or []:
        if isinstance(node, dict) and node.get("type") == "start":
            olds.append(node.get("process"))
    for old in olds:
        if isinstance(old, str) and old.strip() and old.strip() != "main" and old.strip() not in labels:
            labels.append(old.strip())
    return labels


# ---------------------------------------------------------------------- scanning the activity files


@dataclass
class ActivityFile:
    """What the planner needs of one activity (a YAML document or a draw.io page)."""

    id: str
    path: str
    strategy: str
    root_type: Optional[str] = None
    title: Optional[str] = None
    name: Optional[str] = None
    labels: List[str] = field(default_factory=list)
    #: ``link`` of the Go to / Use block nodes (ids or block names)
    links: List[str] = field(default_factory=list)
    #: names of the questions and calculates
    fields: List[str] = field(default_factory=list)
    applicability: Optional[str] = None

    @property
    def process_labels(self) -> List[str]:
        return process_labels(self.labels)


def _scan_yaml(path: str, text: str, strategy: str) -> List[ActivityFile]:
    found: List[ActivityFile] = []
    try:
        docs = list(yaml.safe_load_all(text))
    except yaml.YAMLError:
        return found  # reported when the file is read
    for doc in docs:
        for raw in doc if isinstance(doc, list) else [doc]:
            if not isinstance(raw, dict) or not isinstance(raw.get("id"), str):
                continue
            nodes = [n for n in raw.get("nodes") or [] if isinstance(n, dict)]
            types = [_TYPE_ALIASES.get(n.get("type"), n.get("type")) for n in nodes]
            root = next((t for t in types if t in _ROOT_TYPES), None)
            root_node = next((n for n, t in zip(nodes, types) if t in _ROOT_TYPES), {})
            found.append(
                ActivityFile(
                    id=raw["id"],
                    path=path,
                    strategy=strategy,
                    root_type=root,
                    title=raw.get("title") if isinstance(raw.get("title"), str) else None,
                    name=root_node.get("name") if root == "block_start" else raw.get("name"),
                    labels=activity_labels(raw),
                    links=[str(n["link"]) for n, t in zip(nodes, types) if t in _CALL_TYPES and n.get("link")],
                    fields=[str(n["name"]) for n, t in zip(nodes, types) if t in _FIELD_TYPES and n.get("name")],
                    applicability=raw.get("applicability") if isinstance(raw.get("applicability"), str) else None,
                )
            )
    return found


def _scan_drawio(path: str, text: str, strategy: str) -> List[ActivityFile]:
    from tricc_oo.converters.drawio_params import page_id
    from tricc_oo.parsers.xml import read_drawio, type_name

    found: List[ActivityFile] = []
    try:
        diagrams = read_drawio(text)
    except Exception:  # reported when the file is read
        return found
    for diagram in diagrams:
        root_type, process, links, fields = None, None, [], []
        for element in diagram.iter():
            kind = _TYPE_ALIASES.get(element.attrib.get(type_name), element.attrib.get(type_name))
            if kind in _ROOT_TYPES and root_type is None:
                root_type = kind
                process = element.attrib.get("process")
            if kind in _FIELD_TYPES and element.attrib.get("name"):
                fields.append(element.attrib["name"])
            link = element.attrib.get("link") or ""
            if link.startswith("data:page/id,"):
                links.append(link.split(",", 1)[1])
        labels = [process] if process and process != "main" else []
        found.append(
            ActivityFile(
                id=page_id(diagram), path=path, strategy=strategy, root_type=root_type,
                title=diagram.attrib.get("name"), labels=labels, links=links, fields=fields,
            )
        )
    return found


def scan_activity_files(groups: Sequence[Tuple[str, Sequence[str]]]) -> Dict[str, ActivityFile]:
    """The activities of the files, by id (the first file wins).

    Args:
        groups: ``[(input strategy name, files)]``.
    """
    activities: Dict[str, ActivityFile] = {}
    for strategy, files in groups:
        for path in files:
            try:
                with open(path, encoding="utf-8") as handle:
                    text = handle.read()
            except OSError:
                continue
            lowered = path.lower()
            if lowered.endswith((".yaml", ".yml")):
                scanned = _scan_yaml(path, text, strategy)
            elif lowered.endswith(".drawio") or lowered.endswith(".xml"):
                scanned = _scan_drawio(path, text, strategy)
            else:
                scanned = []
            for activity in scanned:
                activities.setdefault(activity.id, activity)
    return activities


# ---------------------------------------------------------------------- numbering


@dataclass
class NumberedEntry:
    """A ``segments:`` entry with its process and number."""

    index: int
    entry: Any  # TriccSegmentEntry
    process: str
    number: int


def _entry_targets(entry: Any, tables: Dict[str, Any]) -> List[Optional[str]]:
    """The activities an entry may call: its activity, or every row target of its dispatch table."""
    if entry.activity:
        return [entry.activity]
    table = tables.get(entry.dispatch)
    if table is None:
        return []
    at = table.target_index()
    return [_target_text(row[len(table.inputs) + at]) if len(row) > len(table.inputs) + at else None
            for row in table.rules]


def _target_text(cell: Any) -> Optional[str]:
    text = str(cell).strip()
    return None if text in ("", "null", "-") else text


def entry_process(entry: Any, activities: Dict[str, "ActivityFile"], tables: Dict[str, Any], where: str) -> str:
    """The process of an entry: its own, else its activity's one process label (for a dispatch, the one
    process label its targets share).

    Raises:
        TriccSegmentError: ``E_SEGMENT_PROCESS``.
    """
    if entry.process:
        if entry.process not in PROCESS_ORDER:
            raise TriccSegmentError.of(
                "E_SEGMENT_PROCESS", where=where,
                reason=f"{entry.process!r} is not a CPG process ({', '.join(PROCESS_ORDER)})",
            )
        return entry.process
    found: List[str] = []
    for target in _entry_targets(entry, tables):
        activity = activities.get(target) if target else None
        for label in activity.process_labels if activity else []:
            if label not in found:
                found.append(label)
    if len(found) != 1:
        raise TriccSegmentError.of(
            "E_SEGMENT_PROCESS", where=f"{where} ({entry.target()})",
            reason="the entry gives no process, and its "
            + (f"activity has the process labels {', '.join(found)}" if found else "activity has no process label"),
        )
    return found[0]


def number_entries(
    intervention: Any, activities: Dict[str, ActivityFile], tables: Dict[str, Any]
) -> List[NumberedEntry]:
    """Every entry with its process and number, in list order.

    Raises:
        TriccSegmentError: ``E_SEGMENT_PROCESS``, ``E_SEGMENT_PROCESS_FULL``.
    """
    counts: Dict[str, int] = {}
    out: List[NumberedEntry] = []
    for i, entry in enumerate(intervention.segments or []):
        where = f"intervention {intervention.id!r} segment {i + 1}"
        process = entry_process(entry, activities, tables, where)
        k = counts.get(process, 0)
        if k >= MAX_ENTRIES_PER_PROCESS:
            raise TriccSegmentError.of(
                "E_SEGMENT_PROCESS_FULL", intervention=intervention.id, process=process,
                first=PROCESS_ORDER[process], last=PROCESS_ORDER[process] + MAX_ENTRIES_PER_PROCESS - 1,
            )
        counts[process] = k + 1
        out.append(NumberedEntry(index=i, entry=entry, process=process, number=PROCESS_ORDER[process] + k))
    return out


def segment_page_id(intervention_id: str, number: int, process: str) -> str:
    """``<intervention>__<number>_<process>``: the same in every build."""
    return f"{intervention_id}__{number}_{process}"


# ---------------------------------------------------------------------- dispatch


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
    if isinstance(value, (int, float)):
        return str(int(value)) if isinstance(value, float) and value.is_integer() else str(value)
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
    expression, an unbound one its column concept; an unbound input with no concept has no value
    (``W_PARAM_NO_VALUE``, read as null).

    Raises:
        TriccSegmentError: ``E_CALL_ARG_UNKNOWN`` for a name that is no input of the table.
    """
    names = [c.name for c in table.inputs]
    bound: List[Optional[str]] = [None] * len(names)
    given = [False] * len(names)
    for key, value in (inputs or {}).items():
        at = next((i for i, n in enumerate(names) if n == key), None)
        if at is None:
            at = next((i for i, n in enumerate(names) if n.lower() == str(key).lower()), None)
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
            logger.warning(f"W_PARAM_NO_VALUE: {where}: input {column.name!r} of table {table.id!r} has no value")
            bound[i] = "null"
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
                target=row.outputs[at],
                condition=" and ".join(conditions) if conditions else None,
                args={param: row.outputs[j] for param, j in args_at.items() if row.outputs[j] not in (None, "")},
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


# ---------------------------------------------------------------------- the plan


@dataclass
class SegmentPage:
    """One segment page to build."""

    id: str
    number: int
    process: str
    activity: str
    args: Dict[str, Any] = field(default_factory=dict)
    relevance: Optional[str] = None
    title: Optional[str] = None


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
    """``start`` and every activity its pages call, transitively, in discovery order."""
    by_name = {a.name: a.id for a in activities.values() if a.root_type == "block_start" and a.name}
    seen: List[str] = []
    todo = [s for s in start if s]
    while todo:
        current = todo.pop(0)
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
    from tricc_oo.converters.static_functions import TriccStaticError, contains_static_call, fold_text
    from tricc_oo.converters.cql_to_operation import transform_cql_to_operation

    try:
        if not contains_static_call(transform_cql_to_operation(activity.applicability, quiet=True)):
            return True
        value = fold_text(activity.applicability, ctx, f"activity {activity.id!r} applicability")
    except (TriccStaticError, Exception):  # reported when the activity is read
        return True
    return not (isinstance(value, TriccStatic) and value.value is False)


def _check_targets(table: Any, activities: Dict[str, ActivityFile], where: str) -> None:
    by_name = {a.name for a in activities.values() if a.root_type == "block_start" and a.name}
    at = len(table.inputs) + table.target_index()
    for r, rule in enumerate(table.rules):
        target = _target_text(rule[at]) if at < len(rule) else None
        if target and target not in activities and target not in by_name:
            raise TriccSegmentError.of(
                "E_DISPATCH_TARGET_UNKNOWN", where=where, row=r + 1, table=table.id, target=target
            )
    if table.runtime_abstract:
        # abstract blocks (block-kinds RFC) do not exist yet: no block is one
        raise TriccSegmentError.of("E_DISPATCH_KIND", where=where, table=table.id, abstract=table.runtime_abstract)


def check_mixed(intervention: Any, explicit: Iterable[str], activities: Dict[str, ActivityFile],
                tables: Dict[str, Any]) -> None:
    """``E_SEGMENT_MIXED``: a page rooted by ``start`` in the ``activity:`` list that no entry calls.

    A ``start`` root of an activity an entry calls is read as ``activity_start``.
    """
    targets = {t for entry in intervention.segments or [] for t in _entry_targets(entry, tables) if t}
    for activity_id in explicit:
        activity = activities.get(activity_id)
        if activity is not None and activity.root_type == "start" and activity_id not in targets:
            raise TriccSegmentError.of("E_SEGMENT_MIXED", intervention=intervention.id, activity=activity_id)


def plan_segments(
    intervention: Any,
    activities: Dict[str, ActivityFile],
    tables: Dict[str, Any],
    ctx: Any,
    runtime_dispatch: bool,
    explicit: Sequence[str] = (),
    output: str = "",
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

    Raises:
        TriccSegmentError: ``E_SEGMENT_*``, ``E_DISPATCH_*``, ``E_CALL_ARG_UNKNOWN``, ``E_STATIC_UNRESOLVED``.
    """
    plan = SegmentPlan()
    check_mixed(intervention, explicit, activities, tables)
    numbered = number_entries(intervention, activities, tables)
    left_out: List[str] = []
    for item in numbered:
        entry = item.entry
        where = f"intervention {intervention.id!r} segment {item.index + 1}"
        base_id = segment_page_id(intervention.id, item.number, item.process)
        if entry.activity:
            if entry.activity not in activities:
                raise TriccSegmentError.of(
                    "E_SEGMENT_ENTRY", where=where, reason=f"no activity {entry.activity!r} in the project"
                )
            if not _applicable(activities[entry.activity], ctx):
                plan.messages.append(("I_DISPATCH_RESOLVED", render(
                    "I_DISPATCH_RESOLVED", output=output, where=where,
                    chosen="no segment (its applicability is false for this output)", left=entry.activity,
                )))
                left_out.append(entry.activity)
                continue
            plan.pages.append(SegmentPage(id=base_id, number=item.number, process=item.process,
                                          activity=entry.activity, args=dict(entry.args),
                                          title=activities[entry.activity].title))
            continue
        table = tables.get(entry.dispatch)
        if table is None or not table.is_dispatch:
            known = ", ".join(sorted(t for t, v in tables.items() if v.is_dispatch)) or "none"
            raise TriccSegmentError.of("E_DISPATCH_TABLE_UNKNOWN", where=where, table=entry.dispatch, known=known)
        _check_targets(table, activities, where)
        bound = bind_dispatch_inputs(table, entry.inputs, where)
        rows = resolve_dispatch(table, bound, ctx, where)
        all_targets = [t for t in _entry_targets(entry, tables) if t]
        if not rows:
            if table.on_no_match == "error":
                raise TriccSegmentError.of(
                    "E_DISPATCH_NO_MATCH", where=where, table=table.id, output=ctx.key if ctx else output
                )
            plan.messages.append(("I_DISPATCH_RESOLVED", render(
                "I_DISPATCH_RESOLVED", output=output, where=where,
                chosen=f"table {table.id!r}: no row, the segment is skipped (on_no_match: skip)",
                left=", ".join(dict.fromkeys(all_targets)) or "nothing",
            )))
            left_out += all_targets
            continue
        # patient data leaves a choice: several rows, or one row that holds only under a condition
        runtime = len(rows) > 1 or rows[0].condition is not None
        if runtime and not runtime_dispatch:
            plan.messages.append(("W_DISPATCH_FIRST", render(
                "W_DISPATCH_FIRST", output=output, where=where, rows=", ".join(str(r.row + 1) for r in rows),
                table=table.id, row=rows[0].row + 1, target=rows[0].target or "null",
            )))
            rows = rows[:1]
            rows[0].condition = None
        conditions = exclusive_conditions(rows, table.hit_policy) if runtime and runtime_dispatch else [None]
        chosen = [(row, cond) for row, cond in zip(rows, conditions) if row.target]
        kept = [row.target for row, _ in chosen]
        left = [t for t in all_targets if t not in kept]
        left_out += left
        plan.messages.append(("I_DISPATCH_RESOLVED", render(
            "I_DISPATCH_RESOLVED", output=output, where=where,
            chosen=f"table {table.id!r} " + ("rows " if len(rows) > 1 else "row ")
            + ", ".join(f"{r.row + 1} ({r.target or 'null'})" for r in rows),
            left=", ".join(dict.fromkeys(left)) or "nothing",
        )))
        for row, condition in chosen:
            page_id = base_id if len(chosen) == 1 else f"{base_id}__{re.sub(r'[^A-Za-z0-9_-]', '_', row.target)}"
            plan.pages.append(SegmentPage(
                id=page_id, number=item.number, process=item.process, activity=row.target,
                args={**dict(entry.args), **row.args}, relevance=condition,
                title=activities[row.target].title if row.target in activities else None,
            ))
        if len(chosen) > 1:
            _warn_provides(plan, kept, activities, where, output, table.id)
    reached = _reach([p.activity for p in plan.pages] + list(explicit), activities)
    plan.activities = [a for a in reached if a in activities]
    only_left = [a for a in _reach(left_out, activities) if a not in reached and a in activities]
    if only_left:
        plan.messages.append(("I_DISPATCH_RESOLVED", render(
            "I_DISPATCH_RESOLVED", output=output, where=f"intervention {intervention.id!r}",
            chosen="activities reached only from the targets left out are not built", left=", ".join(only_left),
        )))
    for code, message in plan.messages:
        (logger.warning if code.startswith("W_") else logger.info)(f"{code}: {message}")
    return plan


def _warn_provides(plan: SegmentPlan, targets: List[str], activities: Dict[str, ActivityFile], where: str,
                   output: str, table: str) -> None:
    """``W_DISPATCH_PROVIDES``: per target, the concepts the other targets ask and it does not."""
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


# ---------------------------------------------------------------------- the pages


def _yaml_name(page_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]", "_", page_id)


def segment_pages_yaml(pages: Sequence[SegmentPage]) -> str:
    """The segment pages as YAML documents (main start, Go to the activity, activity end)."""
    docs = []
    for page in pages:
        start: Dict[str, Any] = {"id": f"{page.id}__start", "type": "start", "process": page.process}
        if page.relevance:
            start["relevance"] = page.relevance
        goto: Dict[str, Any] = {"id": f"{page.id}__call", "type": "goto", "link": page.activity}
        if page.args:
            goto["args"] = dict(page.args)
        docs.append({
            "id": page.id,
            "title": page.title or page.process.replace("-", " ").capitalize(),
            "name": _yaml_name(page.id),
            "process": page.process,
            SEGMENT_MARK: True,
            "nodes": [start, goto, {"id": f"{page.id}__end", "type": "activity_end"}],
            "edges": [
                {"source": start["id"], "target": goto["id"]},
                {"source": goto["id"], "target": f"{page.id}__end"},
            ],
        })
    return yaml.safe_dump_all(docs, sort_keys=False, allow_unicode=True) if docs else ""


def virtual_segment_path(project_root: str, intervention_id: str) -> str:
    """The name the segment pages are read under (no file is written)."""
    return os.path.join(project_root or ".", ".tricc-segments", f"{intervention_id}.segments.yaml")
