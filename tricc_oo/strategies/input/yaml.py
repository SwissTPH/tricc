"""
YAML Input Strategy for TRICC.

This strategy allows loading a simplified, human-readable YAML representation
of activities instead of draw.io files. It is primarily intended for:

- Focused unit and regression testing of core transformations
  (inheritance/versioning, calculate loading, relevance propagation, etc.)
- Creating minimal reproducible examples for bugs or new features

It is **not** intended as a replacement for draw.io clinical authoring.

The format supports one or more activities per file. Each activity declares
nodes (with options for selects) and edges. Expressions are provided as strings
and parsed using the existing expression infrastructure.
"""

import copy
import logging
from typing import Any, Dict, List, Optional, Type, Union

import yaml
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, PrivateAttr, ValidationError, model_validator

from tricc_oo.strategies.input.base_input_strategy import BaseInputStrategy
from tricc_oo.strategies.input.param_build import ParamBuild, calculate_code_system_key
from tricc_oo.models.ocl import get_data_type
from tricc_oo.models.params import (
    E_ABSTRACT_SELECTED,
    E_PARAM_CONFLICT,
    E_PARAM_PLACEHOLDER,
    E_PARAM_TYPE,
    E_PARAM_UNKNOWN,
    EXPRESSION,
    TEXT,
    CallSite,
    ParamSpec,
    Template,
    TriccParamError,
    has_placeholder,
    literal_arg_names,
    placeholder_names,
    raw_placeholder_names,
    substitute,
)
from tricc_oo.converters.utils import generate_id
from tricc_oo.converters.datadictionnary import add_concept, concept_display_text, find_concept, is_template_concept
from tricc_oo.converters.xml_to_tricc import (
    _get_name,
    get_concept_type,
    assign_rhombus_path,
    parse_expression,
    load_expressions,
    TriccRhombusError,
    parse_bool_attribute,
    check_page_as_group,
    dissolve_inline_groups,
    process_edge_label,
    propagate_activity_repeat,
    shield_required,
)
from tricc_oo.visitors.tricc import (
    assign_not_available_parent,
    get_select_not_available_options,
    get_select_yes_no_options,
    set_prev_next_node,
)
from tricc_oo.visitors.utils import PROCESSES
from tricc_oo.strategies.registry import register_input_strategy

# Core models
from tricc_oo.models.tricc import (
    TriccNodeCalculateBase,
    TriccIntervention,
    TriccNodeActivity,
    TriccSegment,
    TriccEdge,
    TriccNodeMainStart,
    node_container_for_root,
    TriccNodeNote,
    TriccNodeSelectOne,
    TriccNodeSelectMultiple,
    TriccNodeSelectYesNo,
    TriccNodeSelectNotAvailable,
    TriccNodeSelectOption,
    TriccNodeInteger,
    TriccNodeDecimal,
    TriccNodeQuantity,
    TriccNodeText,
    TriccNodeGoTo,
    TriccNodeBlock,
    TriccNodeLinkIn,
    TriccNodeLinkOut,
)
from tricc_oo.models.base import TriccGroup, TriccNodeType, TriccOperation, TriccOperator, TriccStatic

# Nodes defined in calculate.py
from tricc_oo.converters.duration import coerce_optional_duration
from tricc_oo.models.calculate import (
    TriccNodeCalculate,
    TriccNodeCreateTask,
    TriccNodeRhombus,
    TriccNodeActivityStart,
    TriccNodeBlockStart,
    TriccNodeActivityEnd,
    TriccNodeEnd,
    TriccNodePopulate,
    TriccNodeProposedDiagnosis,
    TriccNodeDiagnosis,
    TriccRhombusMixIn,
    TriccNodeWait,
    TriccNodeBridge,
)

logger = logging.getLogger("default")


# ---------------------------------------------------------------------------
# YAML Test Format Schema (Pydantic)
# ---------------------------------------------------------------------------

class YamlModel(BaseModel):
    """Unknown keys are ignored, e.g. the frontend's presentation-only ``ui`` blocks
    (geometry, viewport, waypoints), edge ``id`` or ``formatVersion``."""
    model_config = ConfigDict(extra="ignore", populate_by_name=True)


class YamlConceptRef(YamlModel):
    """Link to a project CodeSystem concept; ``system`` is a CodeSystem name, id or url."""
    code: str
    system: Optional[str] = None


# A plain string is a concept code in any project CodeSystem.
ConceptRef = Union[str, YamlConceptRef]


class YamlOption(YamlModel):
    """Option for select_one / select_multiple / select_yesno.

    Without ``label`` the text comes from the option's concept (``concept``, else
    ``name``) in the project terminology. ``name`` defaults to the concept code.
    """
    id: str
    name: Optional[str] = None
    label: Optional[str] = None
    concept: Optional[ConceptRef] = None
    relevance: Optional[str] = None
    # the "none of these" answer, as the draw.io ``is_none`` attribute
    is_none: bool = False


class YamlNode(YamlModel):
    """
    Declarative representation of a TRICC node in YAML.

    Only a subset of fields is supported in the initial implementation.
    Add fields here as needed for more advanced test scenarios.

    ``label`` / ``hint`` / ``help`` left out are read from the node's concept
    (``concept``, else ``name``) in the project terminology (tricc.yaml
    ``terminology``): ``display`` and the ``hint`` / ``help`` designations in the
    default language. Inline text wins.
    """
    id: str
    type: str  # e.g. "integer", "select_one", "calculate", "rhombus", ...
    name: Optional[str] = None
    label: Optional[str] = None
    process: Optional[str] = None
    # bool / 1 / "yes" or a boolean expression string. Shielded before the node is built.
    required: Optional[Union[bool, int, float, str]] = None
    relevance: Optional[str] = None
    calculate: Optional[str] = None          # for calculate nodes
    expression: Optional[str] = None         # for rhombus / some calculates
    reference: Optional[str] = None          # for rhombus / some calculates
    save: Optional[str] = None
    # a string only while a {{placeholder}} is unrendered (templates)
    min: Optional[Union[int, float, str]] = None
    max: Optional[Union[int, float, str]] = None
    options: List[YamlOption] = Field(default_factory=list)
    # For goto / link / block nodes
    link: Optional[str] = None
    # block / goto: parameter values for the called page (literals, {system, code}, "{{ref}}")
    args: Optional[Dict[str, Any]] = None
    # decision node: a configuration choice resolved at build time (static pruning: not yet)
    static: Optional[bool] = None
    instance: Optional[int] = 1
    repeat: Optional[int] = None
    # activity_start / goto / block_start / block: own form page; as_group: a section (True)
    # or inline in the caller (False) (feature/20261120-questionnaire-pages.md). Read as
    # booleans by parse_bool_attribute; anything else is warned about and ignored.
    page: Optional[Any] = None
    as_group: Optional[Any] = Field(default=None, validation_alias=AliasChoices("asGroup", "as_group"))
    # id of the activity group framing the node
    group: Optional[str] = None
    context: Optional[str] = None
    period: Optional[str] = None
    # populate: the concept read, a code or {system, code} (default: the node name; #34)
    source: Optional[ConceptRef] = None
    # quantity questions (and populate nodes reading one) carry a unit of measure
    unit: Optional[str] = None
    unit_system: Optional[str] = None
    unit_code: Optional[str] = None
    # populate: FHIR item type of the value being read back (e.g. "quantity")
    data_type: Optional[str] = None
    concept_type: Optional[str] = None
    # start node only. Legacy: names the form only without tricc.yaml interventions
    # (use interventions[].name). ``formId`` accepted too.
    form_id: Optional[str] = Field(default=None, validation_alias=AliasChoices("form_id", "formId"))
    hint: Optional[str] = None
    help: Optional[str] = None
    concept: Optional[ConceptRef] = None
    # proposed_diagnosis / diagnosis. Copied only when the node type's attr list names them.
    severity: Optional[str] = None
    remote_reference: Optional[str] = None
    trigger: Optional[str] = None
    priority: Optional[int] = None
    # questions: a CQL condition on the answer ($this) and the text shown when it fails
    constraint: Optional[str] = None
    constraint_message: Optional[str] = Field(
        default=None, validation_alias=AliasChoices("constraintMessage", "constraint_message")
    )
    # create_task (feature/20261208-create-task-fhir.md): target intervention, CQL condition,
    # ISO-8601 or UCUM delay
    intervention: Optional[str] = None
    condition: Optional[str] = None
    delay: Optional[str] = None
    # a segment page's start (written by converters/segments, never by authors): its dispatch condition, an
    # operation tree read as it is, not parsed (feature/20261224-dmn-dispatch.md §2.2)
    relevance_operation: Optional[Any] = Field(default=None, alias="x-tricc-relevance")


