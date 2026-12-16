from __future__ import annotations

import logging
from typing import Annotated, Any, Callable, Dict, ForwardRef, List, Optional, Union

from pydantic import BaseModel, PrivateAttr, StringConstraints
from strenum import StrEnum

from tricc_oo.converters.utils import generate_id, get_rand_name
from tricc_oo.models.ordered_set import OrderedSet

logger = logging.getLogger("default")

Expression = Annotated[str, StringConstraints(pattern=r".+")]

triccId = Annotated[str, StringConstraints(pattern=r"^[^\\/\: ]+$")]

triccName = Annotated[str, StringConstraints(pattern=r"^[^\s]+( [^\s]+)*$")]

b64 = Annotated[str, StringConstraints(pattern=r"^[^-A-Za-z0-9+/=]|=[^=]|={3,}$")]

END_NODE_FORMAT = "end_{}"


class TriccNodeType(StrEnum):
    # replace with auto ?
    note = "note"
    calculate = ("calculate",)
    output = ("output",)
    select_multiple = "select_multiple"
    select_one = "select_one"
    select_yesno = "select_one yesno"
    select_option = "select_option"
    decimal = "decimal"
    integer = "integer"
    text = "text"
    date = "date"
    rhombus = "rhombus"  # fetch data
    factor = "factor"  # sequence scoring: if path then reference else 0
    goto = "goto"  #: start the linked activity within the target activity
    start = "start"  #: main start of the algo
    activity_start = "activity_start"  #: start of an activity (link in)
    block_start = "block_start"  #: root of a reusable block (a template, never a start page)
    block = "block"  #: uses a block, inlining one copy of it built with its arguments
    parameters = "parameters"  #: draw.io only: a page's parameter declarations
    link_in = "link_in"
    link_out = "link_out"
    count = "count"  #: count the number of valid input
    add = "add"  # add counts
    container_hint_media = "container_hint_media"  # DEPRECATED
    activity = "activity"
    segment = "segment"  # activity container rooted at a main start (process page)
    help = "help-message"
    hint = "hint-message"
    exclusive = "not"
    # Draw.io odk_type for the acknowledge button. XLSForm still emits type `trigger`
    # (that is the ODK question type). `trigger` below is the old odk_type for the
    # same element. Neither is the `trigger` attribute (fields that recalculate a row)
    # or a PlanDefinition named-event trigger.
    acknowledge = "acknowledge"
    trigger = "trigger"
    end = "end"
    activity_end = "activity_end"
    edge = "edge"
    page = "container_page"
    not_available = "not_available"
    quantity = "quantity"
    bridge = "bridge"
    wait = "wait"
    operation = "operation"
    context = "context"
    diagnosis = "diagnosis"
    proposed_diagnosis = "proposed_diagnosis"
    input = "input"
    populate = "populate"
    remote_reference = "remote_reference"

    def __iter__(self):
        return iter(self.__members__.values())

    def __next__(self):
        return next(iter(self))


media_nodes = [
    TriccNodeType.note,
    TriccNodeType.select_multiple,
    TriccNodeType.select_one,
    TriccNodeType.decimal,
    TriccNodeType.integer,
    TriccNodeType.quantity,
    TriccNodeType.text,
]


class TriccBaseModel(BaseModel):
    id: triccId
    external_id: triccId = None
    tricc_type: TriccNodeType
    datatype: str = None
    instance: int = 0
    base_instance: Optional[TriccBaseModel] = None
    last: bool = None
    version: int = 1

    def get_datatype(self):
        return self.datatype or self.tricc_type

    def get_next_instance(self):
        if getattr(self, "instances", None):
            return max(100, *[n.instance for n in self.instances.values()]) + 1
        if getattr(self, "base_instance", None) and getattr(self.base_instance, "instances", None):
            return max(100, *[n.instance for n in self.base_instance.instances.values()]) + 1
        return max(100, self.instance) + 1

    def to_dict(self):
        return {key: value for key, value in vars(self).items() if not key.startswith("_")}

    def make_instance(self, nb_instance=None, **kwargs):
        if nb_instance is None:
            nb_instance = self.get_next_instance()
        instance = self.copy()
        attr_dict = self.to_dict()
        for attr, value in attr_dict.items():
            if not attr.startswith("_") and value is not None:
                try:
                    if isinstance(value, dict) and any(
                        type(v).__name__ == "TriccText" for v in value.values()
                    ):
                        setattr(
                            instance,
                            attr,
                            {k: (v.copy() if hasattr(v, "copy") else v) for k, v in value.items()},
                        )
                    elif hasattr(value, "copy"):
                        setattr(instance, attr, value.copy())
                    else:
                        setattr(instance, attr, value)
                except Exception as e:
                    logger.warning(f"Warning: Could not copy attribute {attr}: {e}")

        # change the id to avoid collision of name
        instance.id = generate_id(f"{self.id}{nb_instance}")
        instance.instance = int(nb_instance)
        instance.base_instance = self
        if hasattr(self, "instances"):
            self.instances[nb_instance] = instance

        # assign the defualt group
        # if activity is not None and self.group == activity.base_instance:
        #    instance.group = instance
        return instance

    def __eq__(self, other):
        if isinstance(other, self.__class__):
            return self.id == other.id
        else:
            return False

    def __ne__(self, other):
        return not self.__eq__(other)

    def __hash__(self):
        hash_value = hash(self.id)
        return hash_value

    def get_name(self):
        return f"{self.id}|{self.instance}|{self.version}"

    def __str__(self):
        return self.get_name()

    def __repr__(self):
        return f"{self.tricc_type}:{self.get_name()}({self.id})"

    def __init__(self, **data):
        if "id" not in data:
            data["id"] = generate_id(str(data))
        super().__init__(**data)


