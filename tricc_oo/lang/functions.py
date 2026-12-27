"""The CQL function registry (feature/20261226-function-registry.md §1).

A function of the TRICC CQL profile is declared once, here: its name, parameters, return type,
the ``TriccOperator`` a call parses to, what it reads, its build-time evaluator when it has one,
and a short English description (``doc``). ``FUNCTIONS`` is the single source of

- ``converters/cql_to_operation.FUNCTION_MAP`` (name -> operator) and ``stored_data_functions``
  (``reads``, the block scope);
- ``visitors/constant_eval`` (the evaluators: a function with one is ``foldable``);
- ``scripts/gen-lang.py``, which writes ``tricc_oo/lang/functions.json`` (published in
  ``@tricc/lang``) and the texts of ``tricc_oo/lang/texts/en.json``.

A function with a Python evaluator is declared with ``@cql_function(...)`` on it; one without
(the patient readers, the retrievals, the static functions) with ``register_function``. Functions a
project library declares ``external`` stay project data, added at load as before.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import ROUND_FLOOR, Decimal
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from tricc_oo.lang.evaluation import TriccEvalUnsupported, nullable, numbers, same_kind
from tricc_oo.models.base import TriccOperator

#: what a function may read (feature/20261111-block-params-and-start-node.md §18.5)
READS = ("none", "patient", "encounter", "history", "context")

#: ``functions.json`` ``version`` (the file format, not the package version)
CATALOGUE_FORMAT = 1

CATALOGUE_DESCRIPTION = (
    "The TRICC function catalogue (feature/20261125-expression-languages.md §1.3): replaces FUNCTION_MAP "
    "(converters/cql_to_operation.py) and converters/cql/stored_data_functions.json. params: name, CQL type, "
    "optional / variadic. returns: CQL type. operator: the TriccOperator a call parses to (null: passed through "
    "as written, a native call). reads: none | patient | encounter | history | context "
    "(feature/20261111-block-params-and-start-node.md §18.5); a function that reads stored data may not be called "
    "in a block. foldable: constant_eval may run it at build (feature/20261119-python-constant-eval.md). static: "
    "an export setting, one value per output (OutputStrategy, HasCapability, OutputOption; "
    "feature/20261224-dmn-dispatch.md §1.3), folded at load wherever it appears. Functions declared external in a "
    "project library are added per project with the same fields. doc: the translation key of the function's "
    "description, its English text in texts/en.json (feature/20261226-function-registry.md §4)."
)

#: translation key of a function's common text (§4)
DOC_KEY = "cql_function.{name}.docs"


def doc_key(name: str, output_key: Optional[str] = None) -> str:
    """The translation key of a function's text: common, or one output's own (§4).

    Args:
        name: The function name, e.g. ``AgeInMonths``.
        output_key: The output's statement key (``options.key``, e.g. ``cht``), None for the
            common text.

    Returns:
        ``cql_function.<name>.docs`` or ``cql_function.<name>.docs.<output_key>``.
    """
    key = DOC_KEY.format(name=name)
    return f"{key}.{output_key}" if output_key else key


@dataclass(frozen=True)
class Param:
    """A function parameter as ``functions.json`` writes it."""

    name: str
    type: str
    table: Optional[str] = None  # the param holds a table id: ``decision`` or ``growth``
    variadic: bool = False
    optional: bool = False
    description: Optional[str] = None

    def to_json(self) -> Dict[str, Any]:
        entry: Dict[str, Any] = {"name": self.name, "type": self.type}
        if self.table:
            entry["table"] = self.table
        if self.variadic:
            entry["variadic"] = True
        if self.optional:
            entry["optional"] = True
        if self.description:
            entry["description"] = self.description
        return entry

    @classmethod
    def from_json(cls, entry: Dict[str, Any]) -> "Param":
        return cls(
            name=entry["name"], type=entry["type"], table=entry.get("table"), variadic=bool(entry.get("variadic")),
            optional=bool(entry.get("optional")), description=entry.get("description"),
        )


#: a lazy evaluator: ``(evaluate, operands)`` where ``evaluate(operand)`` gives an operand's value
LazyEvaluator = Callable[[Callable[[Any], Any], Sequence[Any]], Any]


@dataclass(frozen=True)
class CqlFunction:
    """One function of the catalogue.

    Attributes:
        name: The CQL name.
        params: The parameters, in order.
        returns: The CQL return type.
        operator: The ``TriccOperator`` a call parses to; None: passed through as written (NATIVE).
        reads: ``none`` or what stored data it reads (``READS``).
        evaluator: The Python evaluation used by ``constant_eval``; a function with one is foldable.
        lazy: The evaluator takes ``(evaluate, operands)`` and evaluates the operands itself.
        alias_of: The function this one is a built-in alias of (``DrugDosage`` -> ``DMN``).
        binds: The params an alias binds, in order.
        lms: A z-score function reading an LMS growth table.
        static: An export setting, one value per output, folded at load.
        doc: The English description (``texts/en.json``; ``functions.json`` carries its key).
    """

    name: str
    params: Tuple[Param, ...] = ()
    returns: str = "Any"
    operator: Optional[TriccOperator] = None
    reads: str = "none"
    evaluator: Optional[Callable[..., Any]] = None
    lazy: bool = False
    alias_of: Optional[str] = None
    binds: Optional[Tuple[str, ...]] = None
    lms: bool = False
    static: bool = False
    doc: Optional[str] = None

    def __post_init__(self):
        if self.reads not in READS:
            raise ValueError(f"{self.name}: reads {self.reads!r} is not one of {', '.join(READS)}")
        if self.lazy and self.evaluator is None:
            raise ValueError(f"{self.name}: lazy without an evaluator")

    @property
    def foldable(self) -> bool:
        """``constant_eval`` may run it at build: it has a Python evaluator."""
        return self.evaluator is not None

    @property
    def doc_key(self) -> Optional[str]:
        """The translation key of the common text, None without a text."""
        return doc_key(self.name) if self.doc else None

    def to_json(self) -> Dict[str, Any]:
        """The entry of ``functions.json`` (the key order of the file)."""
        entry: Dict[str, Any] = {
            "name": self.name,
            "params": [p.to_json() for p in self.params],
            "returns": self.returns,
            "operator": self.operator.name if self.operator is not None else None,
            "reads": self.reads,
            "foldable": self.foldable,
        }
        if self.lms:
            entry["lms"] = True
        if self.alias_of:
            entry["alias_of"] = self.alias_of
        if self.binds:
            entry["binds"] = list(self.binds)
        if self.static:
            entry["static"] = True
        if self.doc:
            entry["doc"] = self.doc_key
        return entry


#: the catalogue, by name, in declaration order (the order of ``functions.json``)
FUNCTIONS: Dict[str, CqlFunction] = {}


def register_function(function: CqlFunction) -> CqlFunction:
    """Add a function to ``FUNCTIONS``.

    Raises:
        ValueError: A function of that name is already registered.
    """
    if function.name in FUNCTIONS:
        raise ValueError(f"CQL function {function.name!r} is registered twice")
    FUNCTIONS[function.name] = function
    return function


def cql_function(
    name: str,
    params: Iterable[Param] = (),
    returns: str = "Any",
    operator: Optional[TriccOperator] = None,
    reads: str = "none",
    alias_of: Optional[str] = None,
    binds: Optional[Iterable[str]] = None,
    doc: Optional[str] = None,
    lazy: bool = False,
    lms: bool = False,
    static: bool = False,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Register the decorated Python evaluator as the function ``name`` (which makes it foldable).

    The evaluator takes the evaluated operands (``Decimal`` numbers, ``str``, ``bool``, None for a
    CQL null), or with ``lazy=True`` ``(evaluate, operands)``, and raises ``TriccEvalUnsupported``
    for operands of the wrong type.
    """

    def register(evaluator: Callable[..., Any]) -> Callable[..., Any]:
        register_function(
            CqlFunction(
                name=name, params=tuple(params), returns=returns, operator=operator, reads=reads,
                evaluator=evaluator, lazy=lazy, alias_of=alias_of, binds=tuple(binds) if binds else None,
                lms=lms, static=static, doc=doc,
            )
        )
        return evaluator

    return register