ROOT_TYPES = ("start", "activity_start", "block_start")
# the inputs and calculates of a block: its outputs unless ``outputs`` says otherwise (§18.2)
FIELD_TYPES = (
    "integer", "decimal", "quantity", "text", "date", "select_one", "select_multiple", "select_yesno",
    "calculate", "add", "count", "diagnosis", "proposed_diagnosis",
)
CALL_TYPES = ("block", "goto")
# first names of block_start / block, still read
TYPE_ALIASES = {"snippet_start": "block_start", "snippet": "block"}

# Nodes whose label is not display text (it is the parse context of their expression).
NO_CONCEPT_TEXT_TYPES = {
    "calculate", "rhombus", "wait", "bridge", "link_in", "link_out", "create_task", "continue_with",
}
# label: the questionnaire text, else the display (feature/20261218-concept-texts-q-display-and-message-tree.md)
TEXT_FIELD_USES = {"label": "q-display", "hint": "hint", "help": "help"}


class YamlGroup(YamlModel):
    """A frame around nodes, as a draw.io ``container_page`` (feature/20261009-yaml-page-groups.md).

    ``page``: shown on its own form page; ``asGroup: false``: only a frame, its nodes join the
    enclosing section (feature/20261120-questionnaire-pages.md).
    """
    id: str
    name: Optional[str] = None
    label: Optional[Union[str, Dict[str, str]]] = None
    parent: Optional[str] = None
    page: Optional[Any] = None
    as_group: Optional[Any] = Field(default=None, validation_alias=AliasChoices("asGroup", "as_group"))


class YamlEdge(YamlModel):
    """Edge between two nodes. 'value' is used for conditional (rhombus) edges."""
    source: str
    target: str
    value: Optional[str] = None


class YamlActivity(YamlModel):
    """
    One activity (equivalent to one draw.io page/tab).
    """
    id: str
    # defaults to the id
    title: Optional[str] = None
    process: str = "main"
    # free tags; a CPG process name among them is a process label (feature/20261224-dmn-dispatch.md §2.1)
    labels: List[str] = Field(default_factory=list)
    nodes: List[YamlNode]
    edges: List[YamlEdge] = Field(default_factory=list)
    groups: List[YamlGroup] = Field(default_factory=list)
    applicability: Optional[str] = None
    # names the activity in outputs (else the title slug)
    name: Optional[str] = None
    # plain-language twin of ``applicability``, a string or {lang: text}; informational
    intent: Optional[Union[str, Dict[str, str]]] = None
    # Legacy: names the form only without tricc.yaml interventions (use
    # interventions[].name). Read for a start node that has none. ``formId`` accepted too.
    form_id: Optional[str] = Field(default=None, validation_alias=AliasChoices("form_id", "formId"))

    # declared and computed parameters, ``{name, type, options?, default?, required?}``
    params: List[Dict[str, Any]] = Field(default_factory=list)
    # a block's outputs (template names of inner inputs / calculates); None: all, []: none
    outputs: Optional[List[str]] = None
    # prerequisite concepts, read from the encounter
    # (feature/20261125-requires-and-implied-retrievals.md §1); extension contract (§9): read, not used yet
    requires: List[Any] = Field(default_factory=list)
    extension: Optional[Dict[str, Any]] = None
    # a segment page of an inline dispatch target (written by converters/segments, never by authors): the
    # instance its call and the activities it reaches take (feature/20261224-dmn-dispatch.md §2.2)
    instance_scope: Optional[int] = Field(default=None, alias="x-tricc-instance-scope")

    # whether ``title`` was written (it defaults to the id)
    _title_given: bool = PrivateAttr(default=False)

    @model_validator(mode="after")
    def _defaults(self) -> "YamlActivity":
        self._title_given = bool(self.title)
        if not self.title:
            self.title = self.id
        if self.name is not None:
            self.name = self.name.strip() or None
        return self


