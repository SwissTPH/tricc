"""The segment pages and their YAML documents, read by ``YamlStrategy``."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Sequence

import yaml

#: the key that marks a segment page built here (the input strategies keep its ``start`` root)
SEGMENT_MARK = "x-tricc-segment"
#: the key of a segment page's instance scope (:attr:`SegmentPage.instance_scope`)
INSTANCE_SCOPE_KEY = "x-tricc-instance-scope"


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
        if page.relevance:
            start["relevance"] = page.relevance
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