def _function(name: str, *params: Param, **fields: Any) -> CqlFunction:
    return register_function(CqlFunction(name=name, params=tuple(params), **fields))


# ---------------------------------------------------------------- queries


def function_map() -> Dict[str, TriccOperator]:
    """``{function name: TriccOperator}`` for the functions that parse to an operator."""
    return {name: f.operator for name, f in FUNCTIONS.items() if f.operator is not None}


def stored_data_functions() -> Dict[str, str]:
    """``{function name: reads}`` for the functions that read stored data (``reads`` not ``none``)."""
    return {name: f.reads for name, f in FUNCTIONS.items() if f.reads != "none"}


def evaluators() -> Tuple[Dict[TriccOperator, Callable[..., Any]], Dict[TriccOperator, LazyEvaluator]]:
    """``(evaluators, lazy evaluators)`` by operator, for ``constant_eval``.

    Raises:
        ValueError: Two foldable functions share an operator with different evaluators.
    """
    plain: Dict[TriccOperator, Callable[..., Any]] = {}
    lazy: Dict[TriccOperator, LazyEvaluator] = {}
    for f in FUNCTIONS.values():
        if not f.foldable or f.operator is None:
            continue
        table = lazy if f.lazy else plain
        if table.get(f.operator, f.evaluator) is not f.evaluator:
            raise ValueError(f"{f.name}: operator {f.operator.name} already has another evaluator")
        table[f.operator] = f.evaluator
    return plain, lazy