class TriccEdge(TriccBaseModel):
    tricc_type: TriccNodeType = TriccNodeType.edge
    source: Union[triccId, TriccNodeBaseModel]
    source_external_id: triccId = None
    target: Union[triccId, TriccNodeBaseModel]
    target_external_id: triccId = None
    value: Optional[str] = None


class TriccGroup(TriccBaseModel):
    tricc_type: TriccNodeType = TriccNodeType.page
    group: Optional[TriccBaseModel] = None
    activity: TriccBaseModel
    name: Optional[str] = None
    export_name: Optional[str] = None
    label: Optional[Union[str, Dict[str, str]]] = None
    relevance: Optional[Union[Expression, TriccOperation]] = None
    path_len: int = 0
    prev_nodes: OrderedSet[TriccBaseModel] = OrderedSet()
    # shown on its own form page; False as_group: only a frame on the canvas, its items join
    # the enclosing section; call: generated for a block (or inlined activity) call, a section
    # like an activity (feature/20261120-questionnaire-pages.md)
    page: bool = False
    as_group: bool = True
    call: bool = False

    def __init__(self, **data):
        super().__init__(**data)
        if self.name is None:
            self.name = generate_id(str(data))

    def gen_name(self):
        if self.name is None:
            self.name = get_rand_name(self.id)

    def get_name(self):
        result = str(super().get_name())
        name = getattr(self, "name", None)
        label = getattr(self, "label", None)

        if name:
            result = result + "|" + name
        label_str = label_text_for_name(label)
        if label_str:
            result = result + "|" + label_str
        if name and len(name) < 50:
            return result
        else:
            return result[:50]


FwTriccNodeBaseModel = ForwardRef("TriccNodeBaseModel")


def get_repeat(node) -> int:
    """Return effective repeat slot for concept instance scoping. Default 1."""
    if node is None:
        return 1
    value = getattr(node, "repeat", None)
    if value is None:
        return 1
    return int(value)


def get_repeat_authored(node) -> int:
    """Return the drawing/YAML repeat slot, ignoring activity-level override. Default 1."""
    if node is None:
        return 1
    value = getattr(node, "repeat_authored", None)
    if value is None:
        value = getattr(node, "repeat", None)
    if value is None:
        return 1
    return int(value)


# Display text after input load: plain str, multi-lang dict, or TriccText (ProseMirror document).
# ``Any`` avoids a forward-ref to ``TriccText`` (defined in tricc_oo.text.model).
DisplayText = Union[str, Dict[str, Any], Any]


def label_text_for_name(label) -> Optional[str]:
    """Extract a short human label fragment for get_name / logging.

    - plain str: as-is
    - multi-lang dict: first locale value (recursively)
    - TriccText: first text (skip interpolations)
    - TriccReference / concat without a static segment: skip (None)
    """
    if label is None:
        return None
    if isinstance(label, str):
        return label if label else None
    if isinstance(label, dict):
        if not label:
            return None
        return label_text_for_name(next(iter(label.values())))

    cls_name = type(label).__name__
    if cls_name == "TriccText":
        first = getattr(label, "first_text", None)
        if callable(first):
            return first()
        return None
    # Bare reference / node is not useful in super()/log ids
    if cls_name == "TriccReference":
        return None
    if cls_name == "TriccStatic":
        return label_text_for_name(getattr(label, "value", None))
    if cls_name == "TriccOperation":
        op = getattr(label, "operator", None)
        if str(op) == "concatenate" or op == TriccOperator.CONCATENATE:
            for part in getattr(label, "reference", None) or []:
                if type(part).__name__ == "TriccReference":
                    continue
                if type(part).__name__ == "TriccStatic":
                    text = label_text_for_name(getattr(part, "value", None))
                    if text:
                        return text
                    continue
                if isinstance(part, str) and part:
                    return part
                # skip resolved nodes / nested ops
            return None
        return None
    return None


class TriccNodeBaseModel(TriccBaseModel):
    path_len: int = 0
    group: Optional[Union[TriccGroup, FwTriccNodeBaseModel]] = None
    name: Optional[str] = None
    repeat: Optional[int] = None
    # Authored slot before activity_start.repeat override. Same-page recapture
    # skip is keyed on this, not effective get_repeat() (fix/20260914-skip-display-not-path.md).
    repeat_authored: Optional[int] = None
    export_name: Optional[str] = None
    label: Optional[DisplayText] = None
    next_nodes: OrderedSet[TriccNodeBaseModel] = OrderedSet()
    prev_nodes: OrderedSet[TriccNodeBaseModel] = OrderedSet()
    # will be generated based on the input
    expression: Optional[Union[Expression, TriccOperation, TriccReference, TriccStatic]] = None
    expression_inputs: List[Expression] = []
    activity: Optional[FwTriccNodeBaseModel] = None
    ref_def: Optional[Union[int, str]] = None  # for medal creator
    is_sequence_defined: bool = False
    # earlier versions of a node reached through its incoming nodes (a calculate drawn as the OR of
    # its incoming nodes, an end): ORed into its expression when it is built, not linked as
    # incoming nodes (feature/20261204-version-inheritance-at-export.md)
    inherited_versions: List[FwTriccNodeBaseModel] = []

    class Config:
        use_enum_values = True  # <--

    def __hash__(self):
        return hash(self.id)

    # to be updated while processing because final expression will be possible to build$
    # #only the last time the script will go through the node (all prev node expression would be created
    def get_name(self):
        result = self.__class__.__name__[9:]  # str(super().get_name())
        name = getattr(self, "name", None)
        label = getattr(self, "label", None)

        if name:
            result += f"|{name}|{self.instance}|{self.version}"
        label_str = label_text_for_name(label)
        if label_str:
            result += "|" + label_str
        if len(result) < 80:
            return result
        else:
            return result[:80]

    def make_instance(self, instance_nb=None, activity=None):
        instance = super().make_instance(instance_nb)
        instance.group = activity
        if hasattr(self, "activity") and activity is not None:
            instance.activity = activity
        next_nodes = OrderedSet()
        instance.next_nodes = next_nodes
        prev_nodes = OrderedSet()
        instance.prev_nodes = prev_nodes
        expression_inputs = []
        instance.expression_inputs = expression_inputs

        for attr in [
            "expression",
            "relevance",
            "default",
            "reference",
            "remote_reference",
            "expression_reference",
        ]:
            if getattr(self, attr, None):
                setattr(instance, attr, getattr(self, attr))

        return instance

    def gen_name(self):
        if self.name is None:
            self.name = get_rand_name(self.id)

    def get_references(self):
        return OrderedSet()