# Mapping from YAML "type" string to (model class, extra attributes to copy)
# Extend this map as you add support for more node types in tests.
NODE_TYPE_MAP: Dict[str, Dict[str, Any]] = {
    "start": {
        "model": TriccNodeMainStart,
        # form_id: legacy form name, read only without tricc.yaml interventions
        "attrs": ["process", "label", "relevance", "form_id"],
        "tricc_type": TriccNodeType.start,
    },
    "activity_start": {
        "model": TriccNodeActivityStart,
        "attrs": ["label", "name", "relevance", "instance", "repeat", "page", "as_group"],
        "tricc_type": TriccNodeType.activity_start,
    },
    "block_start": {
        "model": TriccNodeBlockStart,
        "attrs": ["label", "name", "relevance", "page", "as_group"],
        "tricc_type": TriccNodeType.block_start,
    },
    "activity_end": {
        "model": TriccNodeActivityEnd,
        "attrs": [],
        "tricc_type": TriccNodeType.activity_end,
    },
    "end": {
        "model": TriccNodeEnd,
        "attrs": ["process", "label", "name", "hint"],
        "tricc_type": TriccNodeType.end,
    },
    "note": {
        "model": TriccNodeNote,
        "attrs": ["label", "name", "relevance", "hint", "help"],
        "tricc_type": TriccNodeType.note,
    },
    "integer": {
        "model": TriccNodeInteger,
        "attrs": [
            "label", "name", "required", "min", "max", "relevance", "save", "repeat", "hint", "help",
            "constraint", "constraint_message",
        ],
        "tricc_type": TriccNodeType.integer,
    },
    "decimal": {
        "model": TriccNodeDecimal,
        "attrs": [
            "label", "name", "required", "min", "max", "relevance", "save", "repeat", "hint", "help",
            "constraint", "constraint_message",
        ],
        "tricc_type": TriccNodeType.decimal,
    },
    "quantity": {
        "model": TriccNodeQuantity,
        "attrs": [
            "label", "name", "required", "min", "max", "relevance", "save", "repeat",
            "hint", "help", "unit", "unit_system", "unit_code", "concept_type",
            "constraint", "constraint_message",
        ],
        "tricc_type": TriccNodeType.quantity,
    },
    "text": {
        "model": TriccNodeText,
        "attrs": [
            "label", "name", "required", "relevance", "save", "repeat", "hint", "help",
            "constraint", "constraint_message",
        ],
        "tricc_type": TriccNodeType.text,
    },
    "select_one": {
        "model": TriccNodeSelectOne,
        "attrs": [
            "label", "name", "required", "relevance", "save", "repeat", "hint", "help",
            "constraint", "constraint_message",
        ],
        "has_options": True,
        "tricc_type": TriccNodeType.select_one,
    },
    "select_multiple": {
        "model": TriccNodeSelectMultiple,
        "attrs": [
            "label", "name", "required", "relevance", "save", "repeat", "hint", "help",
            "constraint", "constraint_message",
        ],
        "has_options": True,
        "tricc_type": TriccNodeType.select_multiple,
    },
    "select_yesno": {
        "model": TriccNodeSelectYesNo,
        "attrs": [
            "label", "name", "required", "relevance", "save", "repeat", "hint", "help",
            "constraint", "constraint_message",
        ],
        "has_options": True,
        # Same as the draw.io model: the node keeps select_one (exported as select_one yes_no).
        "tricc_type": TriccNodeType.select_one,
    },
    "not_available": {
        "model": TriccNodeSelectNotAvailable,
        "attrs": [
            "label", "name", "required", "relevance", "save", "repeat", "hint", "help",
            "constraint", "constraint_message",
        ],
        "has_options": True,
        # Same as the draw.io model: SelectNotAvailable subclasses SelectOne.
        "tricc_type": TriccNodeType.select_one,
    },
    "calculate": {
        "model": TriccNodeCalculate,
        "attrs": ["label", "name", "calculate", "relevance", "save", "reference", "repeat"],
        "tricc_type": TriccNodeType.calculate,
    },
    "rhombus": {
        "model": TriccNodeRhombus,
        "attrs": ["label", "name", "expression", "reference", "relevance"],
        "tricc_type": TriccNodeType.rhombus,
    },
    "populate": {
        "model": TriccNodePopulate,
        "attrs": [
            "label", "name", "context", "period", "source", "repeat", "data_type", "concept_type",
            "unit", "unit_system", "unit_code",
        ],
        "tricc_type": TriccNodeType.populate,
    },
    "goto": {
        "model": TriccNodeGoTo,
        "attrs": ["label", "name", "link", "instance", "repeat", "page", "as_group"],
        "tricc_type": TriccNodeType.goto,
    },
    # inlines one copy of the block built for its args (a goto with asGroup false)
    "block": {
        "model": TriccNodeBlock,
        "attrs": ["label", "name", "link", "repeat", "args", "page", "as_group"],
        "tricc_type": TriccNodeType.block,
    },
    # Same attributes the model and the draw.io map actually carry. A missing entry
    # makes _create_node return None, so the node is dropped on YAML load.
    "proposed_diagnosis": {
        "model": TriccNodeProposedDiagnosis,
        "attrs": ["label", "name", "severity", "reference", "remote_reference", "trigger", "repeat", "save"],
        "tricc_type": TriccNodeType.proposed_diagnosis,
    },
    "diagnosis": {
        "model": TriccNodeDiagnosis,
        "attrs": ["label", "name", "severity", "reference", "save", "repeat", "priority"],
        "tricc_type": TriccNodeType.diagnosis,
    },
    # Flow nodes, read with the draw.io models (fix/20261203-yaml-flow-node-types.md)
    # waits until its reference (names or an expression) is ready
    "wait": {
        "model": TriccNodeWait,
        "attrs": ["label", "name", "reference", "relevance"],
        "tricc_type": TriccNodeType.wait,
    },
    # a merge point
    "bridge": {
        "model": TriccNodeBridge,
        "attrs": ["label", "name", "priority"],
        "tricc_type": TriccNodeType.bridge,
    },
    # a link out jumps to the link in its reference names (in the same activity)
    "link_in": {
        "model": TriccNodeLinkIn,
        "attrs": ["label", "name"],
        "tricc_type": TriccNodeType.link_in,
    },
    "link_out": {
        "model": TriccNodeLinkOut,
        "attrs": ["label", "name", "reference"],
        "tricc_type": TriccNodeType.link_out,
    },
    # creates a task for another intervention when the flow reaches it (tricc-frontend RFC #105):
    # the hidden calculate task.<intervention> (feature/20261208-create-task-fhir.md)
    "create_task": {
        "model": TriccNodeCreateTask,
        "attrs": ["label"],
        "tricc_type": TriccNodeType.calculate,
    },
}

#: deprecated node types still read, by their new name
NODE_TYPE_ALIASES = {"continue_with": "create_task"}

#: link nodes name their target; their ``reference`` is not an expression
NO_EXPRESSION_MODELS = (TriccNodeLinkIn, TriccNodeLinkOut, TriccNodeBridge)

# yes/no attributes (feature/20261120-questionnaire-pages.md): field -> name in the file
BOOL_ATTRS = {"page": "page", "as_group": "asGroup"}

# Map YAML type strings to TriccNodeType (for nodes where the map above does not list it)
YAML_TYPE_TO_TRICC_TYPE = {
    "start": TriccNodeType.start,
    "activity_start": TriccNodeType.activity_start,
    "activity_end": TriccNodeType.activity_end,
    "end": TriccNodeType.end,
    "goto": TriccNodeType.goto,
    "block": TriccNodeType.block,
    "block_start": TriccNodeType.block_start,
    "note": TriccNodeType.note,
    "integer": TriccNodeType.integer,
    "decimal": TriccNodeType.decimal,
    "quantity": TriccNodeType.quantity,
    "text": TriccNodeType.text,
    "select_one": TriccNodeType.select_one,
    "select_multiple": TriccNodeType.select_multiple,
    "select_yesno": TriccNodeType.select_yesno,
    "not_available": TriccNodeType.not_available,
    "calculate": TriccNodeType.calculate,
    "rhombus": TriccNodeType.rhombus,
    "populate": TriccNodeType.populate,
    "proposed_diagnosis": TriccNodeType.proposed_diagnosis,
    "diagnosis": TriccNodeType.diagnosis,
}


# Node fields a placeholder may appear in, and how it renders there (§4).
EXPRESSION_FIELDS = {"relevance", "calculate", "expression", "constraint", "min", "max", "reference", "trigger"}
TEXT_FIELDS = {"name", "label", "hint", "help", "constraint_message", "save"}
# never rendered: ids, structure, and call arguments (bound by the call instead)
RAW_FIELDS = {"id", "type", "process", "instance", "link", "args", "options", "ui", "group"}


#: Fields the editor writes as an authored expression, a CQL string or ``{intent, expression}``
#: (tricc-frontend ``expressionSchema``, feature/20260825-guided-authoring.md §4): on a node, on an option
#: (``relevance``) and on the activity (``applicability``).
AUTHORED_EXPRESSION_FIELDS = ("relevance", "calculate", "expression", "constraint")


def expression_text(value: Any, where: str = "") -> Any:
    """The CQL of an authored expression: ``{intent, expression}`` reads as its ``expression``.

    The intent is plain language and never affects conversion. An intent with no expression reads as no
    expression, with a warning naming ``where``. Any other value is returned unchanged (a string, or what
    the validation then rejects).
    """
    if not isinstance(value, dict) or not value or not set(value) <= {"intent", "expression"}:
        return value
    expression = value.get("expression")
    if isinstance(expression, str) and expression.strip():
        return expression
    if expression is None or (isinstance(expression, str) and not expression.strip()):
        logger.warning(f"{where}: the expression has an intent but no CQL; it is read as no expression")
        return None
    return value


def _normalize_expressions(act_dict: Dict[str, Any]) -> None:
    """Authored expressions written as ``{intent, expression}`` read as their CQL (see :func:`expression_text`)."""
    activity = act_dict.get("id")
    if "applicability" in act_dict:
        act_dict["applicability"] = expression_text(act_dict["applicability"], f"activity {activity!r} applicability")
    for node in act_dict.get("nodes") or []:
        if not isinstance(node, dict):
            continue
        where = f"activity {activity!r}, node {node.get('id')!r}"
        for key in AUTHORED_EXPRESSION_FIELDS:
            if key in node:
                node[key] = expression_text(node[key], f"{where} {key}")
        for option in node.get("options") or []:
            if isinstance(option, dict) and "relevance" in option:
                option["relevance"] = expression_text(
                    option["relevance"], f"{where}, option {option.get('id')!r} relevance"
                )


