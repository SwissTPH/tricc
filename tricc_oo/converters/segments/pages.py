"""The segment pages and their YAML documents, read by ``YamlStrategy``."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Sequence

import yaml

from tricc_oo.models.base import TriccNull, TriccOperation, TriccOperator, TriccQuantity, TriccReference, TriccStatic

#: the key that marks a segment page built here (the input strategies keep its ``start`` root)
SEGMENT_MARK = "x-tricc-segment"
#: the key of a segment page's instance scope (:attr:`SegmentPage.instance_scope`)
INSTANCE_SCOPE_KEY = "x-tricc-instance-scope"
#: the key of a segment start's relevance: the dispatch condition as an operation tree
#: (:func:`encode_operation`), read back as it is (:func:`decode_operation`), never parsed as CQL
RELEVANCE_KEY = "x-tricc-relevance"


def encode_operation(expr: Any) -> Any:
    """An expression as plain YAML data, read back by :func:`decode_operation` to an equal expression.

    An operation is ``{op, args}`` (``stored: true`` when it retrieves stored data), a reference
    ``{ref}``, a literal ``{value}`` (``{value, unit}`` for a quantity), null ``{null: true}``; a text
    operand (a function name) stays text.

    Raises:
        ValueError: An operand this encoding does not hold (none appears in a dispatch condition).
    """
    if isinstance(expr, TriccOperation):
        out: Dict[str, Any] = {"op": expr.operator.value, "args": [encode_operation(r) for r in expr.reference or []]}
        if expr.retrieves_stored_data:
            out["stored"] = True
        return out
    if isinstance(expr, list):
        return [encode_operation(e) for e in expr]
    if isinstance(expr, TriccQuantity):
        return {"value": expr.value, "unit": expr.unit}
    if isinstance(expr, TriccStatic) and isinstance(expr.value, (str, int, float, bool)):
        return {"value": expr.value}
    if type(expr) is TriccReference:
        return {"ref": expr.value}
    if isinstance(expr, TriccNull):
        return {"null": True}
    if isinstance(expr, (str, int, float, bool)):
        return expr
    raise ValueError(f"E_SEGMENT_RELEVANCE: a segment relevance cannot hold {expr!r}")


def decode_operation(data: Any) -> Any:
    """The expression :func:`encode_operation` wrote."""
    if isinstance(data, list):
        return [decode_operation(d) for d in data]
    if not isinstance(data, dict):
        return data
    if "op" in data:
        op = TriccOperation(TriccOperator(data["op"]), [decode_operation(a) for a in data.get("args") or []])
        op.retrieves_stored_data = bool(data.get("stored"))
        return op
    if "ref" in data:
        return TriccReference(data["ref"])
    if data.get("null"):
        return TriccNull()
    if "unit" in data:
        return TriccQuantity(data["value"], data["unit"])
    return TriccStatic(value=data["value"])


@dataclass
class SegmentPage:
    """One segment page to build."""

    id: str
    number: int
    process: str
    activity: str
    args: Dict[str, Any] = field(default_factory=dict)
    #: the condition the segment runs under (on / off, switch, inline; an operation): the relevance of the
    #: segment page
    relevance: Optional[TriccOperation] = None
    title: Optional[str] = None
    #: the instance the page's call and the activities it reaches take (an inline target after the first:
    #: each target page keeps its own instance of what it reaches); None: the default instance
    instance_scope: Optional[int] = None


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
        if page.relevance is not None:
            start[RELEVANCE_KEY] = encode_operation(page.relevance)
        if page.args:
            goto["args"] = dict(page.args)
        doc: Dict[str, Any] = {
            "id": page.id,
            "title": page.title or page.process.replace("-", " ").capitalize(),
            "name": _yaml_name(page.id),
            "process": page.process,
            SEGMENT_MARK: True,
        }
        if page.instance_scope:
            doc[INSTANCE_SCOPE_KEY] = page.instance_scope
        doc["nodes"] = [start, goto, end]
        doc["edges"] = [
            {"source": start["id"], "target": goto["id"]},
            {"source": goto["id"], "target": end["id"]},
        ]
        docs.append(doc)
    return yaml.safe_dump_all(docs, sort_keys=False, allow_unicode=True) if docs else ""