class TriccValueMixin:
    """What a literal (``TriccStatic``) and a reference (``TriccReference``) share.

    The two are siblings, not parent and child: ``isinstance(x, TriccStatic)`` is true only
    for a literal. Test ``(TriccStatic, TriccReference)`` where either fits.
    """

    def __init__(self, value):
        super().__init__(value=value)

    def get_datatype(self):
        """The data type of the value (fix/20261209-mixed-branch-types.md).

        ``"boolean"`` for a Python ``bool`` (tested first: ``bool`` is a subclass of ``int``),
        ``"number"`` for an ``int`` / ``float`` or a text that is all digits, ``"string"`` for any
        other text, ``None`` otherwise (a node used as a value).
        """
        if isinstance(self.value, bool):
            return "boolean"
        elif isinstance(self.value, (int, float)) or str(self.value).isnumeric():
            return "number"
        elif isinstance(self.value, str):
            return "string"
        return None

    def __eq__(self, other):
        if isinstance(other, self.__class__):
            return self.value == other.value
        else:
            return False

    def __ne__(self, other):
        return not self.__eq__(other)

    def __hash__(self):
        hash_value = hash(self.value)
        return hash_value

    def get_name(self):
        return self.value

    def __str__(self):
        return str(self.value)

    def __copy__(self):
        return type(self)(self.value)

    def copy(self, **argv):
        return self.__copy__()

    def __repr__(self):
        return self.__class__.__name__ + "|" + str(type(self.value)) + "|" + str(self.value)


class TriccStatic(TriccValueMixin, BaseModel):
    """A literal: text, number, boolean (or a node used as a value). Null is ``TriccNull``."""

    value: Union[str, float, int, bool, TriccNodeBaseModel]

    def get_references(self):
        return OrderedSet()


class TriccQuantity(TriccStatic):
    """A CQL quantity literal (``11500 'g'``, ``3 days``): a number with its UCUM unit.

    Decision table calls convert it to the column unit (an argument) or to the result unit (a
    value compared with a quantity result); elsewhere the strategies write its number.
    """

    unit: str

    def __init__(self, value, unit: str = "1"):
        BaseModel.__init__(self, value=value, unit=unit)

    def __eq__(self, other):
        return isinstance(other, TriccQuantity) and (self.value, self.unit) == (other.value, other.unit)

    def __hash__(self):
        return hash((self.value, self.unit))

    def __copy__(self):
        return TriccQuantity(self.value, self.unit)

    def __str__(self):
        return f"{self.value} '{self.unit}'"


class TriccReference(TriccValueMixin, BaseModel):
    """A reference to a node or concept by name (a ``"quoted"`` CQL identifier)."""

    value: str

    def get_datatype(self):
        """``None``: a name has no type of its own until it is bound to its node."""
        return None

    def get_references(self):
        return OrderedSet([self])


class TriccNull(BaseModel):
    """The null literal (CQL ``null``, FHIRPath ``{}``): no value.

    ``and`` / ``or`` / ``not`` follow the three-valued logic of FHIRPath / CQL; any other
    operator on null gives null. Each output writes it: CQL ``null``, FHIRPath ``{}``,
    XLSForm ``false()``. Not to be confused with no expression at all (``None``), which an
    output reads as "no condition".
    """

    value: None = None

    def __eq__(self, other):
        return isinstance(other, TriccNull)

    def __ne__(self, other):
        return not self.__eq__(other)

    def __hash__(self):
        return hash(TriccNull)

    def get_datatype(self):
        return None

    def get_references(self):
        return OrderedSet()

    def get_name(self):
        return "null"

    def __str__(self):
        return "null"

    def __repr__(self):
        return "TriccNull"

    def copy(self, **argv):
        return self


