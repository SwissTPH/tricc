"""Registry of WHO XForY LMS tables, read by ``Zscore`` / ``Izscore`` as decision tables.

feature/20261123-dmn-instance-lookup.md: each table is a built-in ``DecisionTable`` (inputs
``sex``, ``x``; outputs ``l``, ``m``, ``s``), used when the project has no table of that id
(fix/20261203-dmn-builtin-zscore.md: every WHO child growth standard table; ``SOURCES.md``).
"""

from __future__ import annotations

import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Set

from tricc_oo.data.anthro.ranges import merge_sex_ranges

if TYPE_CHECKING:  # pragma: no cover
    from tricc_oo.models.decision_table import DecisionTable

logger = logging.getLogger("default")

_ANTHRO_DIR = Path(__file__).resolve().parent

# Upper bound for the last age bin (days). The WHO tables end at 1847 (wfa) / 1832 days (~5y).
_WFA_LAST_Y_MAX = 1855.0


def normalize_table_id(raw: Any) -> str:
    """Normalize a table id from expression operands (quotes/whitespace)."""
    if raw is None:
        return ""
    s = str(raw).strip()
    if (s.startswith("'") and s.endswith("'")) or (s.startswith('"') and s.endswith('"')):
        s = s[1:-1]
    return s.strip().lower()


def _load_json_table(filename: str) -> Dict[str, Any]:
    path = _ANTHRO_DIR / filename
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


@lru_cache(maxsize=16)
def _load_rows(filename: str, by_age: bool) -> tuple:
    """The rows of one WHO data file; an age table's last bin ends at ``_WFA_LAST_Y_MAX``."""
    data = _load_json_table(filename)
    rows = merge_sex_ranges(
        data["male"],
        data["female"],
        list_name=filename.rsplit(".", 1)[0],
        last_y_max=_WFA_LAST_Y_MAX if by_age else None,
    )
    return tuple(rows)


#: WHO child growth standards shipped with TRICC (SOURCES.md): table id -> (data file, x read)
WHO_TABLES: Dict[str, tuple] = {
    "wfa": ("wfa.json", "age in days"),
    "wfl": ("wfl.json", "length in cm, 45-110"),
    "wfh": ("wfh.json", "height in cm, 65-120"),
    "lhfa": ("lhfa.json", "age in days"),
    "bfa": ("bfa.json", "age in days"),
    "hcfa": ("hcfa.json", "age in days"),
    "acfa": ("acfa.json", "age in days, from 91"),
    "tsfa": ("tsfa.json", "age in days, from 91"),
    "ssfa": ("ssfa.json", "age in days, from 91"),
}
#: other ids of the same tables
WHO_TABLE_ALIASES: Dict[str, str] = {"lfa": "lhfa", "hfa": "lhfa", "bmi": "bfa"}


def _loader(filename: str, by_age: bool) -> Callable[[], List[Dict[str, Any]]]:
    return lambda: [dict(r) for r in _load_rows(filename, by_age)]


# Map table id → loader returning list of choice-oriented dicts.
_LOADERS: Dict[str, Callable[[], List[Dict[str, Any]]]] = {
    tid: _loader(filename, x.startswith("age")) for tid, (filename, x) in WHO_TABLES.items()
}
_LOADERS.update({alias: _LOADERS[tid] for alias, tid in WHO_TABLE_ALIASES.items()})


def builtin_table_x(table_id: Any) -> Optional[str]:
    """What the ``x`` input of built-in table ``table_id`` reads (``None`` when there is none)."""
    tid = normalize_table_id(table_id)
    entry = WHO_TABLES.get(WHO_TABLE_ALIASES.get(tid, tid))
    return entry[1] if entry else None


def get_supported_tables() -> Set[str]:
    return set(_LOADERS.keys())


def is_supported_table(table_id: Any) -> bool:
    return normalize_table_id(table_id) in _LOADERS


def get_choice_rows(table_id: Any) -> List[Dict[str, Any]]:
    """Return LMS choice rows for ``table_id`` (with y_min/y_max/sex/l/m/s).

    Raises:
        ValueError: if the table is not registered.
    """
    tid = normalize_table_id(table_id)
    loader = _LOADERS.get(tid)
    if loader is None:
        supported = ", ".join(sorted(_LOADERS)) or "(none)"
        raise ValueError(f"Unknown zscore table '{table_id}'. Supported: {supported}")
    rows = loader()
    # Ensure list_name is set for export
    for r in rows:
        r.setdefault("list_name", tid)
    return rows


def _cell_number(value: float) -> str:
    """A number as a table cell (no exponent: the cell grammar reads plain decimals)."""
    text = format(float(value), "f").rstrip("0").rstrip(".")
    return text if text not in ("", "-0") else "0"


@lru_cache(maxsize=16)
def _builtin_table(tid: str) -> "DecisionTable":
    from tricc_oo.models.decision_table import DecisionTable, TableColumn

    rows = get_choice_rows(tid)
    return DecisionTable(
        id=tid,
        title=f"WHO LMS {tid}",
        hit_policy="first",
        inputs=[TableColumn(name="sex", type="string"), TableColumn(name="x", type="decimal")],
        outputs=[TableColumn(name=n, type="decimal") for n in ("l", "m", "s")],
        rules=[
            [
                f"'{r['sex']}'",
                f"[{_cell_number(r['y_min'])}..{_cell_number(r['y_max'])})",
                _cell_number(r["l"]),
                _cell_number(r["m"]),
                _cell_number(r["s"]),
            ]
            for r in rows
        ],
    )


def builtin_decision_table(table_id: Any) -> Optional["DecisionTable"]:
    """The LMS table ``table_id`` as a decision table, ``None`` when TRICC has none of that id."""
    tid = normalize_table_id(table_id)
    if tid not in _LOADERS:
        return None
    return _builtin_table(tid)