def functions_with(operators: Iterable[TriccOperator]) -> List[str]:
    """The catalogue functions whose operator is one of ``operators``, in catalogue order."""
    wanted = set(operators)
    return [name for name, f in FUNCTIONS.items() if f.operator is not None and f.operator in wanted]


# ---------------------------------------------------------------- functions.json


def catalogue_json() -> Dict[str, Any]:
    """The content of ``functions.json``."""
    return {
        "version": CATALOGUE_FORMAT,
        "description": CATALOGUE_DESCRIPTION,
        "functions": [f.to_json() for f in FUNCTIONS.values()],
    }


def dump_catalogue(data: Optional[Dict[str, Any]] = None) -> str:
    """``functions.json`` as written: the header keys indented, one function per line."""
    data = catalogue_json() if data is None else data
    head = {k: v for k, v in data.items() if k != "functions"}
    lines = ["{"]
    lines += [f"  {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}," for k, v in head.items()]
    lines.append('  "functions": [')
    rows = [f"    {json.dumps(f, ensure_ascii=False)}" for f in data["functions"]]
    lines.append(",\n".join(rows))
    lines += ["  ]", "}"]
    return "\n".join(lines) + "\n"


def doc_texts() -> Dict[str, str]:
    """``{translation key: English text}`` of the functions' common texts."""
    return {f.doc_key: f.doc for f in FUNCTIONS.values() if f.doc}


# ---------------------------------------------------------------- evaluators


def _extreme(operator: TriccOperator, pick: Callable[[Sequence[Any]], Any]) -> Callable[..., Any]:
    @nullable
    def extreme(*args):
        same_kind(operator, *args)
        return pick(args)

    return extreme


_GROWTH_PARAMS = (
    Param("chart", "String", table="growth"),
    Param("sex", "String"),
    Param(
        "x", "Decimal",
        description="what the table's x input reads: age in days, or length / height in cm for wfl / wfh",
    ),
    Param("value", "Decimal"),
)
_DECISION_PARAMS = (Param("table", "String", table="decision"), Param("inputs", "Any", variadic=True))


# ---------------------------------------------------------------- the catalogue (functions.json order)

_AGE_NOTE = (
    "from their date of birth, where the output reads it (see the output's note). It reads patient data, so a "
    "block cannot call it."
)
_function("AgeInYears", returns="Integer", operator=TriccOperator.AGE_YEAR, reads="patient",
          doc=f"The patient's age in whole years, {_AGE_NOTE}")
_function("AgeInMonths", returns="Integer", operator=TriccOperator.AGE_MONTH, reads="patient",
          doc=f"The patient's age in whole months, {_AGE_NOTE}")
_function("AgeInDays", returns="Integer", operator=TriccOperator.AGE_DAY, reads="patient",
          doc=f"The patient's age in whole days, {_AGE_NOTE}")


@cql_function("Coalesce", params=[Param("values", "Any", variadic=True)], returns="Any",
              operator=TriccOperator.COALESCE, lazy=True)
def coalesce(evaluate: Callable[[Any], Any], operands: Sequence[Any]) -> Any:
    """The first operand that is not null (the later ones are not evaluated)."""
    for operand in operands:
        value = evaluate(operand)
        if value is not None:
            return value
    return None


@cql_function("Concatenate", params=[Param("texts", "String", variadic=True)], returns="String",
              operator=TriccOperator.CONCATENATE)
@nullable
def concatenate(*texts: Any) -> str:
    if any(not isinstance(t, str) for t in texts):
        raise TriccEvalUnsupported(TriccOperator.CONCATENATE, f"needs texts, got {texts!r}")
    return "".join(texts)