class TriccOperator(StrEnum):
    AND = "and"  # and between left and rights
    ADD_OR = "and_or"  # left and one of the righs
    # ADD_STRING: 'add_string'
    OR = "or"  # or between left and rights
    NATIVE = "native"  # default left is native expression
    ISTRUE = "istrue"  # left is right
    ISNOTTRUE = "isnottrue"
    ISFALSE = "isfalse"  # left is false
    ISNOTFALSE = "isnotfalse"  # left is false
    SELECTED = "selected"  # right must be la select and one or several options
    MORE_OR_EQUAL = "more_or_equal"
    LESS_OR_EQUAL = "less_or_equal"
    EQUAL = "equal"
    MORE = "more"
    NOTEQUAL = "not_equal"
    BETWEEN = "between"
    LESS = "less"
    CONTAINS = "contains"  # ref, txt Does CONTAINS make sense, like Select with wildcard
    NOTEXISTS = "notexists"
    EXISTS = "exists"
    NOT = "not"
    ISNULL = "isnull"
    ISNOTNULL = "isnotnull"
    ROUND = "round"

    CASE = "case"  # ref (equal value, res), (equal value,res)
    IFS = "ifs"  # (cond, res), (cond,res)
    IF = "if"  # cond val_true, val_false

    # CDSS Specific
    HAS_QUALIFIER = "has_qualifier"
    ZSCORE = "zscore"  # left table_name, right Y, gender give Z
    IZSCORE = "izscore"  # left table_name, right Z, gender give Y
    AGE_DAY = "age_day"  # age from dob
    AGE_MONTH = "age_month"  # age from dob
    AGE_YEAR = "age_year"  # age from dob
    DIVIDED = "divided"
    MULTIPLIED = "multiplied"
    PLUS = "plus"
    MINUS = "minus"
    MODULO = "modulo"
    COUNT = "count"
    CAST_NUMBER = "cast_number"
    CAST_INTEGER = "cast_integer"
    CAST_DECIMAL = "cast_decimal"
    # decision table call, expanded to IFS / LIST_IF before references are resolved:
    # [function name ('DMN', 'DMNFirst', 'DMNList' or an alias), table, *args, TUPLE?]
    DMN = "dmn"
    TUPLE = "tuple"  # CQL Tuple{ k: v }: [TriccStatic(k), v, ...] (named DMN arguments)
    # an expanded call kept for a strategy that evaluates tables itself (CHT dmn-<project>.js):
    # [inline expansion, table, policy, output, *one argument per input]
    DMN_CALL = "dmn_call"
    # an expanded calculate function kept for a strategy that writes the function itself (FHIR
    # Helper library): [inline expansion, function name, *one argument per parameter]
    FUNCTION_CALL = "function_call"
    LIST_IF = "list_if"  # [cond, value], ...: the values whose condition holds, in order
    POWER = "power"  # [base, exponent]
    FLOOR = "floor"
    COALESCE = "coalesce"
    GET_INHERITED_VALUE = "get_inherited_value"
    CAST_DATE = "cast_date"
    CAST_STRING = "cast_string"
    CAST_BOOLEAN = "cast_boolean"
    PARENTHESIS = "parenthesis"
    CONCATENATE = "concatenate"
    DATETIME_TO_DECIMAL = "datetime_to_decimal"
    DIAGNOSIS_LIST = "diagnosis_list"
    LENGTH = "length"
    NORMALIZE_SPACE = "normalize_space"
    MATCHES = "matches"
    COUNT_SELECTED = "count_selected"
    TODAY = "today"
    NOW = "now"
    ABS = "abs"
    MIN = "min"
    MAX = "max"
    SUM = "sum"
    FORMAT_DATE = "format_date"
    CONTENT_VERSION = "content_version"  # no operand, build version of the content
    # repeat TODO
    GET_REPEATED_VALUE = "get_repeated_value"
    GET_NUMBER_OF_REPEAT = "get_number_of_repeat"
    GET_HISTORY_VALUE = "get_history_value"


RETURNS_BOOLEAN = [
    TriccOperator.ADD_OR,
    TriccOperator.AND,
    TriccOperator.OR,
    TriccOperator.BETWEEN,
    TriccOperator.CONTAINS,
    TriccOperator.MATCHES,
    TriccOperator.EXISTS,
    TriccOperator.NOTEXISTS,
    TriccOperator.ISFALSE,
    TriccOperator.ISNOTFALSE,
    TriccOperator.ISNOTNULL,
    TriccOperator.ISTRUE,
    TriccOperator.ISNOTTRUE,
    TriccOperator.SELECTED,
    TriccOperator.HAS_QUALIFIER,
    TriccOperator.NOT,
    TriccOperator.NOTEQUAL,
    TriccOperator.MORE_OR_EQUAL,
    TriccOperator.LESS_OR_EQUAL,
    TriccOperator.EQUAL,
    TriccOperator.MORE,
    TriccOperator.LESS,
]

RETURNS_NUMBER = [
    TriccOperator.AGE_DAY,
    TriccOperator.AGE_MONTH,
    TriccOperator.AGE_YEAR,
    TriccOperator.ZSCORE,
    TriccOperator.IZSCORE,
    TriccOperator.ROUND,
    TriccOperator.DATETIME_TO_DECIMAL,
    TriccOperator.PLUS,
    TriccOperator.MINUS,
    TriccOperator.DIVIDED,
    TriccOperator.MULTIPLIED,
    TriccOperator.COUNT,
    TriccOperator.MODULO,
    TriccOperator.CAST_NUMBER,
    TriccOperator.CAST_INTEGER,
    TriccOperator.CAST_DECIMAL,
    TriccOperator.FLOOR,
    TriccOperator.POWER,
    TriccOperator.GET_NUMBER_OF_REPEAT
]

RETURNS_DATE = [TriccOperator.CAST_DATE]

RETURNS_LIST = [TriccOperator.DIAGNOSIS_LIST, TriccOperator.LIST_IF]

