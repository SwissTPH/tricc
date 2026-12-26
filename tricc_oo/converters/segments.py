"""Intervention segments and dispatch entries (feature/20261224-dmn-dispatch.md §2.1, §2.2).

An intervention with ``segments:`` lists which activity runs in which process, in order. For each
output being built, before the input strategies read the files:

1. the activity files of the project are scanned (ids, root, labels, the pages they call);
2. every entry gets its process (its own, else its activity's process: the ``process`` of a page rooted
   by ``start``, else its one process label) and its number (:data:`~tricc_oo.visitors.utils.PROCESS_ORDER`
   in hundreds, or the number of a custom process of tricc.yaml ``processes:``; + 1 for each earlier
   entry of the same process);
3. a dispatch entry is resolved (:func:`resolve_entry`, the reference algorithm, tested by
   ``tests/data/dispatch_vectors.json``): its inputs are bound by name and folded for the output, the
   table's rows evaluated, and the entry gives
   - ``static``: one target (or nothing) known at export;
   - ``onoff``: one target, or nothing, chosen by patient data: every output writes the target's row
     condition as the relevance of the segment page (its call and its end);
   - ``switch``: two targets or more chosen by patient data, for an output with the feature
     ``runtime_segment_dispatch``: one segment page per target, each started by its row condition;
   - ``first``: the same, for any other output: the first row left (``W_DISPATCH_FIRST``);
4. one segment page per target is written (YAML, read by ``YamlStrategy``): a main start with the
   entry's process, a Go to the activity with the entry's ``args``, an activity end. Its id is
   ``<intervention>__<number>_<process>``, the same in every build;
5. the files to read are computed: the segments' activities, the activities they reach, and the
   intervention's ``activity:`` list (activities reached otherwise).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import yaml

from tricc_oo.models.base import TriccNull, TriccStatic
from tricc_oo.models.decision_table import EMPTY_CELLS
from tricc_oo.visitors.utils import MAIN_PROCESS, PROCESS_ORDER, all_process_numbers

logger = logging.getLogger("default")

#: the key that marks a segment page built here (the input strategies keep its ``start`` root)
SEGMENT_MARK = "x-tricc-segment"
#: more entries of one process than this is E_SEGMENT_PROCESS_FULL (the numbers stay below the next ten)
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


def is_process_label(label: Any, custom: Optional[Dict[str, int]] = None) -> bool:
    """Whether ``label`` is a process name: a CPG process (a key of ``PROCESS_ORDER``) or a custom process
    of tricc.yaml ``processes:`` (exact match)."""
    return isinstance(label, str) and (label in PROCESS_ORDER or label in (custom or {}))


def process_labels(labels: Iterable[Any], custom: Optional[Dict[str, int]] = None) -> List[str]:
    """The process labels among ``labels``, each once, in order."""
    out: List[str] = []
    for label in labels or ():
        if is_process_label(label, custom) and label not in out:
            out.append(label)
    return out


def activity_labels(raw: Dict[str, Any]) -> List[str]:
    """An activity's labels: ``labels``, then an old ``process`` on the activity, read as a label
    (feature/20261224-dmn-dispatch.md §2.1). The ``process`` of a ``start`` root is the page's process
    (C3), counted here too so that a segment entry may call that page."""
    labels = [str(x).strip() for x in raw.get("labels") or [] if str(x).strip()]
    olds = [raw.get("process")]
    for node in raw.get("nodes") or []:
        if isinstance(node, dict) and node.get("type") == "start":
            olds.append(node.get("process"))
    for old in olds:
        if isinstance(old, str) and old.strip() and old.strip() != MAIN_PROCESS and old.strip() not in labels:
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
    #: the ``process`` of a page rooted by ``start``, as written (C3; None: not written)
    start_process: Optional[str] = None
    #: the names of the parameters the activity declares (``params`` / a draw.io ``parameters`` shape)
    params: List[str] = field(default_factory=list)

    def process_labels(self, custom: Optional[Dict[str, int]] = None) -> List[str]:
        return process_labels(self.labels, custom)

    def page_process(self, custom: Optional[Dict[str, int]] = None) -> Optional[str]:
        """The process of a page rooted by ``start`` (its ``process:``, C3), when it names one."""
        if self.root_type == "start" and is_process_label(self.start_process, custom):
            return self.start_process
        return None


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
            start_process = root_node.get("process") if root == "start" else None
            if root == "start" and not start_process:
                start_process = raw.get("process")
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
                    start_process=str(start_process).strip() if isinstance(start_process, str) else None,
                    params=[str(p["name"]) for p in raw.get("params") or [] if isinstance(p, dict) and p.get("name")],
                )
            )
    return found


def _scan_drawio(path: str, text: str, strategy: str) -> List[ActivityFile]:
    from tricc_oo.converters.drawio_params import PARAM_PREFIX, page_id
    from tricc_oo.parsers.xml import read_drawio, type_name

    found: List[ActivityFile] = []
    try:
        diagrams = read_drawio(text)
    except Exception:  # reported when the file is read
        return found
    for diagram in diagrams:
        root_type, process, links, fields, params = None, None, [], [], []
        for element in diagram.iter():
            kind = _TYPE_ALIASES.get(element.attrib.get(type_name), element.attrib.get(type_name))
            if kind in _ROOT_TYPES and root_type is None:
                root_type = kind
                process = element.attrib.get("process")
            if kind in _FIELD_TYPES and element.attrib.get("name"):
                fields.append(element.attrib["name"])
            if kind == "parameters":
                params += [k[len(PARAM_PREFIX):] for k in element.attrib if k.startswith(PARAM_PREFIX)]
            link = element.attrib.get("link") or ""
            if link.startswith("data:page/id,"):
                links.append(link.split(",", 1)[1])
        labels = [process] if process and process != MAIN_PROCESS else []
        found.append(
            ActivityFile(
                id=page_id(diagram), path=path, strategy=strategy, root_type=root_type,
                title=diagram.attrib.get("name"), labels=labels, links=links, fields=fields,
                start_process=process if root_type == "start" else None, params=params,
            )
        )
    return found


@dataclass
class DuplicateActivity:
    """Two different files that define the same activity id (``W_ACTIVITY_ID_DUPLICATE``)."""

    id: str
    kept: str
    ignored: str

    def message(self) -> str:
        return render("W_ACTIVITY_ID_DUPLICATE", activity=self.id, kept=self.kept, ignored=self.ignored)


def scan_activity_files(
    groups: Sequence[Tuple[str, Sequence[str]]], duplicates: Optional[List[DuplicateActivity]] = None
) -> Dict[str, ActivityFile]:
    """The activities of the files, by id (the first file wins).

    Args:
        groups: ``[(input strategy name, files)]``.
        duplicates: Filled with each id that another file defines again (``W_ACTIVITY_ID_DUPLICATE``).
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
                known = activities.get(activity.id)
                if known is None:
                    activities[activity.id] = activity
                elif duplicates is not None and not _same_file(known.path, activity.path):
                    duplicates.append(DuplicateActivity(activity.id, known.path, activity.path))
    return activities


