"""UCUM units: validation and conversion (feature/20261127-decision-table-quantities.md).

DrawTRICC uses the NLM reference library (``@lhncbc/ucum-lhc``); tricc_oo uses ``ucumvert``, a
parser of the full UCUM grammar (Lark) whose units are defined in a Pint registry. This module
is a thin wrapper so that callers do not depend on either library:

- ``validate_unit`` / ``parse_unit``: the whole UCUM grammar and atom table; codes are
  case-sensitive and must not carry spaces;
- ``convert`` / ``affine`` / ``same_kind``: Pint conversions, including the Cel/degF offset
  scales; annotations (``{tablet}``) are unity, as in UCUM.

Conversions are rounded to 12 significant digits, as in the editor, so ``1 a`` is exactly
``12 mo`` and float noise never moves a value across a range bound. The shared vectors
(``tests/data/decision_tables/units.json``, copied unchanged from the editor) guard both sides.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any, Tuple

UCUM_SYSTEM = "http://unitsofmeasure.org"


class UnitError(ValueError):
    """A unit that is not UCUM, or two units that measure different things."""


@lru_cache(maxsize=1)
def _registry() -> Any:
    """The ucumvert/Pint registry, built once on first use (about 0.3 s)."""
    from ucumvert import PintUcumRegistry

    return PintUcumRegistry()


@lru_cache(maxsize=512)
def parse_unit(code: str) -> Any:
    """The unit as a Pint quantity (a magnitude, e.g. ``10*3/uL``, and Pint units).

    Raises:
        UnitError: Not a UCUM unit.
    """
    if not isinstance(code, str) or not code or code != code.strip() or " " in code:
        raise UnitError(f"{code!r} is not a UCUM unit.")
    try:
        return _registry().from_ucum(code)
    except Exception as exc:  # ucumvert raises InvalidUcumError, Lark VisitError, Pint errors
        why = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
        raise UnitError(f"{code!r} is not a UCUM unit: {why}") from exc


def validate_unit(code: str) -> str | None:
    """``None`` when ``code`` is a UCUM unit, else why not."""
    try:
        parse_unit(code)
        return None
    except UnitError as exc:
        return str(exc)


def round_unit(value: float) -> float:
    """12 significant digits: the conversion's float noise removed. Shared with the editor."""
    rounded = float(f"{value:.12g}")
    return int(rounded) if rounded.is_integer() else rounded


def same_kind(a: str, b: str) -> bool:
    """Whether a value in one unit can be expressed in the other."""
    try:
        return parse_unit(a).dimensionality == parse_unit(b).dimensionality
    except UnitError:
        return False


def convert(value: float, source: str, target: str) -> float:
    """``value`` in ``source`` expressed in ``target``, rounded to 12 significant digits.

    Raises:
        UnitError: A unit is not UCUM, or they measure different things.
    """
    a, b = parse_unit(source), parse_unit(target)
    if a.dimensionality != b.dimensionality:
        raise UnitError(f"{source} cannot be converted to {target}: they measure different things.")
    if source == target:
        return value
    registry = _registry()
    try:
        result = registry.Quantity(value * a.magnitude, a.units).to(b.units).magnitude / b.magnitude
    except Exception as exc:  # Pint DimensionalityError, OffsetUnitCalculusError
        raise UnitError(f"{source} cannot be converted to {target}: {exc}") from exc
    return round_unit(float(result))


def affine(source: str, target: str) -> Tuple[float, float]:
    """``(factor, offset)`` such that ``target = source * factor + offset``.

    Raises:
        UnitError: As ``convert``.
    """
    offset = convert(0, source, target)
    return round_unit(convert(1, source, target) - offset), offset


#: CQL calendar durations as UCUM codes (``3 days`` is ``3 'd'``)
CQL_DURATIONS = {
    "year": "a", "years": "a", "month": "mo", "months": "mo", "week": "wk", "weeks": "wk",
    "day": "d", "days": "d", "hour": "h", "hours": "h", "minute": "min", "minutes": "min",
    "second": "s", "seconds": "s", "millisecond": "ms", "milliseconds": "ms",
}