RETURNS_STRING = [
    TriccOperator.CONCATENATE,
    TriccOperator.NORMALIZE_SPACE,
    TriccOperator.CONTENT_VERSION,
]

RETURNS_CONCEPT = [
    TriccOperator.GET_HISTORY_VALUE,
    TriccOperator.GET_REPEATED_VALUE,
    TriccOperator.GET_INHERITED_VALUE
]

OPERATION_LIST = {
    ">=": TriccOperator.MORE_OR_EQUAL,
    "<=": TriccOperator.LESS_OR_EQUAL,
    "==": TriccOperator.EQUAL,
    "!=": TriccOperator.NOTEQUAL,
    "=": TriccOperator.EQUAL,
    ">": TriccOperator.MORE,
    "<": TriccOperator.LESS,
}


class TriccOperation(BaseModel):
    tricc_type: TriccNodeType = TriccNodeType.operation
    operator: TriccOperator = TriccOperator.NATIVE
    reference: OrderedSet[
        Union[
            TriccStatic,
            TriccNull,
            TriccNodeBaseModel,
            TriccOperation,
            TriccReference,
            Expression,
            List[
                Union[
                    TriccStatic,
                    TriccNull,
                    TriccNodeBaseModel,
                    TriccOperation,
                    TriccReference,
                    Expression,
                ]
            ],
        ]
    ] = []
    # set by the CQL parser on a call to a function that retrieves stored data (§18.5)
    retrieves_stored_data: bool = False
    _struct_hash: Optional[int] = PrivateAttr(default=None)
    _origin_sig: Optional[int] = PrivateAttr(default=None)

    def __str__(self):
        str_ref = map(str, self.reference)
        return f"{self.operator}({', '.join(map(str, str_ref))})"

    def __hash__(self):
        cached = self._struct_hash
        if cached is None:
            cached = hash(expression_structural_key(self, name_only=False))
            object.__setattr__(self, "_struct_hash", cached)
        return cached

    def __repr__(self):
        str_ref = map(repr, self.reference)
        return f"TriccOperation:{self.operator}({', '.join(map(str, str_ref))})"

    def __eq__(self, other):
        if other is self:
            return True
        if not isinstance(other, TriccOperation):
            return False
        if self.operator != other.operator:
            return False
        refs = self.reference or []
        orefs = other.reference or []
        if len(refs) != len(orefs):
            return False
        return all(a == b for a, b in zip(refs, orefs))

    def __init__(self, operator, reference=None, **kwargs):
        if reference is None:
            reference = []
        # Kept for call-site compatibility; origin is now a lazy name-only hash.
        kwargs.pop("_bypass_origin", False)
        provided_origin = kwargs.pop("origin", None)
        super().__init__(operator=operator, reference=reference, **kwargs)
        object.__setattr__(self, "_struct_hash", None)
        object.__setattr__(self, "_origin_sig", None)
        if provided_origin is not None:
            self.origin = provided_origin

    def get_datatype(self, call_type: Optional[Callable[["TriccOperation"], Optional[str]]] = None):
        """The data type of the result (fix/20261209-mixed-branch-types.md).

        Args:
            call_type: Types an unexpanded call (``DMN``, ``NATIVE``) from the project
                (:func:`tricc_oo.visitors.expression_checks.call_datatype`); without it such a
                call is untyped. A call is never typed from its first operand.

        Returns:
            ``"boolean"``, ``"number"``, ``"date"``, ``"string"``, ``"list"``, ``"mixed"`` (an
            ``IF`` / ``IFS`` / ``CASE`` whose result branches have different types, see
            :func:`branch_datatype`), another type read from a node, or ``None`` (untyped).
        """
        if self.operator in RETURNS_BOOLEAN:
            return "boolean"
        elif self.operator in RETURNS_NUMBER:
            return "number"
        elif self.operator in RETURNS_DATE:
            return "date"
        elif self.operator in RETURNS_STRING:
            return "string"
        elif self.operator in RETURNS_LIST:
            return "list"
        elif self.operator in RETURNS_CONCEPT:
            return self.get_reference_datatype(self.reference[:1])
        elif self.operator == TriccOperator.PARENTHESIS:
            return expression_datatype(self.reference[0], call_type) if self.reference else None
        elif self.operator in (TriccOperator.DMN, TriccOperator.NATIVE):
            return call_type(self) if call_type is not None else None
        elif self.operator in (TriccOperator.DMN_CALL, TriccOperator.FUNCTION_CALL):
            # operand 0 is the expanded body (the definition), not an argument
            return self.get_reference_datatype(self.reference[:1])
        elif self.operator in (TriccOperator.IF, TriccOperator.IFS, TriccOperator.CASE):
            return branch_datatype(branch_values(self), call_type)
        else:
            return self.get_reference_datatype(self.reference)

    def simplify(self):
        """The simplest equivalent of this operation (see ``tricc_oo.models.simplify``)."""
        from tricc_oo.models.simplify import simplify_operation

        return simplify_operation(self)

    def _invalidate_identity_cache(self):
        object.__setattr__(self, "_struct_hash", None)
        object.__setattr__(self, "_origin_sig", None)

    @property
    def origin_signature(self):
        """Name-only structural hash used for calculate inheritance grouping."""
        cached = self._origin_sig
        if cached is None:
            cached = hash(expression_structural_key(self, name_only=True))
            object.__setattr__(self, "_origin_sig", cached)
        return cached

    @property
    def origin(self):
        """Backward-compatible alias of origin_signature (an int, not a cloned tree)."""
        return self.origin_signature

    @origin.setter
    def origin(self, value):
        if value is None:
            object.__setattr__(self, "_origin_sig", None)
        elif isinstance(value, int):
            object.__setattr__(self, "_origin_sig", value)
        else:
            object.__setattr__(self, "_origin_sig", hash(expression_structural_key(value, name_only=True)))

    def get_reference_datatype(self, references):
        """The data type of the first operand of ``references`` (``None`` when there is none)."""
        return expression_datatype(references[0]) if references else None

    def get_references(self):
        predecessor = OrderedSet()
        if isinstance(self.reference, list):
            for reference in self.reference:
                self._process_reference(reference, predecessor)
        else:
            raise NotImplementedError("cannot find predecessor of a str")
        return predecessor

    def _process_reference(self, reference, predecessor):
        if isinstance(reference, list):
            for e in reference:
                self._process_reference(e, predecessor)
        elif isinstance(reference, TriccOperation):
            subs = reference.get_references()
            for s in subs:
                predecessor.add(s)
        elif issubclass(reference.__class__, (TriccNodeBaseModel, TriccReference)):
            predecessor.add(reference)

    def get_stored_data(self) -> bool:
        """Whether this operation, or any operation inside it, retrieves stored data.

        ``retrieves_stored_data`` is set by the CQL parser on a call to a function of
        ``tricc_oo/lang/functions.json`` (``reads``) (patient, encounter, history or
        context readers; feature/20261111-block-params-and-start-node.md §18.5). A retrieval
        (``Retrieve(...)`` or ``"#name"``, a reference to ``#…``) reads stored data too
        (feature/20261125-requires-and-implied-retrievals.md §3).

        Returns:
            True when this operation's own flag is set or a child operation's is, or it
            references a retrieval.
        """
        if self.retrieves_stored_data:
            return True
        pending = list(self.reference or [])
        while pending:
            item = pending.pop()
            if isinstance(item, list):
                pending.extend(item)
            elif isinstance(item, TriccOperation) and item.get_stored_data():
                return True
            elif isinstance(item, TriccReference) and isinstance(item.value, str) and item.value.startswith("#"):
                return True
        return False

    def append(self, value):
        self.reference.append(value)
        self._invalidate_identity_cache()

    def replace_node(self, old_node, new_node):
        if isinstance(self.reference, list):
            for key in [i for i, x in enumerate(self.reference)]:
                self.reference[key] = self._replace_reference(self.reference[key], new_node, old_node)
        elif self.reference is not None:
            raise NotImplementedError(f"cannot manage {self.reference.__class__}")
        self._invalidate_identity_cache()

    def _replace_reference(self, reference, new_node, old_node):
        if isinstance(reference, list):
            for key in [i for i, x in enumerate(reference)]:
                reference[key] = self._replace_reference(reference[key], new_node, old_node)
        if isinstance(reference, TriccOperation):
            reference.replace_node(old_node, new_node)
        elif issubclass(reference.__class__, (TriccNodeBaseModel, TriccReference)) and reference == old_node:
            reference = new_node
            # to cover the options
            if (
                hasattr(reference, "select")
                and hasattr(new_node, "select")
                and issubclass(reference.select.__class__, TriccNodeBaseModel)
            ):
                self.replace_node(reference.select, new_node.select)
        return reference

    def __copy__(self, keep_node=False, **kwargs):
        # Create a new instance
        if keep_node:
            reference = [e for e in self.reference]
        else:
            reference = [
                (
                    e.copy(**kwargs)
                    if isinstance(e, TriccOperation)
                    else (
                        e.copy() if isinstance(e, (TriccReference, TriccOperation))
                        else (
                            TriccReference(e.name) if hasattr(e, "name") else e
                        )
                    )
                )
                for e in self.reference
            ]

        new_instance = type(self)(self.operator, reference, **kwargs)
        # Copy attributes (shallow copy for mutable attributes)

        return new_instance

    def copy(self, keep_node=False, **kwargs):
        return self.__copy__(keep_node, **kwargs)

    def update_origin(self):
        """Invalidate and refresh the name-only origin signature after mutating .reference.

        Call explicitly after assigning or appending to ``.reference`` outside
        ``append`` / ``replace_node``.
        """
        self._invalidate_identity_cache()
        return self.origin_signature