def _same_file(a: str, b: str) -> bool:
    import os

    return os.path.abspath(a) == os.path.abspath(b)


def merge_activities(
    own: Dict[str, ActivityFile], pool: Dict[str, ActivityFile], duplicates: Optional[List[DuplicateActivity]] = None
) -> Dict[str, ActivityFile]:
    """The intervention's own activities, then the project's others (an own file wins over another file with
    the same id, reported in ``duplicates``)."""
    merged = dict(own)
    for key, value in pool.items():
        known = merged.get(key)
        if known is None:
            merged[key] = value
        elif duplicates is not None and not _same_file(known.path, value.path):
            if not any(d.id == key and {d.kept, d.ignored} == {known.path, value.path} for d in duplicates):
                duplicates.append(DuplicateActivity(key, known.path, value.path))
    return merged


# ---------------------------------------------------------------------- numbering


@dataclass
class NumberedEntry:
    """A ``segments:`` entry with its process and number."""

    index: int
    entry: Any  # TriccSegmentEntry
    process: str
    number: int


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


def _entry_targets(entry: Any, tables: Dict[str, Any]) -> List[Optional[str]]:
    """The activities an entry may call: its activity, or every row target of its dispatch table."""
    if entry.activity:
        return [entry.activity]
    table = tables.get(entry.dispatch)
    if table is None or table.target_index() is None:
        return []
    at = len(table.inputs) + table.target_index()
    return [_target_text(row[at]) if len(row) > at else None for row in table.rules]


def _process_error(where: str, reason: str) -> TriccSegmentError:
    return TriccSegmentError.of("E_SEGMENT_PROCESS", where=where, reason=reason)


def _known_processes(custom: Optional[Dict[str, int]]) -> str:
    names = list(PROCESS_ORDER) + [p for p in (custom or {}) if p not in PROCESS_ORDER]
    return ", ".join(names)


def activity_process(activity: Optional[ActivityFile], custom: Optional[Dict[str, int]] = None) -> List[str]:
    """The processes an activity is meant for: the ``process`` of a page rooted by ``start`` (C3), else its
    process labels."""
    if activity is None:
        return []
    page = activity.page_process(custom)
    return [page] if page else activity.process_labels(custom)


