"""UCUM units: validation and conversion (feature/20261127-decision-table-quantities.md).

DrawTRICC uses the NLM reference library (``@lhncbc/ucum-lhc``); this is a small pure-Python
converter for the units clinical forms use, giving the same results on the shared vectors
(``tests/data/decision_tables/units.json``, copied unchanged from the editor):

- the UCUM grammar: prefixes, ``.`` and ``/``, exponents (``m2``, ``s-1``), parentheses,
  ``10*n`` factors and ``{annotations}``; codes are case-sensitive;
- the atoms in ``_ATOMS`` (mass, length, volume, time, temperature, pressure, amount, ``%``,
  arbitrary units). A valid UCUM unit outside this set is reported as unsupported.

Conversions are rounded to 12 significant digits, as in the editor, so ``1 a`` is exactly
``12 mo`` and float noise never moves a value across a range bound.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Tuple

UCUM_SYSTEM = "http://unitsofmeasure.org"

#: dimension vector order: length, mass, time, temperature, amount, arbitrary (international unit)
_DIMS = 6
_L, _M, _T, _K, _N, _IU = range(_DIMS)

_PREFIXES: Dict[str, float] = {
    "Y": 1e24, "Z": 1e21, "E": 1e18, "P": 1e15, "T": 1e12, "G": 1e9, "M": 1e6, "k": 1e3, "h": 1e2,
    "da": 1e1, "d": 1e-1, "c": 1e-2, "m": 1e-3, "u": 1e-6, "n": 1e-9, "p": 1e-12, "f": 1e-15, "a": 1e-18,
}


def _dim(**exponents: int) -> Tuple[int, ...]:
    vector = [0] * _DIMS
    for key, value in exponents.items():
        vector[{"L": _L, "M": _M, "T": _T, "K": _K, "N": _N, "IU": _IU}[key]] = value
    return tuple(vector)


@dataclass(frozen=True)
class _Atom:
    magnitude: float  # in base units (g, m, s, K, mol)
    dim: Tuple[int, ...]
    metric: bool  # takes a prefix
    special: Optional[str] = None  # Cel, degF: an offset scale


_PASCAL = 1000.0  # kg / (m s2) in g, m, s
_ATOMS: Dict[str, _Atom] = {
    "g": _Atom(1, _dim(M=1), True),
    "t": _Atom(1e6, _dim(M=1), True),
    "[lb_av]": _Atom(453.59237, _dim(M=1), False),
    "[oz_av]": _Atom(28.349523125, _dim(M=1), False),
    "m": _Atom(1, _dim(L=1), True),
    "[in_i]": _Atom(0.0254, _dim(L=1), False),
    "[ft_i]": _Atom(0.3048, _dim(L=1), False),
    "l": _Atom(1e-3, _dim(L=3), True),
    "L": _Atom(1e-3, _dim(L=3), True),
    "s": _Atom(1, _dim(T=1), True),
    "min": _Atom(60, _dim(T=1), False),
    "h": _Atom(3600, _dim(T=1), False),
    "d": _Atom(86400, _dim(T=1), False),
    "wk": _Atom(604800, _dim(T=1), False),
    "mo": _Atom(2629800, _dim(T=1), False),  # Julian month: a / 12
    "a": _Atom(31557600, _dim(T=1), False),  # Julian year: 365.25 d
    "K": _Atom(1, _dim(K=1), True),
    "Cel": _Atom(1, _dim(K=1), True, special="Cel"),
    "[degF]": _Atom(5 / 9, _dim(K=1), False, special="degF"),
    "Pa": _Atom(_PASCAL, _dim(M=1, L=-1, T=-2), True),
    "bar": _Atom(1e5 * _PASCAL, _dim(M=1, L=-1, T=-2), True),
    "m[Hg]": _Atom(133322 * _PASCAL, _dim(M=1, L=-1, T=-2), True),
    "mol": _Atom(1, _dim(N=1), True),
    "eq": _Atom(1, _dim(N=1), True),
    "U": _Atom(1e-6 / 60, _dim(N=1, T=-1), True),
    "%": _Atom(0.01, _dim(), False),
    "[iU]": _Atom(1, _dim(IU=1), True),
    "[IU]": _Atom(1, _dim(IU=1), True),
}


class UnitError(ValueError):
    """A unit that is not UCUM (or not in the supported set)."""


@dataclass(frozen=True)
class _Parsed:
    magnitude: float
    dim: Tuple[int, ...]
    special: Optional[str] = None


def _symbol(text: str) -> Optional[Tuple[float, _Atom]]:
    """A prefixed atom: ``mL`` → (1e-3, L). The atom itself wins over a prefix reading."""
    if text in _ATOMS:
        return 1.0, _ATOMS[text]
    for prefix in sorted(_PREFIXES, key=len, reverse=True):
        if text.startswith(prefix):
            atom = _ATOMS.get(text[len(prefix):])
            if atom is not None and atom.metric:
                return _PREFIXES[prefix], atom
    return None


class _Parser:
    def __init__(self, text: str):
        self.text = text
        self.at = 0
        self.special: Optional[str] = None
        self.parts = 0

    def peek(self) -> str:
        return self.text[self.at] if self.at < len(self.text) else ""

    def fail(self, why: str = "") -> UnitError:
        return UnitError(f"{self.text!r} is not a UCUM unit{': ' + why if why else ''}.")

    def term(self) -> Tuple[float, Tuple[int, ...]]:
        magnitude, dim = 1.0, (0,) * _DIMS
        sign = 1
        if self.peek() == "/":
            self.at += 1
            sign = -1
        while True:
            m, d = self.component()
            magnitude *= m ** sign
            dim = tuple(a + sign * b for a, b in zip(dim, d))
            ch = self.peek()
            if ch == ".":
                sign = 1
            elif ch == "/":
                sign = -1
            else:
                return magnitude, dim
            self.at += 1

    def component(self) -> Tuple[float, Tuple[int, ...]]:
        self.parts += 1
        ch = self.peek()
        if ch == "(":
            self.at += 1
            result = self.term()
            if self.peek() != ")":
                raise self.fail("unbalanced parenthesis")
            self.at += 1
            self.annotation()
            return result
        if ch == "{":
            self.annotation()
            return 1.0, (0,) * _DIMS
        if self.text.startswith(("10*", "10^"), self.at):
            self.at += 3
            exponent = self.integer(signed=True)
            if exponent is None:
                raise self.fail("10* needs an exponent")
            self.annotation()
            return 10.0 ** exponent, (0,) * _DIMS
        if ch.isdigit():
            factor = self.integer(signed=False)
            self.annotation()
            return float(factor), (0,) * _DIMS
        start = self.at
        while self.at < len(self.text):
            c = self.text[self.at]
            if c == "[":
                end = self.text.find("]", self.at)
                if end < 0:
                    raise self.fail("unclosed [")
                self.at = end + 1
                continue
            if c in "./(){}" or c.isdigit() or (c in "+-" and self.text[self.at + 1:self.at + 2].isdigit()):
                break
            self.at += 1
        symbol = self.text[start:self.at]
        found = _symbol(symbol) if symbol else None
        if found is None:
            raise self.fail(f"unknown unit {symbol!r}" if symbol else "")
        scale, atom = found
        exponent = self.integer(signed=True)
        exponent = 1 if exponent is None else exponent
        self.annotation()
        if atom.special:
            self.special = atom.special
        return (scale * atom.magnitude) ** exponent, tuple(x * exponent for x in atom.dim)

    def integer(self, signed: bool) -> Optional[int]:
        start = self.at
        if signed and self.peek() in "+-":
            self.at += 1
        while self.peek().isdigit():
            self.at += 1
        text = self.text[start:self.at]
        if text in ("", "+", "-"):
            self.at = start
            return None
        return int(text)

    def annotation(self) -> None:
        if self.peek() == "{":
            end = self.text.find("}", self.at)
            if end < 0:
                raise self.fail("unclosed {")
            self.at = end + 1


_CACHE: Dict[str, _Parsed] = {}


def parse_unit(code: str) -> _Parsed:
    """The unit's magnitude and dimension.

    Raises:
        UnitError: Not a UCUM unit (or not supported here).
    """
    if code in _CACHE:
        return _CACHE[code]
    text = code.strip()
    if not text or text != code or " " in text:
        raise UnitError(f"{code!r} is not a UCUM unit.")
    parser = _Parser(text)
    magnitude, dim = parser.term()
    if parser.at != len(text):
        raise parser.fail(f"unexpected {text[parser.at:]!r}")
    if parser.special and parser.parts > 1:
        raise parser.fail("a temperature scale cannot be combined with other units")
    parsed = _Parsed(magnitude, dim, parser.special)
    _CACHE[code] = parsed
    return parsed


def validate_unit(code: str) -> Optional[str]:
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


def _to_base(value: float, unit: _Parsed) -> float:
    if unit.special == "Cel":
        return value + 273.15
    if unit.special == "degF":
        return (value + 459.67) * 5 / 9
    return value * unit.magnitude


def _from_base(value: float, unit: _Parsed) -> float:
    if unit.special == "Cel":
        return value - 273.15
    if unit.special == "degF":
        return value * 9 / 5 - 459.67
    return value / unit.magnitude


def same_kind(a: str, b: str) -> bool:
    """Whether a value in one unit can be expressed in the other."""
    try:
        return parse_unit(a).dim == parse_unit(b).dim
    except UnitError:
        return False


def convert(value: float, source: str, target: str) -> float:
    """``value`` in ``source`` expressed in ``target``, rounded to 12 significant digits.

    Raises:
        UnitError: A unit is not UCUM, or they measure different things.
    """
    a, b = parse_unit(source), parse_unit(target)
    if a.dim != b.dim:
        raise UnitError(f"{source} cannot be converted to {target}: they measure different things.")
    if source == target:
        return value
    if not a.special and not b.special:
        return round_unit(value * (a.magnitude / b.magnitude))
    return round_unit(_from_base(_to_base(value, a), b))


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
