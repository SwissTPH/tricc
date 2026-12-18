"""Static UAT checks on a built FHIR / OpenSRP package.

Each check reads the exported files (Questionnaires, CQL, PlanDefinitions) the way a
runtime would and returns ``Finding``s for what would silently misbehave on device: an
expression reading an item that is not in its own response, a code that is not an
option of the question, a CQL identifier with no ``define``. None of them needs the
TRICC model, so they also run on a package built by another TRICC version.
"""

from __future__ import annotations

import glob
import json
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterator, List, Optional, Tuple

EXT = "http://hl7.org/fhir/uv/sdc/StructureDefinition/"
CQF_LIBRARY = "http://hl7.org/fhir/StructureDefinition/cqf-library"
SINGLETON_EXPRESSIONS = ("calculatedExpression", "initialExpression", "enableWhenExpression")

_ITEM_CHAIN = re.compile(r"%resource((?:\.item\.where\(linkId='[^']+'\))+)")
_LINK_ID = re.compile(r"linkId='([^']+)'")
_CODE_MEMBER = re.compile(r"linkId='([^']+)'\)\.answer\.where\(\$this\.value\.code\s*=\s*'([^']+)'\)")
# A coded answer compared with a Boolean is always false (or empty).
_CODE_VS_BOOLEAN = re.compile(r"\.value\.code(?:\.where\(\$this\s*=\s*(?:true|false)\)|\s*!?=\s*(?:true|false)\b)")
_DOUBLE_VALUE = ".value.where($this.exists()).value"
_CQL_LIBRARY = re.compile(r"^library\s+\"?([\w\-.]+)\"?", re.M)
_CQL_DEFINE = re.compile(r"^define\s+(?:(?:public|private)\s+)?(?:function\s+)?\"?([^\"\s:(]+)\"?", re.M)


@dataclass(frozen=True)
class Finding:
    check: str
    resource: str
    link_id: str
    message: str

    def __str__(self) -> str:
        return f"[{self.check}] {self.resource} {self.link_id}: {self.message}"


@dataclass
class Package:
    """The files of one exported package (``<out>/<package>/``)."""

    root: str
    questionnaires: Dict[str, dict] = field(default_factory=dict)
    cql: Dict[str, str] = field(default_factory=dict)
    plan_definitions: Dict[str, dict] = field(default_factory=dict)

    @classmethod
    def load(cls, root: str) -> "Package":
        pkg = cls(root)
        for path in sorted(glob.glob(os.path.join(root, "questionnaire", "*.json"))):
            with open(path, encoding="utf-8") as f:
                q = json.load(f)
            pkg.questionnaires[q.get("name") or q.get("id") or os.path.basename(path)] = q
        for path in sorted(glob.glob(os.path.join(root, "library", "*.cql"))):
            with open(path, encoding="utf-8") as f:
                text = f.read()
            m = _CQL_LIBRARY.search(text)
            pkg.cql[m.group(1) if m else os.path.basename(path)] = text
        for path in sorted(glob.glob(os.path.join(root, "plan-definition", "*.json"))):
            with open(path, encoding="utf-8") as f:
                pd = json.load(f)
            pkg.plan_definitions[pd.get("name") or pd.get("id") or os.path.basename(path)] = pd
        return pkg


def walk_items(items, prefix: Tuple[str, ...] = ()) -> Iterator[Tuple[Tuple[str, ...], dict]]:
    """``(root-to-item linkId path, item)`` for every item, depth first."""
    for item in items or []:
        path = prefix + (item.get("linkId", ""),)
        yield path, item
        yield from walk_items(item.get("item"), path)


def item_expressions(item: dict) -> Iterator[Tuple[str, dict]]:
    """``(extension name, Expression)`` for the item's expression extensions."""
    for ext in item.get("extension") or []:
        expression = ext.get("valueExpression")
        if expression:
            yield ext.get("url", "").rsplit("/", 1)[-1], expression
        for sub in ext.get("extension") or []:  # e.g. answerOptionsToggleExpression.expression
            if sub.get("valueExpression"):
                yield ext.get("url", "").rsplit("/", 1)[-1], sub["valueExpression"]


def _fhirpath(item: dict) -> Iterator[Tuple[str, str]]:
    for name, expression in item_expressions(item):
        if expression.get("language") == "text/fhirpath" and expression.get("expression"):
            yield name, expression["expression"]


def check_unique_link_ids(name: str, q: dict, pkg: Package) -> List[Finding]:
    counts = Counter(path[-1] for path, _ in walk_items(q.get("item")))
    return [Finding("unique-linkid", name, lid, f"{n} items share this linkId") for lid, n in counts.items() if n > 1]


def check_singleton_expressions(name: str, q: dict, pkg: Package) -> List[Finding]:
    found = []
    for path, item in walk_items(q.get("item")):
        counts = Counter(n for n, _ in item_expressions(item) if n.endswith(SINGLETON_EXPRESSIONS))
        found += [Finding("singleton-expression", name, path[-1], f"{n}x {e}") for e, n in counts.items() if n > 1]
    return found