_function("iZScore", *_GROWTH_PARAMS, returns="Decimal", operator=TriccOperator.IZSCORE, lms=True)
_function("ZScore", *_GROWTH_PARAMS, returns="Decimal", operator=TriccOperator.ZSCORE, lms=True)
_function("Izscore", *_GROWTH_PARAMS, returns="Decimal", operator=TriccOperator.IZSCORE, lms=True)
_function("Zscore", *_GROWTH_PARAMS, returns="Decimal", operator=TriccOperator.ZSCORE, lms=True)


@cql_function("Round", params=[Param("value", "Decimal"), Param("precision", "Integer", optional=True)],
              returns="Decimal", operator=TriccOperator.ROUND)
@nullable
def round_(value: Decimal, precision: Decimal = Decimal(0)) -> Decimal:
    """CQL ``Round``: halves go toward positive infinity (``Round(-1.5)`` is ``-1``)."""
    numbers(TriccOperator.ROUND, value, precision)
    step = Decimal(1).scaleb(-int(precision))
    return ((value / step) + Decimal("0.5")).quantize(Decimal(1), rounding=ROUND_FLOOR) * step


_function("Integer", Param("value", "Any"), returns="Integer", operator=TriccOperator.CAST_INTEGER)
_function(
    "DMN", *_DECISION_PARAMS, returns="Any", operator=TriccOperator.DMN,
    doc="The result of the decision table named first, for the inputs that follow (one per input column, in "
        "order), by the table's hit policy: the output of the first matching row (first), of the only one "
        "(unique), or the list of every match in order (rule_order).",
)
_function(
    "DMNFirst", *_DECISION_PARAMS, returns="Any", operator=TriccOperator.DMN,
    doc="DMN with the hit policy first for this call: the output of the first row that matches the inputs.",
)
_function(
    "DMNList", *_DECISION_PARAMS, returns="List<Any>", operator=TriccOperator.DMN,
    doc="DMN with the hit policy rule_order for this call: the outputs of every row that matches the inputs, "
        "in row order.",
)
_function(
    "DrugDosage", *_DECISION_PARAMS, returns="Any", operator=TriccOperator.DMN, alias_of="DMN",
    binds=("table", "age", "weight"),
    doc="DMN on a dosage table whose inputs are the patient's age and weight: DrugDosage(table, age, weight).",
)
_function("HasQualifier", Param("value", "Any"), Param("qualifier", "String"), returns="Boolean",
          operator=TriccOperator.HAS_QUALIFIER)
_function(
    "DateTimeToDecimal", Param("value", "DateTime"), returns="Decimal", operator=TriccOperator.DATETIME_TO_DECIMAL,
    doc="The date or date-time as a number of days since 1970-01-01, the time of day as a fraction (XLSForm "
        "decimal-date-time).",
)
_function(
    "ToDate", Param("value", "Any"), returns="Date", operator=TriccOperator.CAST_DATE,
    doc="The value as a date: a text YYYY-MM-DD, or a number of days since 1970-01-01.",
)
_function("ToDecimal", Param("value", "Any"), returns="Decimal", operator=TriccOperator.CAST_NUMBER)
_function("ToInteger", Param("value", "Any"), returns="Integer", operator=TriccOperator.CAST_INTEGER)
_function("ToString", Param("value", "Any"), returns="String", operator=TriccOperator.CAST_STRING)
_function("ToBoolean", Param("value", "Any"), returns="Boolean", operator=TriccOperator.CAST_BOOLEAN)
_function("Count", Param("values", "List<Any>"), returns="Integer", operator=TriccOperator.COUNT)
_function("DiagnosisList", returns="String", operator=TriccOperator.DIAGNOSIS_LIST)
_function(
    "Today", returns="Date", operator=TriccOperator.TODAY,
    doc="Today's date on the device, when the form is filled in; never computed at export.",
)
_function(
    "Now", returns="DateTime", operator=TriccOperator.NOW,
    doc="The date and time on the device, when the form is filled in; never computed at export.",
)
_function("GetContentVersion", returns="String", operator=TriccOperator.CONTENT_VERSION)


@cql_function("Abs", params=[Param("value", "Decimal")], returns="Decimal", operator=TriccOperator.ABS)
@nullable
def abs_(value: Decimal) -> Decimal:
    numbers(TriccOperator.ABS, value)
    return abs(value)