def entry_process(entry: Any, activities: Dict[str, "ActivityFile"], tables: Dict[str, Any], where: str,
                  custom: Optional[Dict[str, int]] = None) -> str:
    """The process of an entry: its own, else its activity's process (for a dispatch, the one process all its
    real targets share, C6).

    Raises:
        TriccSegmentError: ``E_SEGMENT_PROCESS``.
    """
    if entry.process:
        if entry.process == MAIN_PROCESS:
            raise _process_error(where, "main is the root of the process chain, never a segment's process")
        if not is_process_label(entry.process, custom):
            raise _process_error(
                where, f"{entry.process!r} is neither a CPG process nor a process of tricc.yaml processes: "
                f"({_known_processes(custom)})",
            )
        return entry.process
    found: List[str] = []
    for target in _entry_targets(entry, tables):
        for label in activity_process(activities.get(target) if target else None, custom):
            if label not in found:
                found.append(label)
    if len(found) != 1:
        what = "its targets share" if entry.dispatch else "its activity has"
        raise _process_error(
            f"{where} ({entry.target()})",
            "the entry gives no process, and "
            + (f"{what} the process labels {', '.join(found)}" if found else f"{what} no process label"),
        )
    return found[0]


def number_entries(
    intervention: Any, activities: Dict[str, ActivityFile], tables: Dict[str, Any],
    custom: Optional[Dict[str, int]] = None,
) -> List[NumberedEntry]:
    """Every entry with its process and number, in list order: the process's number (CPG in hundreds, custom
    from tricc.yaml ``processes:``), + 1 for each earlier entry of the same process.

    Raises:
        TriccSegmentError: ``E_SEGMENT_PROCESS``, ``E_SEGMENT_PROCESS_FULL``.
    """
    numbers = all_process_numbers(custom)
    counts: Dict[str, int] = {}
    out: List[NumberedEntry] = []
    for i, entry in enumerate(intervention.segments or []):
        where = f"intervention {intervention.id!r} segment {i + 1}"
        process = entry_process(entry, activities, tables, where, custom)
        k = counts.get(process, 0)
        if k >= MAX_ENTRIES_PER_PROCESS:
            raise TriccSegmentError.of(
                "E_SEGMENT_PROCESS_FULL", intervention=intervention.id, process=process,
                first=numbers[process], last=numbers[process] + MAX_ENTRIES_PER_PROCESS - 1,
            )
        counts[process] = k + 1
        out.append(NumberedEntry(index=i, entry=entry, process=process, number=numbers[process] + k))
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


def _shared_args(rows: Sequence[DispatchRow], table_id: str) -> Dict[str, Any]:
    """The ``args.<param>`` values of the rows that call one target, which must agree: the target is one
    segment page, called with one set of arguments.

    Raises:
        TriccSegmentError: ``E_DISPATCH_ARGS``, naming the first row that differs.
    """
    first = rows[0]
    for row in rows[1:]:
        for param in dict.fromkeys([*first.args, *row.args]):
            a, b = first.args.get(param), row.args.get(param)
            if a != b:
                shown = ", ".join("nothing" if v is None else str(v) for v in (a, b))
                raise TriccSegmentError.of(
                    "E_DISPATCH_ARGS", table=table_id,
                    reason=f"rows {first.row + 1} and {row.row + 1} call {first.target!r} with different "
                    f"args.{param} ({shown}); use one row per target, or two targets",
                )
    return dict(first.args)


#: the kinds of :class:`DispatchResolution` (feature/20261224-dmn-dispatch.md §2.2, contract C1, C8)
STATIC, ONOFF, SWITCH, FIRST = "static", "onoff", "switch", "first"


@dataclass
class DispatchTarget:
    """A target the output builds: its activity, the condition it runs under (None: always) and its row's
    ``args.<param>`` values."""

    target: str
    condition: Optional[str] = None
    args: Dict[str, Any] = field(default_factory=dict)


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
            return {"kind": SWITCH, "targets": [t.target for t in self.targets]}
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
    6. The rows left for one ``onoff`` / ``switch`` target must give the same ``args.<param>`` values.

    Raises:
        TriccSegmentError: ``E_CALL_ARG_UNKNOWN``, ``E_DISPATCH_INPUT_UNBOUND``, ``E_STATIC_UNRESOLVED``,
            ``E_DISPATCH_NO_MATCH``, ``E_DISPATCH_ARGS``.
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
    targets = list(dict.fromkeys(r.target for r in rows if r.target))
    if not targets:
        return DispatchResolution(STATIC, [], rows)

    def built(target: str) -> DispatchTarget:
        mine = [(r, c) for r, c in zip(rows, conditions) if r.target == target]
        return DispatchTarget(target, _or([c for _, c in mine]), _shared_args([r for r, _ in mine], table.id))

    if len(targets) == 1:
        one = built(targets[0])
        return DispatchResolution(STATIC if one.condition is None else ONOFF, [one], rows)
    if runtime_dispatch:
        return DispatchResolution(SWITCH, [built(t) for t in targets], rows)
    first = rows[0]
    return DispatchResolution(
        FIRST, [DispatchTarget(first.target, None, dict(first.args))] if first.target else [], rows
    )


