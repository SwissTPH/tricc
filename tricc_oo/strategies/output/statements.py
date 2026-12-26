"""The parts of the capability statements generated from the output strategies
(feature/20261226-function-registry.md §3).

For each output strategy with a statement (``capabilities/<dir>/statement.json``), its
``operators`` (from ``@implements``, ``registry.supported_operators``) and ``functions`` (the
catalogue functions whose operator it implements, and the retrievals its own library defines,
``library_functions``) are generated; a statement that ``extends`` another gets them as the
``add`` / ``remove`` against its parent. The other fields stay as written.

``scripts/gen-capabilities.py`` writes them, and the copies tricc_oo ships
(``tricc_oo/data/capabilities/<dir>.json``); with ``--check`` it fails on a difference.
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional, Tuple

from tricc_oo.converters.capabilities import TABLE_OPERATORS
from tricc_oo.lang.functions import FUNCTIONS, functions_with
from tricc_oo.strategies.output.registry import supported_operators

#: the repository folder of the statement packages (a source checkout)
CAPABILITIES_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))), "capabilities")
#: the copies shipped with tricc_oo
BUILTIN_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data",
                           "capabilities")

#: the order of a statement's keys
KEY_ORDER = (
    "$schema", "id", "version", "strategy", "description", "lang", "extends", "contexts", "operators", "functions",
    "function_docs", "retrieval_contexts", "populate_contexts", "data_types", "features", "limits", "add", "remove",
    "options",
)
#: the order of the keys of an ``add`` / ``remove`` part
PART_ORDER = ("contexts", "operators", "functions", "retrieval_contexts", "populate_contexts", "data_types", "features")


# ---------------------------------------------------------------- what a strategy writes


def strategy_operators(cls: type) -> Dict[str, List[str]]:
    """``{operator name: [contexts]}`` the strategy writes, sorted by name (decision-table operators left out:
    they are checked as the ``decision_table_calls`` feature)."""
    return {
        op.name: contexts
        for op, contexts in sorted(supported_operators(cls).items(), key=lambda item: item[0].name)
        if op.name not in TABLE_OPERATORS
    }


def strategy_functions(cls: type) -> List[str]:
    """The catalogue functions the strategy writes, sorted: those whose operator it implements and the
    retrievals its own library defines."""
    from tricc_oo.models.base import TriccOperator

    operators = [TriccOperator[name] for name in strategy_operators(cls)]
    names = set(functions_with(operators))
    names |= {n for n in getattr(cls, "library_functions", ()) if n in FUNCTIONS and FUNCTIONS[n].operator is None}
    return sorted(names)


def generated_lists(cls: type) -> Dict[str, Any]:
    """``{"operators": …, "functions": …}`` of a strategy."""
    return {"operators": strategy_operators(cls), "functions": strategy_functions(cls)}


def _delta(child: Dict[str, Any], parent: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """``(add, remove)`` taking the parent's lists to the child's."""
    add: Dict[str, Any] = {}
    remove: Dict[str, Any] = {}
    ops_add = {}
    ops_remove = {}
    for op in sorted(set(child["operators"]) | set(parent["operators"])):
        mine, theirs = child["operators"].get(op, []), parent["operators"].get(op, [])
        more = [c for c in mine if c not in theirs]
        less = [c for c in theirs if c not in mine]
        if more:
            ops_add[op] = more
        if less:
            ops_remove[op] = less
    if ops_add:
        add["operators"] = ops_add
    if ops_remove:
        remove["operators"] = ops_remove
    more = sorted(set(child["functions"]) - set(parent["functions"]))
    less = sorted(set(parent["functions"]) - set(child["functions"]))
    if more:
        add["functions"] = more
    if less:
        remove["functions"] = less
    return add, remove


def _ordered(data: Dict[str, Any], order: Tuple[str, ...]) -> Dict[str, Any]:
    known = [k for k in order if k in data]
    return {k: data[k] for k in known + [k for k in data if k not in order]}


def generate_statement(statement: Dict[str, Any], statements: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """The statement with its generated parts replaced.

    Args:
        statement: The committed statement (its other fields are kept).
        statements: Every committed statement by package id (to find a parent's strategy).
    """
    from tricc_oo.strategies.registry import get_output_strategy

    out = dict(statement)
    lists = generated_lists(get_output_strategy(statement["strategy"]))
    parent = statement.get("extends")
    if parent:
        parent_lists = generated_lists(get_output_strategy(statements[parent["package"]]["strategy"]))
        add, remove = _delta(lists, parent_lists)
        for name, part in (("add", add), ("remove", remove)):
            kept = {k: v for k, v in (statement.get(name) or {}).items() if k not in ("operators", "functions")}
            out[name] = _ordered({**part, **kept}, PART_ORDER)
    else:
        out.update(lists)
    return _ordered(out, KEY_ORDER)


# ---------------------------------------------------------------- the file layout


def _inline(value: Any) -> str:
    if isinstance(value, dict):
        if not value:
            return "{}"
        return "{ " + ", ".join(f"{json.dumps(k)}: {_inline(v)}" for k, v in value.items()) + " }"
    if isinstance(value, list):
        return "[" + ", ".join(_inline(v) for v in value) + "]"
    return json.dumps(value, ensure_ascii=False)


def _block(value: Any, indent: int, one_per_line: bool = False) -> str:
    pad = " " * (indent + 2)
    if isinstance(value, dict):
        if not value:
            return "{}"
        rows = [
            f"{pad}{json.dumps(k)}: {_inline(v) if one_per_line else _block(v, indent + 2)}" for k, v in value.items()
        ]
        return "{\n" + ",\n".join(rows) + "\n" + " " * indent + "}"
    if isinstance(value, list) and any(isinstance(v, (dict, list)) for v in value):
        return "[\n" + ",\n".join(f"{pad}{_inline(v)}" for v in value) + "\n" + " " * indent + "]"
    return _inline(value)


def dump_statement(data: Dict[str, Any]) -> str:
    """A statement as the files write it: two-space blocks, lists of names on one line, one operator per line,
    an object inside a list on one line."""
    rows = []
    for key, value in data.items():
        if key == "operators":
            text = _block(value, 2, one_per_line=True)
        elif key in ("add", "remove") and isinstance(value, dict):
            parts = [
                f"    {json.dumps(k)}: {_block(v, 4, one_per_line=(k == 'operators'))}" for k, v in value.items()
            ]
            text = "{\n" + ",\n".join(parts) + "\n  }" if parts else "{}"
        else:
            text = _block(value, 2)
        rows.append(f"  {json.dumps(key)}: {text}")
    return "{\n" + ",\n".join(rows) + "\n}\n"


# ---------------------------------------------------------------- the files


def _load(root: str) -> Dict[str, Tuple[str, Dict[str, Any]]]:
    """``{package id: (dir name, statement)}`` of the statements under ``root``."""
    out = {}
    for name in sorted(os.listdir(root)):
        path = os.path.join(root, name, "statement.json")
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as file:
                data = json.load(file)
            out[data["id"]] = (name, data)
    return out


def generated_files(root: str = CAPABILITIES_DIR, builtin: Optional[str] = BUILTIN_DIR) -> Dict[str, str]:
    """``{path: content}``: each ``<root>/<dir>/statement.json`` and its copy ``<builtin>/<dir>.json``."""
    loaded = _load(root)
    # parents: the built-in statements (a plugin's statement may extend one), then those of ``root``
    statements = {package: data for package, data in _builtin().items()}
    statements.update({package: data for package, (_, data) in loaded.items()})
    files = {}
    for package, (name, data) in loaded.items():
        content = dump_statement(generate_statement(data, statements))
        files[os.path.join(root, name, "statement.json")] = content
        if builtin:
            files[os.path.join(builtin, f"{name}.json")] = content
    return files


def _builtin() -> Dict[str, Dict[str, Any]]:
    out = {}
    if os.path.isdir(BUILTIN_DIR):
        for name in sorted(os.listdir(BUILTIN_DIR)):
            if name.endswith(".json"):
                with open(os.path.join(BUILTIN_DIR, name), encoding="utf-8") as file:
                    data = json.load(file)
                out[data["id"]] = data
    return out


def _read(path: str) -> Optional[str]:
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8", newline="") as file:
        return file.read()


def write(root: str = CAPABILITIES_DIR, builtin: Optional[str] = BUILTIN_DIR) -> List[str]:
    """Write the generated statements; the paths whose content changed."""
    changed = []
    for path, content in generated_files(root, builtin).items():
        if _read(path) != content:
            with open(path, "w", encoding="utf-8", newline="\n") as file:
                file.write(content)
            changed.append(path)
    return changed


def stale(root: str = CAPABILITIES_DIR, builtin: Optional[str] = BUILTIN_DIR) -> List[str]:
    """The generated statements that are missing or differ from the code."""
    return [path for path, content in generated_files(root, builtin).items() if _read(path) != content]