#: data types read as one value type when the branches of an if / case are compared
#: (fix/20261209-mixed-branch-types.md); any other name (a node type) is not a value type
_VALUE_TYPES = {
    "boolean": "boolean",
    "number": "number",
    "integer": "number",
    "decimal": "number",
    "quantity": "number",
    "string": "string",
    "text": "string",
    "date": "date",
    "datetime": "date",
    "list": "list",
}


def value_type(datatype: Any) -> Optional[str]:
    """``boolean``, ``number``, ``string``, ``date`` or ``list`` for a data type name, else None.

    ``integer`` / ``decimal`` / ``quantity`` read as ``number``, ``text`` as ``string``,
    ``dateTime`` as ``date`` (table column types, FHIR types); ``mixed`` and node types are None.
    """
    return _VALUE_TYPES.get(datatype.lower()) if isinstance(datatype, str) else None


def branch_values(op: "TriccOperation") -> List[Any]:
    """The result branches of an ``IF`` / ``IFS`` / ``CASE``: not the conditions, not the value
    a value ``CASE`` tests (its first operand when that is not a ``[condition, value]`` pair)."""
    refs = list(op.reference or [])
    if op.operator == TriccOperator.IF:
        return refs[1:]
    if op.operator == TriccOperator.CASE and refs and not isinstance(refs[0], list):
        refs = refs[1:]
    return [r[-1] if isinstance(r, list) else r for r in refs]