def _normalize_types(act_dict: Dict[str, Any]) -> None:
    """``snippet_start`` / ``snippet`` (the first names) read as ``block_start`` / ``block``.

    Raises:
        ValueError: ``E_DISPATCH_NODE_UNSUPPORTED`` for a ``dispatch`` node.
    """
    for node in act_dict.get("nodes") or []:
        if isinstance(node, dict) and node.get("type") in TYPE_ALIASES:
            node["type"] = TYPE_ALIASES[node["type"]]
        if isinstance(node, dict) and node.get("type") == "dispatch":
            from tricc_oo.converters.lang_data import render_message

            raise ValueError("E_DISPATCH_NODE_UNSUPPORTED: " + render_message(
                "E_DISPATCH_NODE_UNSUPPORTED", "export",
                where=f"activity {act_dict.get('id')!r}, node {node.get('id')!r}",
            ))


def _read_labels(act_dict: Dict[str, Any], segments: bool, custom: Optional[Dict[str, int]] = None) -> None:
    """Labels and process of an activity (feature/20261224-dmn-dispatch.md §2.1).

    An old ``process`` is read as a label. In an intervention with ``segments:`` no activity is a
    segment by itself: its process goes to its labels and a ``start`` root is read as
    ``activity_start`` (the segment pages, built by tricc_oo, keep theirs; a listed ``start`` page that no
    entry runs is ``E_SEGMENT_MIXED`` before this). Without ``segments:`` a page rooted by ``start`` keeps
    its ``process:`` as written, whatever its value and its labels (C3); one with no ``process`` takes its
    one process label (``custom``: the processes of tricc.yaml ``processes:`` count as process labels).

    Raises:
        ValueError: ``E_SEGMENT_PROCESS``, a ``start`` page with no ``process`` and several process labels.
    """
    from tricc_oo.converters.segments import SEGMENT_MARK, activity_labels, process_labels

    if act_dict.get(SEGMENT_MARK):
        return
    nodes = [n for n in act_dict.get("nodes") or [] if isinstance(n, dict)]
    if segments:
        act_dict["labels"] = activity_labels(act_dict)
        act_dict.pop("process", None)
        for node in nodes:
            if node.get("type") == "start":
                node["type"] = "activity_start"
                for key in ("process", "form_id", "formId"):
                    node.pop(key, None)
        return
    labels = process_labels(act_dict.get("labels") or [], custom)
    has_start = any(n.get("type") == "start" for n in nodes)
    declared = act_dict.get("process") or next((n.get("process") for n in nodes if n.get("type") == "start"), None)
    if declared or not labels or not has_start:
        # a label never makes a page a segment by itself: only a start root does
        return
    if len(labels) > 1 and has_start:
        from tricc_oo.converters.lang_data import render_message

        raise ValueError("E_SEGMENT_PROCESS: " + render_message(
            "E_SEGMENT_PROCESS", "export", where=f"activity {act_dict.get('id')!r}",
            reason=f"it is rooted by start and has the process labels {', '.join(labels)}; a segment page runs in "
            "one process",
        ))
    if len(labels) == 1:
        act_dict["process"] = labels[0]


def _walk_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _walk_strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _walk_strings(v)


def _yaml_template(raw: Dict[str, Any], ya: YamlActivity) -> Template:
    is_block = any(n.type == "block_start" for n in ya.nodes)
    template = Template(id=ya.id, name=ya.name, is_block=is_block, raw=raw)
    declared = {}
    for entry in ya.params:
        try:
            spec = ParamSpec(**entry, owner=template.owner)
        except ValidationError as exc:
            raise TriccParamError(E_PARAM_TYPE, f"page {ya.id}: invalid parameter {entry!r}: {exc}") from exc
        if spec.name in declared:
            raise TriccParamError(E_PARAM_CONFLICT, f"page {ya.id} declares {spec.name!r} twice")
        declared[spec.name] = spec
    template.declared = declared
    template.calls = [
        CallSite(caller=ya.id, node_id=n.id, link=n.link, kind=n.type, args=n.args or {})
        for n in ya.nodes
        if n.type in CALL_TYPES and n.link
    ]
    template.used = sorted({name for text in _walk_strings(raw) for name in placeholder_names(text)})
    template.static_used = sorted(_static_used(raw))
    template.fields = [n.name for n in ya.nodes if n.type in FIELD_TYPES and n.name]
    template.outputs = list(ya.outputs) if ya.outputs is not None else None
    template.templated_names = [n.name for n in ya.nodes if has_placeholder(n.name)]
    return template


def _static_used(raw: Dict[str, Any]) -> set:
    """Parameters a YAML page uses where only a fixed value fits (§18.8 point 1): its name,
    node / option names, ``save``, ``{{p|raw}}``, static decisions, literal call arguments."""
    names = set(placeholder_names(raw.get("name")))
    names.update(n for text in _walk_strings(raw) for n in raw_placeholder_names(text))
    for node in raw.get("nodes") or []:
        for key in ("name", "save"):
            names.update(placeholder_names(node.get(key)))
        for option in node.get("options") or []:
            names.update(placeholder_names(option.get("name")))
        if node.get("static"):
            for key in EXPRESSION_FIELDS:
                names.update(placeholder_names(node.get(key)))
        if node.get("type") in CALL_TYPES and isinstance(node.get("args"), dict):
            names.update(literal_arg_names(node["args"]))
    return names


def static_truth(expression) -> Optional[bool]:
    """True / False when ``expression`` is decided by literals alone (``'a' = 'b'``, ``not``,
    ``and``, ``or``, brackets), else None."""
    if isinstance(expression, TriccStatic) and isinstance(expression.value, bool):
        return expression.value
    if not isinstance(expression, TriccOperation):
        return None
    ops = expression.reference
    if expression.operator == TriccOperator.PARENTHESIS and len(ops) == 1:
        return static_truth(ops[0])
    if expression.operator == TriccOperator.NOT and len(ops) == 1:
        inner = static_truth(ops[0])
        return None if inner is None else not inner
    if expression.operator in (TriccOperator.EQUAL, TriccOperator.NOTEQUAL) and len(ops) == 2:
        if all(isinstance(o, TriccStatic) for o in ops):
            same = str(ops[0].value) == str(ops[1].value)
            return same if expression.operator == TriccOperator.EQUAL else not same
        return None
    if expression.operator in (TriccOperator.AND, TriccOperator.OR):
        values = [static_truth(o) for o in ops]
        if expression.operator == TriccOperator.AND:
            if False in values:
                return False
            return True if all(v is True for v in values) else None
        if True in values:
            return True
        return False if all(v is False for v in values) else None
    return None


def _yaml_add_calculate(rendered: Dict[str, Any], call: CallSite, name: str, expression: str, label: str) -> None:
    """Add to a rendered YAML page the calculate of an expression argument (§18.8 point 1).

    A calculate with no incoming edge: evaluated once its references are, like any free
    calculate of the page, and read in the block through ``{{param}}``.
    """
    rendered["nodes"].append({
        "id": f"{call.node_id}__{name}",
        "type": "calculate",
        "name": name,
        "label": label,
        "calculate": expression,
    })


def _yaml_calculates(rendered: Dict[str, Any]) -> Dict[str, Optional[str]]:
    """The calculates of a rendered YAML page, ``{name: expression}`` (RFC #86).

    A name given to two nodes maps to None: its value depends on the order they run in.
    """
    found: Dict[str, Optional[str]] = {}
    for node in rendered.get("nodes") or []:
        name = node.get("name")
        if not name:
            continue
        expression = node.get("calculate")
        ok = node.get("type") == "calculate" and isinstance(expression, str) and name not in found
        found[name] = expression if ok else None
    return found


