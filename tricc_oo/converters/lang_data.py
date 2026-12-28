"""The data files of the shared lang package ``tricc_oo/lang/`` (no parser import).

feature/20261125-expression-languages.md; fix/20261216-builtin-tables-lang.md: the table functions,
the built-in alias ``DrugDosage``, the built-in tables (``tables.json``) and the table messages
(``errors.json`` ``messages``) are read here, so tricc_oo and the editor share one copy.
"""

from __future__ import annotations

import functools
import json
import os
from typing import Any, Dict, Iterable, List, Optional, Tuple

#: the package folder, shipped in the wheel (``package-data``)
LANG_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "lang")


@functools.lru_cache(maxsize=1)
def lang_version() -> str:
    """The package version (``tricc_oo/lang/VERSION``)."""
    with open(os.path.join(LANG_DIR, "VERSION"), encoding="utf-8") as file:
        return file.read().strip()


@functools.lru_cache(maxsize=None)
def load_lang_json(name: str) -> Dict[str, Any]:
    """A JSON file of the package, e.g. ``errors.json`` or ``feel/cells.json``.

    Args:
        name: Path relative to ``tricc_oo/lang/``.

    Returns:
        The parsed JSON object.
    """
    with open(os.path.join(LANG_DIR, name), encoding="utf-8") as file:
        return json.load(file)


# ---------------------------------------------------------------- functions.json


@functools.lru_cache(maxsize=1)
def catalogue() -> Dict[str, Dict[str, Any]]:
    """The function catalogue by name: the ``functions.json`` entries, read from the function registry
    (``tricc_oo/lang/functions.py``), the source the file is generated from
    (feature/20261226-function-registry.md §1)."""
    from tricc_oo.lang.functions import catalogue_json  # imported here: it loads the models

    return {entry["name"]: entry for entry in catalogue_json()["functions"]}


def table_param(name: str) -> Optional[Tuple[int, str]]:
    """``(position, kind)`` of the param of function ``name`` that holds a table id, else None.

    ``kind`` is ``decision`` or ``growth``; for a built-in alias the position is the one of
    ``table`` in its ``binds``.
    """
    entry = catalogue().get(name)
    if entry is None:
        return None
    for i, param in enumerate(entry["params"]):
        if param.get("table"):
            binds = entry.get("binds")
            return (binds.index("table") if binds and "table" in binds else i), param["table"]
    return None


def table_kind(name: str) -> Optional[str]:
    """The table kind (``decision`` / ``growth``) read by function ``name``, None if it reads none."""
    found = table_param(name)
    return found[1] if found else None


@functools.lru_cache(maxsize=1)
def table_functions() -> Tuple[str, ...]:
    """The decision-table functions (``DMN``, ``DMNFirst``, ``DMNList``): operator ``DMN``, no alias."""
    return tuple(
        name
        for name, entry in catalogue().items()
        if entry.get("operator") == "DMN" and table_kind(name) == "decision" and not entry.get("alias_of")
    )


@functools.lru_cache(maxsize=1)
def growth_functions() -> Tuple[str, ...]:
    """The functions that read a growth table (``Zscore``, ``Izscore``, ``ZScore``, ``iZScore``)."""
    return tuple(name for name in catalogue() if table_kind(name) == "growth")


@functools.lru_cache(maxsize=1)
def builtin_aliases() -> Dict[str, Tuple[str, Tuple[str, ...]]]:
    """``{alias: (table function, bound argument names)}``, e.g. ``DrugDosage`` → DMN(table, age, weight)."""
    return {
        name: (entry["alias_of"], tuple(entry.get("binds") or ()))
        for name, entry in catalogue().items()
        if entry.get("alias_of")
    }


# ---------------------------------------------------------------- tables.json


@functools.lru_cache(maxsize=1)
def builtin_tables() -> Dict[str, Dict[str, Any]]:
    """The built-in tables of ``tables.json`` by id (aliases not included)."""
    return {entry["id"]: entry for entry in load_lang_json("tables.json")["tables"]}


@functools.lru_cache(maxsize=1)
def builtin_table_aliases() -> Dict[str, str]:
    """``{alias: table id}`` of the built-in tables (``hfa`` → ``lhfa``)."""
    return {alias: tid for tid, entry in builtin_tables().items() for alias in entry.get("aliases") or ()}


def builtin_table(table_id: str) -> Optional[Dict[str, Any]]:
    """The ``tables.json`` entry of ``table_id`` (an alias resolved), None when there is none."""
    return builtin_tables().get(builtin_table_aliases().get(table_id, table_id))


def builtin_input(table_id: str, name: str) -> Optional[Dict[str, Any]]:
    """The input column ``name`` of built-in table ``table_id``."""
    entry = builtin_table(table_id)
    return next((c for c in entry["inputs"] if c["name"] == name), None) if entry else None


def input_reads(column: Dict[str, Any]) -> Optional[str]:
    """What an input reads, as shown to the author: ``height in cm, 65-120``, ``age in days, from 91``."""
    reads = column.get("reads")
    if not reads:
        return None
    low, high = (list(column.get("range") or []) + [None, None])[:2]
    if low is not None and high is not None:
        return f"{reads}, {_number(low)}-{_number(high)}"
    if low is not None:
        return f"{reads}, from {_number(low)}"
    return reads


def input_codes(column: Optional[Dict[str, Any]]) -> List[str]:
    """The coded values an input compares with (``male``, ``female``), empty when it is not coded."""
    return list(((column or {}).get("codes") or {}).get("values") or [])


def _number(value: Any) -> str:
    return str(int(value)) if isinstance(value, float) and value.is_integer() else str(value)


# ---------------------------------------------------------------- errors.json messages


def message_severity(code: str) -> str:
    """``error``, ``warning`` or ``info`` for a message code of ``errors.json``."""
    return load_lang_json("errors.json")["messages"][code]["severity"]


def render_message(code: str, surface: str = "export", hints: Iterable[Optional[str]] = (), **values: Any) -> str:
    """A message of ``errors.json`` ``messages`` (without the code).

    Args:
        code: The message code, e.g. ``E_DMN_TABLE_UNKNOWN``.
        surface: ``export`` (tricc_oo: files and tricc.yaml) or ``editor``.
        hints: The hint keys to try, in order: the function name, then its table kind.
        **values: The placeholder values.

    Returns:
        ``text``, ``fix.<surface>`` and the hint, joined with one space, placeholders filled.
    """
    message = load_lang_json("errors.json")["messages"][code]
    parts = [message["text"], message["fix"][surface]]
    table = message.get("hints") or {}
    hint = next((table[k] for k in hints if k and k in table), table.get("default"))
    if isinstance(hint, dict):
        hint = hint.get(surface)
    if hint:
        parts.append(hint)
    return " ".join(parts).format_map(values)