def check_item_paths(name: str, q: dict, pkg: Package) -> List[Finding]:
    """Every ``%resource.item.where(linkId=…)…`` chain must exist in this Questionnaire.

    A response only holds its own Questionnaire's items: a chain naming an item of
    another Questionnaire, or the right item under the wrong parent, is always empty.
    """
    paths = {path for path, _ in walk_items(q.get("item"))}
    by_id: Dict[str, List[Tuple[str, ...]]] = {}
    for path in paths:
        by_id.setdefault(path[-1], []).append(path)
    found = []
    for path, item in walk_items(q.get("item")):
        for ext, expression in _fhirpath(item):
            for chain_text in {m.group(1) for m in _ITEM_CHAIN.finditer(expression)}:
                chain = tuple(_LINK_ID.findall(chain_text))
                if chain in paths:
                    continue
                real = by_id.get(chain[-1])
                where = (
                    "is at " + " / ".join("/".join(p) for p in real)
                    if real
                    else "is not in this Questionnaire" + _elsewhere(chain[-1], name, pkg)
                )
                found.append(Finding("item-path", name, path[-1], f"{ext} reads {'/'.join(chain)}, which {where}"))
    return found


def _elsewhere(link_id: str, name: str, pkg: Package) -> str:
    others = [
        other
        for other, q in pkg.questionnaires.items()
        if other != name and any(p[-1] == link_id for p, _ in walk_items(q.get("item")))
    ]
    return f" (it is in {', '.join(others)})" if others else ""


def check_choice_options(name: str, q: dict, pkg: Package) -> List[Finding]:
    """A visible ``choice`` question needs options, or nobody can answer it."""
    found = []
    for path, item in walk_items(q.get("item")):
        hidden = any(
            e.get("url", "").endswith("questionnaire-hidden") and e.get("valueBoolean")
            for e in item.get("extension") or []
        )
        if item.get("type") in ("choice", "open-choice") and not hidden:
            if not item.get("answerOption") and not item.get("answerValueSet"):
                found.append(
                    Finding("choice-options", name, path[-1], f"choice '{item.get('text', '')[:60]}' has no option")
                )
    return found


def check_answer_codes(name: str, q: dict, pkg: Package) -> List[Finding]:
    """A code tested in an expression must be an ``answerOption`` of that question."""
    items = {path[-1]: item for path, item in walk_items(q.get("item"))}
    found = []
    for path, item in walk_items(q.get("item")):
        for ext, expression in _fhirpath(item):
            for link_id, code in _CODE_MEMBER.findall(expression):
                target = items.get(link_id)
                options = (target or {}).get("answerOption")
                if options and code not in {o.get("valueCoding", {}).get("code") for o in options}:
                    found.append(Finding("answer-code", name, path[-1], f"{ext}: {link_id} has no option {code}"))
    return found


def check_code_compared_to_boolean(name: str, q: dict, pkg: Package) -> List[Finding]:
    found = []
    for path, item in walk_items(q.get("item")):
        for ext, expression in _fhirpath(item):
            m = _CODE_VS_BOOLEAN.search(expression)
            if m:
                found.append(
                    Finding("code-vs-boolean", name, path[-1], f"{ext}: …{expression[max(0, m.start() - 80):m.end()]}")
                )
    return found


def check_double_value(name: str, q: dict, pkg: Package) -> List[Finding]:
    return [
        Finding("double-value", name, path[-1], f"{ext} reads .value of a value (always empty)")
        for path, item in walk_items(q.get("item"))
        for ext, expression in _fhirpath(item)
        if _DOUBLE_VALUE in expression
    ]


def check_cql_identifiers(name: str, q: dict, pkg: Package) -> List[Finding]:
    """A ``text/cql-identifier`` must be a ``define`` of a library the Questionnaire declares."""
    declared = [
        (ext.get("valueCanonical") or "").split("|")[0].rstrip("/").rsplit("/", 1)[-1]
        for ext in q.get("extension") or []
        if ext.get("url") == CQF_LIBRARY
    ]
    defines = set()
    for library in declared:
        defines |= set(_CQL_DEFINE.findall(pkg.cql.get(library, "")))
    found = []
    for path, item in walk_items(q.get("item")):
        for ext, expression in item_expressions(item):
            if expression.get("language") != "text/cql-identifier":
                continue
            identifier = (expression.get("expression") or "").strip().strip('"')
            if identifier not in defines:
                found.append(
                    Finding(
                        "cql-identifier",
                        name,
                        path[-1],
                        f"{ext}: no define {identifier} in {declared or 'no cqf-library'}",
                    )
                )
    return found


def check_plan_definition_targets(pkg: Package) -> List[Finding]:
    """Every PlanDefinition action must point at an exported Questionnaire."""
    urls = {q.get("url") for q in pkg.questionnaires.values()} | {
        f"Questionnaire/{q.get('id')}" for q in pkg.questionnaires.values()
    }
    found = []

    def actions(items):
        for action in items or []:
            yield action
            yield from actions(action.get("action"))

    for name, pd in pkg.plan_definitions.items():
        for action in actions(pd.get("action")):
            target = (action.get("definitionCanonical") or "").split("|")[0]
            if "Questionnaire" in target and target not in urls:
                found.append(
                    Finding("plan-target", name, action.get("id") or action.get("title", ""), f"{target} not exported")
                )
    return found


QUESTIONNAIRE_CHECKS: Dict[str, Callable[[str, dict, Package], List[Finding]]] = {
    "unique-linkid": check_unique_link_ids,
    "singleton-expression": check_singleton_expressions,
    "item-path": check_item_paths,
    "choice-options": check_choice_options,
    "answer-code": check_answer_codes,
    "code-vs-boolean": check_code_compared_to_boolean,
    "double-value": check_double_value,
    "cql-identifier": check_cql_identifiers,
}


def run_checks(pkg: Package, only: Optional[List[str]] = None) -> List[Finding]:
    found: List[Finding] = []
    for check, fn in QUESTIONNAIRE_CHECKS.items():
        if only and check not in only:
            continue
        for name, q in pkg.questionnaires.items():
            found += fn(name, q, pkg)
    if not only or "plan-target" in only:
        found += check_plan_definition_targets(pkg)
    return found