def _render_field(key: str, value: Any, env, where: str) -> Any:
    if key in EXPRESSION_FIELDS:
        context = EXPRESSION
    elif key in TEXT_FIELDS or key in ("title", "intent"):
        context = TEXT
    else:
        if any(has_placeholder(t) for t in _walk_strings(value)):
            raise TriccParamError(E_PARAM_PLACEHOLDER, f"{where}: placeholders are not allowed in {key!r}")
        return value
    if isinstance(value, dict):
        return {k: substitute(v, env, context, f"{where}.{key}") for k, v in value.items()}
    return substitute(value, env, context, f"{where}.{key}")


def _yaml_render(template: Template, env, new_id: str):
    """The page with placeholders rendered and ids suffixed for ``new_id``; its calls."""
    suffix = new_id[len(template.id):]
    raw = template.raw
    out = {k: (_render_field(k, v, env, template.id) if k in ("applicability", "title", "intent", "name") else v)
           for k, v in raw.items() if k not in ("nodes", "edges")}
    out["id"] = new_id
    out["params"] = []
    nodes, calls = [], []
    for node in raw.get("nodes") or []:
        where = f"{template.id}/{node.get('id')}"
        rendered = {}
        for key, value in node.items():
            if key in RAW_FIELDS:
                if key not in ("args", "options", "ui") and any(has_placeholder(t) for t in _walk_strings(value)):
                    raise TriccParamError(E_PARAM_PLACEHOLDER, f"{where}: placeholders are not allowed in {key!r}")
                rendered[key] = copy.deepcopy(value)
            else:
                rendered[key] = _render_field(key, value, env, where)
        rendered["id"] = f"{node['id']}{suffix}"
        rendered["options"] = [
            {
                **{k: _render_field(k, v, env, f"{where}/{opt.get('id')}") if k in ("name", "label", "relevance")
                   else v for k, v in opt.items()},
                "id": f"{opt['id']}{suffix}",
            }
            for opt in node.get("options") or []
        ]
        if node.get("type") in CALL_TYPES and node.get("link"):
            call = CallSite(
                caller=template.id, node_id=node["id"], link=node["link"], kind=node["type"],
                args=node.get("args") or {},
            )
            calls.append((call, lambda new_link, target=rendered: target.__setitem__("link", new_link)))
        nodes.append(rendered)
    out["nodes"] = nodes
    out["edges"] = [
        {
            **edge,
            "source": f"{edge['source']}{suffix}",
            "target": f"{edge['target']}{suffix}",
            **(
                {"value": substitute(edge["value"], env, EXPRESSION, f"{template.id} edge")}
                if edge.get("value")
                else {}
            ),
        }
        for edge in raw.get("edges") or []
    ]
    return out, calls