def expression_datatype(expr: Any, call_type: Optional[Callable] = None) -> Optional[str]:
    """The data type of an operand: an operation, a literal, a reference, a node or a raw value.

    A raw ``bool`` / ``int`` / ``float`` is typed like a literal; a raw ``str`` (a name) is None.
    """
    if isinstance(expr, TriccOperation):
        return expr.get_datatype(call_type)
    if isinstance(expr, (bool, int, float)):
        return TriccStatic(expr).get_datatype()
    getter = getattr(expr, "get_datatype", None)
    return getter() if callable(getter) else None


def _weak_branch(value: Any) -> bool:
    """A branch whose type is not known from the expression: a node, a reference, null."""
    if isinstance(value, TriccOperation):
        return False
    if isinstance(value, TriccStatic):
        return not isinstance(value.value, (bool, int, float, str))
    return not isinstance(value, (bool, int, float))


def branch_datatype(values: List[Any], call_type: Optional[Callable] = None) -> Optional[str]:
    """The type of a branching expression from its result branches (fix/20261209-mixed-branch-types.md).

    1. ``null``, an untyped call and a ``mixed`` branch have no type and are ignored.
    2. A node or a reference is weak: ignored, unless no branch has a value type; then the first
       weak type is kept.
    3. The value types left: none → None, one → that type, more → ``"mixed"``. A text literal
       made of digits (typed ``number``) next to text branches counts as ``string``.
    """
    typed = []
    weak = None
    for value in values:
        if _weak_branch(value):
            if weak is None:
                weak = expression_datatype(value)
            continue
        kind = value_type(expression_datatype(value, call_type))
        if kind:
            typed.append((kind, isinstance(value, TriccStatic) and isinstance(value.value, str)))
    kinds = {kind for kind, _ in typed}
    if kinds == {"number", "string"} and all(text for kind, text in typed if kind == "number"):
        kinds = {"string"}
    if not kinds:
        return weak
    return kinds.pop() if len(kinds) == 1 else "mixed"


def expression_structural_key(obj, name_only=False):
    """Hashable structural identity for expression trees.

    Live identity (``name_only=False``) keys graph nodes by ``id``. Origin
    identity (``name_only=True``) keys them by ``name``, matching the old
    cleaned ``TriccReference`` clone used for inheritance grouping.
    """
    if obj is None:
        return ("none",)
    if isinstance(obj, bool):
        return ("bool", obj)
    if isinstance(obj, (int, float)):
        return ("num", obj)
    if isinstance(obj, str):
        return ("str", obj)
    if isinstance(obj, TriccOperation):
        return (
            "op",
            str(obj.operator),
            tuple(expression_structural_key(c, name_only) for c in (obj.reference or [])),
        )
    if isinstance(obj, TriccReference):
        return ("ref", obj.value)
    if isinstance(obj, TriccStatic):
        return ("static", expression_structural_key(obj.value, name_only))
    if isinstance(obj, TriccNull):
        return ("null",)
    if isinstance(obj, (list, tuple, OrderedSet)):
        return ("list", tuple(expression_structural_key(c, name_only) for c in obj))
    if issubclass(obj.__class__, TriccNodeBaseModel):
        if name_only:
            return ("ref", getattr(obj, "name", None) or obj.id)
        return ("node", obj.id)
    return ("other", type(obj).__name__, repr(obj))


# function that make multipat  and
# @param argv list of expression to join with and
def clean_and_list(argv):
    for a in list(argv):
        if isinstance(a, TriccOperation) and a.operator == TriccOperator.AND:
            argv.remove(a)
            return clean_and_list([*argv, *a.reference])
        elif a == TriccStatic(True) or a is True:
            argv.remove(a)
        elif a == TriccStatic(False):
            return [TriccStatic(False)]

    internal = list(set(argv))
    for a in internal:
        for b in internal[internal.index(a) + 1:]:
            if not_clean(a) == b or not_clean(b) == a:
                return [TriccStatic(False)]
    return sorted(list(set(argv)), key=str)


def not_clean(a):
    new_operator = None
    if a is None or isinstance(a, str) and a == "":
        return TriccStatic(False)
    elif isinstance(a, TriccStatic) and a == TriccStatic(False):
        return TriccStatic(True)
    elif isinstance(a, TriccStatic) and a == TriccStatic(True):
        return TriccStatic(False)
    elif isinstance(a, TriccOperation) and a.operator == TriccOperator.ISTRUE:
        new_operator = TriccOperator.ISNOTTRUE
    elif isinstance(a, TriccOperation) and a.operator == TriccOperator.ISNOTTRUE:
        new_operator = TriccOperator.ISTRUE
    elif isinstance(a, TriccOperation) and a.operator == TriccOperator.ISFALSE:
        new_operator = TriccOperator.ISNOTFALSE
    elif isinstance(a, TriccOperation) and a.operator == TriccOperator.ISNOTFALSE:
        new_operator = TriccOperator.ISFALSE
    elif isinstance(a, TriccOperation) and a.operator == TriccOperator.ISNULL:
        new_operator = TriccOperator.ISNOTNULL
    elif isinstance(a, TriccOperation) and a.operator == TriccOperator.ISNOTNULL:
        new_operator = TriccOperator.ISNULL
    elif isinstance(a, TriccOperation) and a.operator == TriccOperator.LESS:
        new_operator = TriccOperator.MORE_OR_EQUAL
    elif isinstance(a, TriccOperation) and a.operator == TriccOperator.MORE:
        new_operator = TriccOperator.LESS_OR_EQUAL
    elif isinstance(a, TriccOperation) and a.operator == TriccOperator.LESS_OR_EQUAL:
        new_operator = TriccOperator.MORE
    elif isinstance(a, TriccOperation) and a.operator == TriccOperator.MORE_OR_EQUAL:
        new_operator = TriccOperator.LESS
    elif isinstance(a, TriccOperation) and a.operator == TriccOperator.EXISTS:
        new_operator = TriccOperator.NOTEXISTS
    elif isinstance(a, TriccOperation) and a.operator == TriccOperator.NOTEXISTS:
        new_operator = TriccOperator.EXISTS
    elif isinstance(a, TriccOperation) and a.operator == TriccOperator.NOT:
        return a.reference[0]

    if new_operator:
        return TriccOperation(new_operator, a.reference)

    elif not isinstance(a, TriccOperation) and issubclass(a.__class__, object):
        return TriccOperation(operator=TriccOperator.NOTEXISTS, reference=[a])
    else:
        return TriccOperation(TriccOperator.NOT, [a])