cql_function("Min", params=[Param("values", "Decimal", variadic=True)], returns="Decimal",
             operator=TriccOperator.MIN)(_extreme(TriccOperator.MIN, min))
cql_function("Max", params=[Param("values", "Decimal", variadic=True)], returns="Decimal",
             operator=TriccOperator.MAX)(_extreme(TriccOperator.MAX, max))

_function("Sum", Param("values", "List<Decimal>"), returns="Decimal", operator=TriccOperator.SUM)
_function(
    "FormatDate", Param("value", "Date"), Param("format", "String"), returns="String",
    operator=TriccOperator.FORMAT_DATE,
    doc="The date as text in the given format, an XLSForm format-date pattern such as '%Y-%m-%d'.",
)
_function("Length", Param("text", "String"), returns="Integer", operator=TriccOperator.LENGTH)
_function("NormalizeSpace", Param("text", "String"), returns="String", operator=TriccOperator.NORMALIZE_SPACE)
_function("Matches", Param("text", "String"), Param("pattern", "String"), returns="Boolean",
          operator=TriccOperator.MATCHES)
_function("CountSelected", Param("question", "Any"), returns="Integer", operator=TriccOperator.COUNT_SELECTED)
_function("GetRepeatedValue", Param("code", "String"), Param("repeatIndex", "Integer"), returns="Any",
          operator=TriccOperator.GET_REPEATED_VALUE, reads="encounter")

# ---- retrievals: passed through as written (operator null), read stored data

_CODE = Param("code", "String")
_REPEAT = Param("repeatIndex", "Integer")
_PERIOD = Param("period", "String")
_SINCE = Param("since", "DateTime")
_POSITION = Param("reverseOrderPosition", "Integer")

_function(
    "GetPatientValue", _CODE, reads="patient",
    doc="A value of the patient's record, kept outside this form, by its concept code. It reads patient data, "
        "so a block cannot call it.",
)
_function("GetEncounterValue", _CODE, _REPEAT, _PERIOD, reads="encounter")
_function("GetEncounterObservationValue", _CODE, _REPEAT, _PERIOD, reads="encounter")
_function("GetEncounterConditionValue", _CODE, reads="encounter")
_function("GetObservationValue", _CODE, reads="encounter")
_function("GetConditionValue", _CODE, reads="encounter")
_function("GetHistoryObservation", _CODE, _PERIOD, _POSITION, _REPEAT, reads="history")
_function("GetHistoryObservationValue", _CODE, _PERIOD, _POSITION, _REPEAT, reads="history")
_function("GetHistoryObservationSince", _CODE, _SINCE, _POSITION, _REPEAT, reads="history")
_function("GetHistoryObservationValueSince", _CODE, _SINCE, _POSITION, _REPEAT, reads="history")
_function("GetHistoryObservationCodesSince", _CODE, _SINCE, returns="List<String>", reads="history")
_function("GetHistoryCondition", _CODE, reads="history")
_function("GetHistoryConditionValue", _CODE, reads="history")
_function("Retrieve", _CODE, Param("window", "String", optional=True), Param("field", "String", optional=True),
          reads="history")
_function("GetPractitionerValue", _CODE, reads="context")
_function("GetLocationValue", _CODE, reads="context")
_function("GetFacilityValue", _CODE, reads="context")

# ---- static functions: export settings, folded at load (feature/20261224-dmn-dispatch.md §1.3)

_function(
    "OutputStrategy", returns="String", static=True,
    doc="The key of the output being built (xlsform, cdss, cht, cht_hf, fhir, opensrp, …: the options key of "
        "its capability statement). Known at export: each output's form holds its own value.",
)
_function(
    "HasCapability",
    Param("name", "String", description="a feature, retrieval context or prefill context of the output's capability "
          "statement"),
    returns="Boolean", static=True,
    doc="True when the output being built has this capability: a feature (e.g. runtime_segment_dispatch), "
        "a retrieval context or a prefill context listed in its capability statement. Known at export: each "
        "output's form holds its own value.",
)
_function(
    "OutputOption",
    Param("path", "String", description="a path in the tricc.yaml outputs.<key> block, e.g. app_id"),
    returns="Any", static=True,
    doc="The value of a setting of the output being built: the path in its tricc.yaml outputs.<key> block, "
        "after the defaults of its capability statement; null when it is not set. Known at export: each "
        "output's form holds its own value.",
)