@register_input_strategy("YamlStrategy")
class YamlStrategy(BaseInputStrategy):
    """
    Input strategy that loads activities from a simple YAML format.

    This is especially useful for testing the internal transformation logic
    (inheritance, calculate generation, relevance, diagnosis ordering, etc.)
    without the overhead and noise of draw.io XML files.

    Usage (via CLI):
        python tests/build.py -i my_test.yaml -o out/ -I YamlStrategy -O ...
    """

    # Same cpg-common-process list DrawioStrategy uses, so a fixture can lay out a
    # multi-process flow (one TriccSegment / Questionnaire per process) instead of
    # only the single "main" process. Fixtures that declare `process: main` keep
    # short-circuiting in execute_linked_process and are unaffected.
    processes = PROCESSES
    file_extensions = (".yaml", ".yml")

    def __init__(self, input_path: Union[str, List[str]]):
        super().__init__(input_path)
        self._node_cache: Dict[str, Any] = {}

    # ------------------------------------------------------------------
    # Main entry point (matches DrawioStrategy contract)
    # ------------------------------------------------------------------
    def execute(
        self,
        file_content: List[str],
        media_path: str,
        project_config=None,
        intervention=None,
    ) -> Optional[TriccIntervention]:
        project = self.new_project(project_config, intervention)
        self.load(file_content, media_path, project)
        return self.finalize(project, media_path)

    def load(self, file_content: List[str], media_path: str, project: TriccIntervention) -> None:
        loaded: List[tuple] = []  # (raw dict, YamlActivity), in file order
        ids = set()
        config = getattr(project, "config", None)
        segments = bool(config is not None and getattr(config, "segments", None) is not None)
        for raw_content in file_content:
            if not raw_content or not raw_content.strip():
                continue

            try:
                loaded_docs = list(yaml.safe_load_all(raw_content))
            except yaml.YAMLError as exc:
                logger.error(f"Failed to parse YAML content: {exc}")
                continue

            for doc in loaded_docs:
                if not doc:
                    continue
                # Support either a single activity dict or a list of activities
                activities_data: List[Dict[str, Any]] = doc if isinstance(doc, list) else [doc]

                for act_dict in activities_data:
                    if not act_dict:
                        continue
                    _normalize_types(act_dict)
                    _normalize_expressions(act_dict)
                    _read_labels(act_dict, segments, getattr(project, "process_numbers", None))
                    try:
                        yaml_activity = YamlActivity(**act_dict)
                    except ValidationError as exc:
                        logger.error(
                            f"Invalid YAML activity definition {act_dict.get('id')!r} (not loaded): {exc}"
                        )
                        continue
                    if yaml_activity.id in project.pages or yaml_activity.id in ids:
                        # Same rule as DrawioStrategy; matters when a project mixes
                        # drawio pages and yaml activities sharing one id space.
                        raise ValueError(
                            f"activity id {yaml_activity.id!r} is already loaded (duplicate activity / diagram id)"
                        )
                    ids.add(yaml_activity.id)
                    loaded.append((act_dict, yaml_activity))

        # every activity is a template: one without parameters gets a single copy identical
        # to the original (same ids); a block is built only where it is used
        self._load_pages(loaded, project)

    def _register(self, activity: Optional[TriccNodeActivity], project: TriccIntervention) -> None:
        if activity is None:
            return
        project.pages[activity.id] = activity
        if isinstance(activity.root, TriccNodeBlockStart):
            project.blocks[activity.id] = activity
        else:
            self._assign_start_page(activity, project)

    # ------------------------------------------------------------------
    # Parameters (feature/20261111-block-params-and-start-node.md)
    # ------------------------------------------------------------------
    def _load_pages(self, loaded: List[tuple], project: TriccIntervention) -> None:
        """Build the activities: one copy of each per distinct set of parameter values."""
        templates: Dict[str, Template] = {}
        for raw, ya in loaded:
            templates[ya.id] = _yaml_template(raw, ya)
        blocks_by_name = {}
        for tid, template in templates.items():
            if template.is_block:
                root = next(n for n in template.raw["nodes"] if n.get("type") == "block_start")
                if root.get("name"):
                    blocks_by_name.setdefault(root["name"], tid)

        def resolve(call: CallSite) -> Optional[str]:
            if call.kind == "block":
                tid = blocks_by_name.get(call.link) or (call.link if call.link in templates else None)
                if tid is None or not templates[tid].is_block:
                    raise TriccParamError(E_PARAM_UNKNOWN, f"{call.describe()}: no block {call.link!r}")
                return tid
            if call.link in templates and not templates[call.link].is_block:
                return call.link
            return None  # a page of another input, or not loaded: linked as before

        def build(template: Template, rendered: Dict[str, Any]) -> None:
            self._register(self._build_activity(YamlActivity(**rendered), project), project)

        ParamBuild(templates, resolve, project, _yaml_render, build, _yaml_add_calculate,
                   _yaml_calculates).run()

    def finalize(self, project: TriccIntervention, media_path: str) -> Optional[TriccIntervention]:
        # Project CodeSystems (tricc.yaml ``terminology``) are exported like drawio's;
        # without terminology the yaml input builds none, so nothing is written.
        self.write_terminology(project, media_path)
        # Re-use the sophisticated linking / inheritance / calculate logic
        # already present in the base class and DrawioStrategy.
        return self.link_project(project)

    # ------------------------------------------------------------------
    # Activity construction
    # ------------------------------------------------------------------
    def _build_activity(
        self, yaml_act: YamlActivity, project: TriccIntervention
    ) -> Optional[TriccNodeActivity]:
        root_node = None
        nodes: Dict[str, Any] = {}
        edges: List[TriccEdge] = []
        pending_ends: List[YamlNode] = []
        if yaml_act.requires:
            from tricc_oo.converters.requires import activity_required_concept

            project.activity_requires = set(project.activity_requires) | {
                activity_required_concept(entry, project.code_systems, f"activity {yaml_act.id!r}")
                for entry in yaml_act.requires
            }

        # 1. Create every node except activity_end. That model names itself from
        # activity.id, so it is created once the container exists.
        for ynode in yaml_act.nodes:
            if ynode.type == "activity_end":
                pending_ends.append(ynode)
                continue
            node = self._create_node(ynode, yaml_act, project)
            if node is None:
                raise ValueError(
                    f"E_YAML_NODE_TYPE: activity {yaml_act.id!r}, node {ynode.id!r}: node type "
                    f"{ynode.type!r} is unknown or could not be built"
                )
            nodes[ynode.id] = node
            # options are edge sources too (yes / no, Answer('…')), as in draw.io
            for option in (getattr(node, "options", None) or {}).values():
                nodes[option.id] = option
            if ynode.type in ROOT_TYPES:
                root_node = node

        if root_node is None:
            logger.error(f"Activity '{yaml_act.id}' has no start/activity_start/block_start node")
            return None
        if yaml_act.form_id and isinstance(root_node, TriccNodeMainStart) and not root_node.form_id:
            root_node.form_id = yaml_act.form_id
        activity_name = yaml_act.name or yaml_act.title.lower().replace(" ", "_")
        # The start node is the activity: activity-level keys are the single copy, and a
        # value still written on the root (older files) is the fallback / keeps the root's.
        activity_label = yaml_act.title
        if not yaml_act._title_given and getattr(root_node, "label", None):
            activity_label = root_node.label
        if not getattr(root_node, "label", None):
            root_node.label = yaml_act.title

        # ``process`` defaults to "main"; a called activity (activity_start) that does not
        # declare one has none, so it is not taken for a start page
        # (fix/20261203-yaml-called-activity-not-main.md)
        process = yaml_act.process
        if "process" not in yaml_act.model_fields_set and not isinstance(root_node, TriccNodeMainStart):
            process = None

        # 2. Assemble the activity (segment when root is a main start) before ends,
        # so activity_end.__init__ can read activity.id.
        activity = node_container_for_root(
            root_node,
            id=yaml_act.id,
            label=activity_label,
            name=activity_name,
            nodes=nodes,
            edges=edges,
            process=process,
        )
        for ynode in pending_ends:
            node = self._create_node(ynode, yaml_act, project, activity=activity)
            if node is None:
                raise ValueError(
                    f"E_YAML_NODE_TYPE: activity {yaml_act.id!r}, node {ynode.id!r}: node type "
                    f"{ynode.type!r} is unknown or could not be built"
                )
            nodes[ynode.id] = node

        # 3. Create edges, now that ends exist.
        for yedge in yaml_act.edges:
            if yedge.source not in nodes or yedge.target not in nodes:
                logger.warning(
                    f"Edge references unknown node(s): {yedge.source} -> {yedge.target}"
                )
                continue
            edge = TriccEdge(
                id=generate_id(f"e{yedge.source}{yedge.target}{len(edges)}"),
                source=yedge.source,
                target=yedge.target,
                value=yedge.value,
            )
            edges.append(edge)
        # The model copied both collections on construction; hand it the complete ones.
        activity.nodes = nodes
        activity.edges = edges
        activity.instance_scope = yaml_act.instance_scope
        nodes = activity.nodes

        # Wire root to activity
        root_node.activity = activity
        root_node.group = activity
        if getattr(root_node, "process", None) is None:
            root_node.process = process
        for node in nodes.values():
            node.activity = activity
            node.group = activity
        self._build_groups(yaml_act, activity, project)

        # 3b. Edge labels, as for draw.io: rhombus paths, then yes / no / factor /
        # condition / follow / Answer('…'). Injected nodes and edges land in the activity.
        for node in list(nodes.values()):
            if isinstance(node, TriccRhombusMixIn) and node.path is None:
                calc = assign_rhombus_path(node, nodes, activity)
                if calc:
                    nodes[calc.id] = calc
        for edge in list(activity.edges):
            process_edge_label(edge, nodes, yaml_act.id)
        edges = activity.edges

        # 4. Post-process expressions (relevance, calculate, etc.)
        for node in nodes.values():
            self._apply_expressions(node)
        for ynode in yaml_act.nodes:
            if ynode.relevance_operation is not None and ynode.id in nodes:
                from tricc_oo.converters.segments.pages import decode_operation

                nodes[ynode.id].relevance = decode_operation(ynode.relevance_operation)

        # 5. Link prev/next using the same helper as drawio path
        self._wire_prev_next(nodes, edges)
        # as draw.io: a not_available box belongs to the question its edge comes from
        for node in assign_not_available_parent(activity):
            logger.error(f"not_available node {node.get_name()} has no incoming edge: no question to opt out of")

        # 6. Handle dangling calculates (important for many test cases)
        self._collect_dangling_calculates(activity)
        self._register_save_concepts(activity, project)

        propagate_activity_repeat(activity)

        if yaml_act.applicability:
            activity.applicability = parse_expression("", yaml_act.applicability)
        elif getattr(root_node, "relevance", None) is not None:
            activity.applicability = root_node.relevance
        activity.intent = yaml_act.intent

        logger.info(f"Loaded YAML activity: {yaml_act.id} ({yaml_act.title})")
        return activity

    def _build_groups(self, yaml_act: YamlActivity, activity: TriccNodeActivity, project: TriccIntervention) -> None:
        """Build the activity's groups as ``get_groups`` does for draw.io ``container_page``.

        An unknown ``group`` / ``parent`` id is warned about and the activity kept as the
        group; a parent cycle is broken at the first repeated id.
        """
        if not yaml_act.groups:
            return
        groups: Dict[str, TriccGroup] = {}
        for ygroup in yaml_act.groups:
            label = ygroup.label
            if label is None and ygroup.name:
                concept = self._resolve_concept(None, ygroup.name, project, f"group {ygroup.id}")
                label = self._concept_texts(concept, project).get("label")
            groups[ygroup.id] = TriccGroup(
                id=generate_id(f"{activity.id}{ygroup.id}"),
                name=ygroup.name,
                label=label,
                activity=activity,
                group=activity,
                page=bool(parse_bool_attribute(ygroup.page, "page", f"group {ygroup.id}")),
            )
            as_group = parse_bool_attribute(ygroup.as_group, "asGroup", f"group {ygroup.id}")
            groups[ygroup.id].as_group = True if as_group is None else as_group
            check_page_as_group(groups[ygroup.id], f"group {ygroup.id}")
        for ygroup in yaml_act.groups:
            if not ygroup.parent:
                continue
            if ygroup.parent not in groups:
                logger.warning(f"group {ygroup.id}: unknown parent {ygroup.parent!r}, ignored")
                continue
            # walk up from the parent: reaching this group again is a cycle
            seen, cursor = {ygroup.id}, ygroup.parent
            parents = {g.id: g.parent for g in yaml_act.groups}
            while cursor and cursor not in seen:
                seen.add(cursor)
                cursor = parents.get(cursor)
            if cursor == ygroup.id:
                logger.warning(f"group {ygroup.id}: parent cycle, broken at {ygroup.parent!r}")
                continue
            groups[ygroup.id].group = groups[ygroup.parent]
        by_id = {ynode.id: ynode for ynode in yaml_act.nodes}
        for node_id, node in activity.nodes.items():
            ynode = by_id.get(node_id)
            if ynode is None or not ynode.group:
                continue
            if ynode.group not in groups:
                logger.warning(f"node {node_id}: unknown group {ynode.group!r}, ignored")
                continue
            node.group = groups[ynode.group]
            for option in (getattr(node, "options", None) or {}).values():
                option.group = node.group
        activity.groups = {g.id: g for g in groups.values()}
        # groups with asGroup false are only frames (feature/20261120-questionnaire-pages.md)
        dissolve_inline_groups(activity)

    def _create_node(
        self, ynode: YamlNode, yaml_act: YamlActivity, project: TriccIntervention, activity=None
    ) -> Optional[Any]:
        """Create a concrete Tricc* node instance from a YamlNode definition."""
        node_type = NODE_TYPE_ALIASES.get(ynode.type, ynode.type)
        type_info = NODE_TYPE_MAP.get(node_type)
        if not type_info:
            return None
        if node_type != ynode.type:
            logger.warning(
                f"W_CONTINUE_WITH_DEPRECATED: activity {yaml_act.id!r}, node {ynode.id!r}: {ynode.type} is "
                f"deprecated, write {node_type}"
            )

        model_cls: Type[Any] = type_info["model"]
        allowed_attrs = type_info.get("attrs", [])

        # Determine the correct tricc_type enum value
        tricc_type = type_info.get("tricc_type") or YAML_TYPE_TO_TRICC_TYPE.get(ynode.type)

        # Base data passed to the model
        data: Dict[str, Any] = {
            "id": ynode.id,
            "tricc_type": tricc_type,
        }
        # activity_end names itself from activity.id inside __init__. The container
        # is built first and passed in; creating the end before that drops the node.
        if activity is not None:
            data["activity"] = activity
            data["group"] = activity

        # Copy supported attributes from YAML (with some normalization)
        for attr in allowed_attrs:
            val = getattr(ynode, attr, None)
            if attr in ("min", "max") and isinstance(val, str):
                val = float(val)
            if attr == "source" and val is not None:
                # the concept code; its system only narrows the dictionary, the model keeps the code
                val = self._concept_ref(val)[0]
            if attr in BOOL_ATTRS:
                val = parse_bool_attribute(val, BOOL_ATTRS[attr], f"node {ynode.id}")
            if val is not None:
                if attr == "required":
                    data[attr] = shield_required(val)
                else:
                    data[attr] = val
        if ynode.as_group is not None and "as_group" not in allowed_attrs:
            logger.warning(
                f"node {ynode.id}: asGroup is ignored on a {ynode.type} "
                "(only read on activity_start, goto, block_start and block)"
            )

        if ynode.type not in NO_CONCEPT_TEXT_TYPES and any(
            f in allowed_attrs and f not in data for f in TEXT_FIELD_USES
        ):
            concept = self._resolve_concept(ynode.concept, ynode.name, project, f"node {ynode.id}")
            for field, text in self._concept_texts(concept, project).items():
                if field in allowed_attrs and field not in data:
                    data[field] = text

        # Ensure we have at least a label or name for nodes that require it
        if "label" not in data and ynode.label:
            data["label"] = ynode.label
        if "name" not in data and ynode.name:
            data["name"] = ynode.name
        if node_type == "create_task":
            data.update(self._create_task_data(ynode, yaml_act))
        if ynode.type == "end" and "name" not in data:
            # a sequence node: name it from its id, as the activity start
            data["name"] = _get_name("end_", ynode.id, yaml_act.id)

        # Special handling for select nodes: create parent first (no options yet),
        # then create options with a reference back to the parent select.
        list_name = None
        if type_info.get("has_options"):
            list_name = ynode.name or f"list_{ynode.id}"
            if ynode.type == "select_yesno" and not ynode.options:
                list_name = "yes_no"
            data["list_name"] = list_name
            # We will attach options after the parent node is created
            data["options"] = {}

        if ynode.concept is not None and "concept_code" in model_cls.model_fields:
            data["concept_code"], data["concept_system"] = self._concept_ref(ynode.concept)

        try:
            node = model_cls(**data)
        except Exception as exc:
            logger.error(f"Failed to instantiate {ynode.type} node '{ynode.id}': {exc}")
            return None
        check_page_as_group(node, f"node {ynode.id}")

        # Post-creation wiring for select options (now that the parent exists)
        if ynode.type == "select_yesno" and not ynode.options:
            # as draw.io: the built-in yes / no options
            node.options = get_select_yes_no_options(node, None)
        elif ynode.type == "not_available" and not ynode.options:
            # as draw.io: the box text is the one option
            node.options = get_select_not_available_options(node, None)
        elif type_info.get("has_options"):
            node.options = {}
            # Integer keys (0, 1, …) match draw.io and Dict[int, TriccNodeSelectOption].
            for i, opt in enumerate(ynode.options):
                opt_code, opt_system = self._concept_ref(opt.concept)
                opt_name = opt.name or opt_code or opt.id
                opt_label = opt.label
                if opt_label is None:
                    concept = self._resolve_concept(opt.concept, opt_name, project, f"option {opt.id}")
                    opt_label = self._concept_texts(concept, project).get("label", opt_name)
                opt_node = TriccNodeSelectOption(
                    id=opt.id,
                    name=opt_name,
                    label=opt_label,
                    list_name=list_name or (ynode.name or f"list_{ynode.id}"),
                    select=node,
                    relevance=parse_expression("", opt.relevance) if opt.relevance else None,
                    concept_code=opt_code,
                    concept_system=opt_system,
                    is_none=opt.is_none,
                )
                node.options[i] = opt_node
                # Also set activity/group if they exist on the parent
                opt_node.activity = getattr(node, "activity", None)
                opt_node.group = getattr(node, "group", None)

        # Special case: calculate nodes often use the 'calculate' field as expression source
        if ynode.type == "calculate" and ynode.calculate:
            node.expression = parse_expression(ynode.label or "", ynode.calculate)

        if isinstance(node, TriccNodePopulate):
            from tricc_oo.converters.fhir.populate_helper import normalize_populate_node

            normalize_populate_node(node)

        return node

    @staticmethod
    def _create_task_data(ynode: "YamlNode", yaml_act) -> Dict[str, Any]:
        """Fields of a Create task node: the calculate ``task.<intervention>`` whose value is the
        node's condition (``true`` without one), and the delay in seconds.

        Raises:
            ValueError: ``E_CREATE_TASK_INTERVENTION`` without a target,
                ``E_CREATE_TASK_DELAY`` for a delay that is not a duration.
        """
        where = f"activity {yaml_act.id!r}, node {ynode.id!r}"
        target = (ynode.intervention or "").strip()
        if not target:
            raise ValueError(f"E_CREATE_TASK_INTERVENTION: {where}: create_task names no intervention")
        try:
            delay = coerce_optional_duration(ynode.delay, "delay") or 0
        except ValueError as exc:
            raise ValueError(f"E_CREATE_TASK_DELAY: {where}: {exc}") from exc
        condition = (ynode.condition or "").strip() or None
        trigger = parse_expression("", condition or "true")
        # the node's relevance gates its value (a block call's parameter picks which task:
        # Global's Order test); a relevance known when read decides at once
        relevance = (ynode.relevance or "").strip()
        if relevance:
            gate = parse_expression("", relevance)
            if not isinstance(gate, (TriccOperation, TriccStatic)):
                raise ValueError(f"E_CREATE_TASK_RELEVANCE: {where}: relevance is not valid CQL: {relevance}")
            known = static_truth(gate)
            if known is False:
                trigger = TriccStatic(False)
            elif known is None:
                trigger = TriccOperation(TriccOperator.AND, [gate, trigger])
        return {
            "name": f"task.{target}",
            "label": ynode.label or f"Task: {target}",
            "intervention": target,
            "condition": condition,
            "delay": delay,
            "expression": trigger,
        }

    @staticmethod
    def _concept_ref(concept: Optional[ConceptRef]):
        """``(code, system)`` of a YAML concept link (``(None, None)`` when absent)."""
        if concept is None:
            return None, None
        if isinstance(concept, str):
            return concept, None
        return concept.code, concept.system

    @staticmethod
    def _resolve_concept(concept: Optional[ConceptRef], name: Optional[str], project: TriccIntervention, where: str):
        """The CodeSystem concept of a node / option: explicit ``concept``, else ``name``."""
        if not project.code_systems:
            return None
        code, system = YamlStrategy._concept_ref(concept)
        if code is None:
            code = name
        if not code:
            return None
        found = find_concept(project.code_systems, code, system)
        if found is not None and is_template_concept(found):
            raise TriccParamError(
                E_ABSTRACT_SELECTED,
                f"{where}: {code!r} is an abstract concept, only used inside its block",
            )
        if found is None:
            # A missing explicit link is worth noticing; a name without concept is common.
            (logger.info if concept is not None else logger.debug)(
                f"{where}: concept {code!r} not found in the project terminology"
            )
        return found

    @staticmethod
    def _concept_texts(concept, project: TriccIntervention) -> Dict[str, Any]:
        """Label / hint / help of a concept in the default language: the designation's
        ``designation-doc`` document, else its old ``designation-message`` tree, else its
        text (Markdown) (feature/20261120-prosemirror-display-text.md §1.3). The label is
        the ``q-display``, else the ``display``."""
        if concept is None:
            return {}
        texts = {}
        for field, use in TEXT_FIELD_USES.items():
            text = concept_display_text(concept, use, project.lang_code, project.lang_code)
            if text:
                texts[field] = text
        return texts

    def _apply_expressions(self, node: Any) -> None:
        """Run the project's expression loader on the newly created node."""
        if isinstance(node, NO_EXPRESSION_MODELS):
            return
        try:
            load_expressions(node)
        except TriccRhombusError:
            raise
        except Exception:
            # load_expressions is defensive; ignore non-fatal issues in test data
            pass

        # Also handle direct string fields that may still be present (keep aligned with
        # param_build.EXPRESSION_ATTRS)
        for field in ("relevance", "expression", "calculate"):
            raw = getattr(node, field, None)
            if isinstance(raw, str):
                try:
                    parsed = parse_expression(getattr(node, "label", None), raw)
                    setattr(node, field, parsed)
                except Exception:
                    pass

        # Display-model only: ${REF} injection (load_expressions also does this;
        # re-apply if node was built without going through load_expressions fully)
        from tricc_oo.models.tricc import TriccNodeDisplayModel
        from tricc_oo.visitors.text_injection import apply_display_text_injections

        if isinstance(node, TriccNodeDisplayModel):
            try:
                apply_display_text_injections(node)
            except Exception:
                pass

    def _wire_prev_next(self, nodes: Dict[str, Any], edges: List[TriccEdge]) -> None:
        """Establish prev_nodes / next_nodes relationships."""
        for edge in edges:
            src = nodes.get(edge.source)
            tgt = nodes.get(edge.target)
            if src and tgt:
                set_prev_next_node(src, tgt)

    def _collect_dangling_calculates(self, activity: TriccNodeActivity) -> None:
        """Mirror the logic from xml_to_tricc.manage_dangling_calculate."""
        dangling = []
        for node in activity.nodes.values():
            has_incoming = any(
                e.target == node.id or e.target == node for e in activity.edges
            )
            # any calculate, populate reads included, as draw.io does (the root aside)
            if not has_incoming and isinstance(node, TriccNodeCalculateBase) and node is not activity.root:
                dangling.append(node)
        if dangling:
            activity.calculates.extend(dangling)

    @staticmethod
    def _register_save_concepts(activity: TriccNodeActivity, project: TriccIntervention) -> None:
        """Add each ``save`` target the project CodeSystems lack to the calculate dictionary.

        A ``save`` makes a calculate of that name when the question is walked. A reference to
        a name that is not walked yet waits only if a CodeSystem lists it; otherwise it is "not
        found" and the build stops (``process_reference``), so a calculate walked before the
        question failed. Draw.io lists every ``save`` target (``get_activity_details``); a
        project's own terminology lists its node names, not these generated ones. Only done
        when the project has CodeSystems: without any, an unknown name already waits.
        """
        if not project.code_systems:
            return
        for node in activity.nodes.values():
            save = getattr(node, "save", None)
            if not save or not isinstance(save, str) or find_concept(project.code_systems, save) is not None:
                continue
            system = calculate_code_system_key(project.code_systems, getattr(project, "calculate_code_system", None))
            label = getattr(node, "label", None)
            add_concept(
                project.code_systems,
                system,
                save,
                label if isinstance(label, str) and label else save,
                {"dataType": get_data_type(node.tricc_type), "conceptType": get_concept_type(node)},
                project.terminology_concepts,
            )
            logger.debug(f"save concept {save} (node {node.id}) added to {system}")

    def _assign_start_page(self, activity: TriccNodeActivity, project: TriccIntervention) -> None:
        """Replicate the start page assignment logic from xml_to_tricc."""
        root = activity.root
        if root is None or isinstance(root, TriccNodeBlockStart):
            return

        # process lives on the root node (start / activity_start), not on the activity itself
        declared = getattr(root, "process", None) or getattr(activity, "process", None)
        # a called activity (activity_start) that declares no process is not a start page,
        # not "main" (fix/20261203-yaml-called-activity-not-main.md)
        if declared is None and not isinstance(root, TriccNodeMainStart):
            return
        proc = declared or "main"

        if proc == "main" or proc is None:
            if "main" not in project.start_pages:
                project.start_pages["main"] = activity
                if hasattr(root, "process"):
                    root.process = "main"
        else:
            if proc not in project.start_pages:
                project.start_pages[proc] = []
            if activity not in project.start_pages[proc]:
                project.start_pages[proc].append(activity)
        if isinstance(activity, TriccSegment):
            project.register_segment(activity)

    # The following two methods are inherited from BaseInputStrategy / DrawioStrategy
    # and are called by execute_linked_process / process_pages.
    # We deliberately reuse the rich logic already present there.

    def process_pages(self, start_page, project):
        """Delegate to the rich implementation in the parent hierarchy."""
        # DrawioStrategy defines this; we can call super if it existed,
        # or simply import and call the same visitors.
        # For simplicity and to avoid duplication we re-use the existing path.
        from tricc_oo.strategies.input.drawio import DrawioStrategy

        # Create a temporary DrawioStrategy just to reuse its process_pages
        # (it only uses self.linking_nodes and the visitor functions)
        temp = DrawioStrategy.__new__(DrawioStrategy)
        temp.processes = self.processes
        temp.linking_nodes = DrawioStrategy.linking_nodes.__get__(temp, DrawioStrategy)
        temp.walkthrough_goto_node = DrawioStrategy.walkthrough_goto_node.__get__(temp, DrawioStrategy)
        temp.walkthrough_link_out_node = DrawioStrategy.walkthrough_link_out_node.__get__(temp, DrawioStrategy)
        temp.process_pages(start_page, project)

    def linking_nodes(self, *args, **kwargs):
        """Provided for compatibility with execute_linked_process."""
        from tricc_oo.strategies.input.drawio import DrawioStrategy
        temp = DrawioStrategy.__new__(DrawioStrategy)
        return DrawioStrategy.linking_nodes(temp, *args, **kwargs)
