"""The process, number and page id of each segment entry."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from tricc_oo.converters.segments.dispatch import _target_text
from tricc_oo.converters.segments.errors import TriccSegmentError
from tricc_oo.converters.segments.scan import ActivityFile, is_process_label
from tricc_oo.visitors.utils import MAIN_PROCESS, PROCESS_ORDER, all_process_numbers

#: more entries of one process than this is E_SEGMENT_PROCESS_FULL (the numbers stay below the next ten)
MAX_ENTRIES_PER_PROCESS = 9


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