# ---------------------------------------------------------------------- the plan


@dataclass
class SegmentPage:
    """One segment page to build."""

    id: str
    number: int
    process: str
    activity: str
    args: Dict[str, Any] = field(default_factory=dict)
    #: the condition the segment runs under (on / off, switch): the relevance of the segment page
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
    """``start`` and every activity its pages call, transitively, in discovery order (a page's Go to / Use
    block may name a block by its name)."""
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


def check_targets(table: Any, activities: Dict[str, ActivityFile], where: str) -> None:
    """Every row target names an activity or block of the project by id (C9), every ``args.<param>`` value a
    parameter its target declares (C12), and the table names no abstract block (C10).

    Raises:
        TriccSegmentError: ``E_DISPATCH_TARGET_UNKNOWN``, ``E_DISPATCH_ARGS``, ``E_DISPATCH_KIND``.
    """
    if table.runtime_abstract:
        # abstract blocks (block-kinds RFC) do not exist yet: no block is one (C10)
        raise TriccSegmentError.of("E_DISPATCH_KIND", where=where, table=table.id, abstract=table.runtime_abstract)
    at = len(table.inputs) + table.target_index()
    args_at = {param: len(table.inputs) + j for param, j in table.args_columns().items()}
    for r, rule in enumerate(table.rules):
        target = _target_text(rule[at]) if at < len(rule) else None
        if target and target not in activities:
            raise TriccSegmentError.of(
                "E_DISPATCH_TARGET_UNKNOWN", where=where, row=r + 1, table=table.id, target=target
            )
        for param, j in args_at.items():
            if _arg_cell(rule[j] if j < len(rule) else None) is None:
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
        if result.kind == FIRST:
            first = rows[0]
            plan.messages.append(("W_DISPATCH_FIRST", render(
                "W_DISPATCH_FIRST", output=output, where=where, rows=", ".join(str(r.row + 1) for r in rows),
                table=table.id, row=first.row + 1, target=first.target or "null",
            )))
        kept = [t.target for t in result.targets]
        left = [t for t in all_targets if t not in kept]
        left_out += left
        if not rows:
            chosen = f"table {table.id!r}: no row, the segment is skipped (on_no_match: skip)"
        else:
            chosen = (f"table {table.id!r} ({result.kind}) " + ("rows " if len(rows) > 1 else "row ")
                      + ", ".join(f"{r.row + 1} ({r.target or 'null'})" for r in rows))
        resolved(where, chosen, left)
        for target in result.targets:
            page_id = base_id if len(result.targets) == 1 else f"{base_id}__{_safe(target.target)}"
            plan.pages.append(SegmentPage(
                id=page_id, number=item.number, process=item.process, activity=target.target,
                args={**dict(entry.args), **target.args}, relevance=target.condition,
                title=activities[target.target].title if target.target in activities else None,
            ))
        if result.kind == SWITCH:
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
    """The segment pages as YAML documents (main start, Go to the activity, activity end).

    A segment that runs under a condition (on / off, switch) has it as the relevance of its start: the
    relevance of the segment page, which gates its call and its end. The process chain waits for a segment
    that ran, and goes on past one that was skipped (its end is never reached, so it stops nothing).
    """
    docs = []
    for page in pages:
        start: Dict[str, Any] = {"id": f"{page.id}__start", "type": "start", "process": page.process}
        goto: Dict[str, Any] = {"id": f"{page.id}__call", "type": "goto", "link": page.activity}
        end: Dict[str, Any] = {"id": f"{page.id}__end", "type": "activity_end"}
        if page.relevance:
            start["relevance"] = page.relevance
        if page.args:
            goto["args"] = dict(page.args)
        docs.append({
            "id": page.id,
            "title": page.title or page.process.replace("-", " ").capitalize(),
            "name": _yaml_name(page.id),
            "process": page.process,
            SEGMENT_MARK: True,
            "nodes": [start, goto, end],
            "edges": [
                {"source": start["id"], "target": goto["id"]},
                {"source": goto["id"], "target": end["id"]},
            ],
        })
    return yaml.safe_dump_all(docs, sort_keys=False, allow_unicode=True) if docs else ""
