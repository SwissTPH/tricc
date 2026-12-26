"""The activities of a project's files: what the planner needs of each, read before the input strategies."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import yaml

from tricc_oo.converters.segments.errors import render
from tricc_oo.visitors.utils import MAIN_PROCESS, PROCESS_ORDER

_ROOT_TYPES = ("start", "activity_start", "block_start")
_TYPE_ALIASES = {"snippet_start": "block_start", "snippet": "block"}
_CALL_TYPES = ("goto", "block")
_FIELD_TYPES = (
    "integer", "decimal", "quantity", "text", "date", "select_one", "select_multiple", "select_yesno",
    "calculate", "add", "count", "diagnosis", "proposed_diagnosis",
)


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


def _text(value: Any) -> Optional[str]:
    return value if isinstance(value, str) else None


def _scan_yaml(path: str, text: str, strategy: str) -> List[ActivityFile]:
    from tricc_oo.strategies.input.yaml import expression_text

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
                    applicability=_text(expression_text(raw.get("applicability"))),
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
                else:
                    _note_duplicate(known, activity, duplicates)
    return activities


def _same_file(a: str, b: str) -> bool:
    return os.path.abspath(a) == os.path.abspath(b)


def _note_duplicate(
    kept: ActivityFile, ignored: ActivityFile, duplicates: Optional[List[DuplicateActivity]]
) -> None:
    """Add the two files of one activity id to ``duplicates``, each pair of different files once."""
    if duplicates is None or _same_file(kept.path, ignored.path):
        return
    if not any(d.id == kept.id and {d.kept, d.ignored} == {kept.path, ignored.path} for d in duplicates):
        duplicates.append(DuplicateActivity(kept.id, kept.path, ignored.path))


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
        else:
            _note_duplicate(known, value, duplicates)
    return merged