# function that generate remove unsure condition
# @param list_or
# @param and elm use upstream
def clean_or_list(list_or, elm_and=None):
    if len(list_or) == 1:
        return list(list_or)
    if TriccStatic(True) in list_or:
        return [TriccStatic(True)]
    for a in list(list_or):
        if isinstance(a, TriccOperation) and a.operator == TriccOperator.OR:
            list_or.remove(a)
            return clean_or_list([*list_or, *a.reference])
        elif a == TriccStatic(False) or a is False or a == 0:
            list_or.remove(a)
        elif a == TriccStatic(True) or a is True or a == 1 or (elm_and is not None and not_clean(a) in list_or):
            return [TriccStatic(True)]
            # if there is x and not(X) in an OR list them the list is always true
        elif elm_and is not None and (not_clean(a) == elm_and or a == elm_and):
            list_or.remove(a)
    internal = list(list_or)
    for a in internal:
        for b in internal[internal.index(a) + 1:]:
            if not_clean(b) == a:
                return [TriccStatic(True)]
    if len(list_or) == 0:
        return []

    return sorted(list(set(list_or)), key=repr)


_AND_JOIN_CACHE = {}
_OR_JOIN_CACHE = {}


def clear_operation_join_cache():
    """Drop memoized AND/OR joins (call at the start of each conversion walk)."""
    _AND_JOIN_CACHE.clear()
    _OR_JOIN_CACHE.clear()


def and_join(argv):
    argv = clean_and_list(argv)
    if len(argv) == 0:
        return ""
    elif len(argv) == 1:
        return argv[0]
    key = tuple(id(a) for a in argv)
    cached = _AND_JOIN_CACHE.get(key)
    if cached is not None:
        return cached
    op = TriccOperation(TriccOperator.AND, argv)
    _AND_JOIN_CACHE[key] = op
    return op


def string_join(left: Union[str, TriccOperation], right: Union[str, TriccOperation]) -> TriccOperation:
    """
    Concatenates two arguments (strings or TriccOperation) into a TriccOperation with CONCATENATE operator.
    If either argument is a TriccOperation with CONCATENATE operator, its operands are merged into the result.
    """
    # Initialize operands list for the new TriccOperation
    operands: List[Union[str, TriccOperation]] = []

    # Check if left is a TriccOperation with CONCATENATE
    if isinstance(left, TriccOperation) and left.operator == TriccOperator.CONCATENATE:
        operands.extend(left.reference)  # Merge left's operands
    else:
        operands.append(left)  # Add left as-is

    # Check if right is a TriccOperation with CONCATENATE
    if isinstance(right, TriccOperation) and right.operator == TriccOperator.CONCATENATE:
        operands.extend(right.reference)  # Merge right's operands
    else:
        operands.append(right)  # Add right as-is

    # Return a new TriccOperation with the merged operands
    return TriccOperation(operator=TriccOperator.CONCATENATE, reference=operands)


def or_join(list_or, elm_and=None):
    cleaned_list = clean_or_list(set(list_or), elm_and)
    if len(cleaned_list) == 1:
        return cleaned_list[0]
    elif len(cleaned_list) > 1:
        key = (elm_and is not None, tuple(id(a) for a in cleaned_list))
        cached = _OR_JOIN_CACHE.get(key)
        if cached is not None:
            return cached
        op = TriccOperation(TriccOperator.OR, cleaned_list)
        _OR_JOIN_CACHE[key] = op
        return op
    else:
        logger.error("empty or list")


# function that make a 2 part NAND
# @param left part
# @param right part
def nand_join(left, right):
    # no term is considered as True
    left_issue = left is None or left == ""
    right_issue = right is None or right == ""
    left_neg = left is False or left == 0 or left == "0" or left == TriccStatic(False)
    right_neg = right is False or right == 0 or right == "0" or right == TriccStatic(False)
    if left_issue and right_issue:
        logger.critical("and with both terms empty")
    elif left_issue:
        logger.debug("and with empty left term")
        return not_clean(right)
    elif left == "1" or left == 1 or left == TriccStatic(True):
        return not_clean(right)
    elif right_issue:
        logger.debug("and with empty right term")
        return TriccStatic(False)
    elif right == "1" or right == 1 or left_neg or right == TriccStatic(True):
        return TriccStatic(False)
    elif right_neg:
        return left
    else:
        return and_join([left, not_clean(right)])


TriccGroup.update_forward_refs()
