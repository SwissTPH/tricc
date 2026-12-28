"""
FHIRStrategy: standard FHIR SDC output strategy for TRICC.

Generates:
- FHIR Questionnaire (one per process, with SDC extensions)
- CQL Libraries (helper + per-resource)
- FHIR StructureMap / FLM (data extraction)
- FHIR ValueSets (from TRICC CodeSystems)
- FHIR Binary (images)
- FSH files (via fsh_serializer)

This is the reusable FHIR base layer. openSRP/fhircore-specific resources
(Composition, PlanDefinition) are added by
``OpenSRPStrategy`` which inherits from this class.
"""

from __future__ import annotations

import copy
import datetime
import json
import logging
import os
import re
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Set, Tuple

from tricc_oo.converters.fhir.concept_mapper import get_fhir_resource
from tricc_oo.converters.utils import quoted_literal
from tricc_oo.converters.fhir.structuremap import (
    apply_questionnaire_item_to_rule,
    build_extraction_rule,
    build_procedure_extraction_rule,
    build_extraction_structuremap,
    extraction_rule_link_ids,
    extraction_rules_conflict,
    merge_extraction_rules,
    target_structuremap_extension,
)
from tricc_oo.converters.fhir.ids import (
    fhir_resource_id,
    is_valid_fhir_id,
    readable_resource_filename,
    to_fhir_id,
)
from tricc_oo.converters.fhir.cql_value import (
    is_observation_value_accessor,
    cql_helper_value_block,
    wrap_cql_for_item_type,
)
from tricc_oo.converters.retrieval import is_retrieval_node, iter_retrievals
from tricc_oo.visitors.calls import (
    E_FUNCTION_NOT_EXPORTABLE,
    function_call_arguments,
    function_call_name,
    inline_function_call,
)
from tricc_oo.converters.cql_library import native_function_type
from tricc_oo.converters.fhir.populate_helper import (
    ENCOUNTER_CONTEXT,
    HISTORY_CONTEXT,
    cql_helper_populate_block,
    is_derived_populate,
    populate_reads_multiple,
    populate_source_concept,
    populate_logic_type,
    populate_value_type,
    populate_define_name,
    populate_fhir_item_type,
    populate_unit,
    resolve_populate_reference,
    retrieval_cql_defines,
    retrieval_cql_expression,
)
from tricc_oo.converters.fhir.repeat_helper import (
    build_questionnaire_repeat_extension,
    cql_helper_repeat_block,
    get_observation_cql_accessor,
    get_observation_cql_accessor_for_node,
    should_emit_repeat_metadata,
)
from tricc_oo.converters.fhir.questionnaire_item_mapper import (
    CALCULATE_NODE_TYPES,
    CQF_EXT_TEXT_EXPRESSION,
    FHIR_TYPE_DISPLAY,
    FHIR_TYPE_GROUP,
    NODE_TYPE_TO_FHIR,
    SDC_EXT_ANSWER_OPTIONS_TOGGLE,
    SDC_EXT_CALCULATED_EXPR,
    SDC_EXT_ENABLE_WHEN_EXPR,
    SDC_EXT_HIDDEN,
    SDC_EXT_INITIAL_EXPR,
    build_answer_options_toggle_expression,
    build_enable_when_expression,
    build_required_expression,
    build_hidden_extension,
    build_initial_expression_fhirpath,
    FHIR_TYPE_INTEGER,
    build_launch_context_extension,
    session_answer_fhirpath,
    SDC_EXT_LAUNCH_CONTEXT,
    SESSION_LAUNCH_CONTEXT,
    build_initial_expression,
    build_calculated_expression_fhirpath,
    build_item_answer_media_extension,
    build_item_control_display_item,
    build_page_item_control_extension,
    build_item_media_extension,
    build_unit_extension,
    get_display_type_extensions,
    get_fhir_item_type,
    image_content_type,
    is_hidden,
    is_repeating,
    item_allows_initial,
    set_item_extension,
    set_item_text_expression,
    add_translations,
    should_skip,
    strip_illegal_initials,
    dedupe_singleton_item_extensions,
)
from tricc_oo.converters.tricc_to_xls_form import get_export_name
from tricc_oo.converters.xml_to_tricc import shield_required
from tricc_oo.converters.datadictionnary import concept_text, lookup_codesystems_code
from tricc_oo.converters.fhir.text_format import (
    TEXT_FORMAT_MARKDOWN,
    TEXT_FORMATS,
    plain_text,
    set_text_rendering,
)
from tricc_oo.serializers.xls_form_translations import node_concept, translations_active
from tricc_oo.converters.fhir.session_helper import (
    cql_helper_session_block,
    session_answer_cql,
    session_codes_cql,
)
from tricc_oo.models.base import (
    and_join,
    RETURNS_BOOLEAN,
    RETURNS_NUMBER,
    TriccGroup,
    TriccNodeType,
    TriccOperation,
    TriccOperator,
    TriccReference,
    TriccNull,
    TriccStatic,
    get_repeat,
)
from tricc_oo.models.tricc import (
    TriccNodeBaseModel,
    TriccNodeCalculateBase,
    TriccNodeDecimal,
    TriccNodeInputModel,
    TriccNodeInteger,
    TriccNodeSelect,
    TriccNodeSelectOne,
    TriccNodeSelectOption,
    TriccNodeSelectYesNo,
    TriccNodeTrigger,
)
from tricc_oo.models.calculate import (
    TriccNodeCreateTask,
    TriccNodeDisplayCalculateBase,
    TriccNodeEnd,
    TriccNodePopulate,
)
from tricc_oo.visitors.utils import END_OF_INTERVENTION_ORDER, PROCESS_ORDER, process_order
from tricc_oo.models.tricc import TriccNodeMainStart
from tricc_oo.strategies.output.base_output_strategy import (
    BaseOutPutStrategy, bracket_arithmetic, round_precision,
)
from tricc_oo.strategies.registry import register_output_strategy
from tricc_oo.strategies.output.capabilities import Capabilities
from tricc_oo.strategies.output.registry import implements, not_implemented
from tricc_oo.visitors.tricc import (
    get_applicability_expression,
    get_node_expressions,
    get_prev_instance_skip_expression,
    get_process,
    is_ready_to_process,
    serialize_display_relevance,
    is_display_skip_widget,
)
from tricc_oo.visitors.text_injection import (
    message_to_concatenate_operation,
    serialize_injection_for_js_text,
)
from tricc_oo.text.model import TriccText
logger = logging.getLogger("default")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
DEFAULT_BASE_URL = "https://fhir.tricc.io"
FHIR_VERSION = "4.0.1"
QUESTIONNAIRE_PROFILE = "http://hl7.org/fhir/uv/sdc/StructureDefinition/sdc-questionnaire"
LIBRARY_PROFILE = "http://hl7.org/fhir/StructureDefinition/Library"
STRUCTUREMAP_PROFILE = "http://hl7.org/fhir/StructureDefinition/StructureMap"
# Questionnaire → Library link read by FHIR-Core before evaluating CQL initialExpression.
CQF_LIBRARY_EXT = "http://hl7.org/fhir/StructureDefinition/cqf-library"
VALUESET_PROFILE = "http://hl7.org/fhir/StructureDefinition/ValueSet"
CODESYSTEM_PROFILE = "http://hl7.org/fhir/StructureDefinition/CodeSystem"

# List-context operators that work on collections without needing .first().value
LIST_CONTEXT_OPERATORS = {"contains", "selected", "has_qualifier", "count"}

# Hidden-item labels generated by graph rewiring (not author-facing copy).
_INTERNAL_ITEM_LABEL_PREFIXES = ("path:", "contains:", "save:")

# Hidden items of these types are candidates for unused-calculate pruning.
_PRUNE_CALC_ITEM_TYPES = frozenset({"boolean", "string", "integer", "decimal", "quantity"})
_LINK_ID_IN_EXPRESSION = re.compile(r"""linkId\s*=\s*['"]([^'"]+)['"]""")
# linkId whose `.answer` an expression reads: the last `where(linkId=…)` of the path.
_ANSWER_LINK_ID_IN_EXPRESSION = re.compile(r"""linkId\s*=\s*['"]([^'"]+)['"]\s*\)\s*\.answer""")
_NUMERIC_LITERAL = re.compile(r"^-?\d+(\.\d+)?$")
# An answer path not already followed by the `.where($this.exists())` wrapper.
_NOT_WRAPPED_YET = r"(?!\.where\(\$this\.exists\(\)\))"
# `native` calls with no FHIRPath or CQL rendering here (the expression is written `Zscore`,
# FUNCTION_MAP knows `ZScore`): passed through, they became the text 'Zscore'.
_NATIVE_UNSUPPORTED_FUNCTIONS = frozenset({"zscore", "izscore"})


# Choice EQUAL wraps as ``…answer.where($this.exists()).value.code = 'x'``.
# HAPI does not resolve that chain; membership ``answer.where($this.value.code = 'x')`` does.
# See fix/20260824-fhirpath-choice-equality.md.
_CHOICE_CODE_EQUALITY = re.compile(
    r"^(?P<base>.+)\.value(?:Coding)?\.code\s*(?P<op>=|!=)\s*(?P<code>'[^']*'|\"[^\"]*\")$"
)
# A single-quoted option code, as an authored ``'option_1'`` serialises to.
# See fix/20260902-select-operand-coded-equality.md.
_CODE_LITERAL = re.compile(r"^'(?P<code>[^']*)'$")
# An operand expression that still yields ``…answer`` elements, so
# ``.where($this.value.code = …)`` can be applied to it. An operand already
# reduced to a code (a COALESCE union of ``.value.code`` members, say) must keep
# a plain ``=`` comparison instead.
_ANSWER_COLLECTION = re.compile(r"\.answer\)*$")
# A suffix call binds to the *last operand* of a bare binary expression:
# ``A & B.length()`` parses as ``A & (B.length())``, so the operand of the call
# has to be parenthesised first. See fix/20260902-fhirpath-suffix-precedence.md.
_FHIRPATH_BINARY_OP = re.compile(
    r"\s(?:&|\+|-|\*|/|!=|<=|>=|=|<|>|and|or|xor|implies|div|mod|in|contains)\s"
)
_DECIMAL_ONE = Decimal("1.0")


def format_fhirpath_decimal(value) -> str:
    """Render ``value`` as a FHIRPath decimal literal (always with a fraction).

    Uses ``decimal.Decimal`` so draw.io ``12``, ``12.0``, and ``4.3`` all become
    a typed decimal (``12.0``, ``4.3``) instead of appending ``'.0'`` to a string.
    """
    if isinstance(value, bool) or value is None:
        raise ValueError(f"not a decimal literal: {value!r}")
    try:
        number = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError(f"not a decimal literal: {value!r}") from exc
    if not number.is_finite():
        raise ValueError(f"not a finite decimal: {value!r}")
    if number == number.to_integral_value():
        return format(number.quantize(_DECIMAL_ONE), "f")
    rendered = format(number, "f")
    whole, _, frac = rendered.partition(".")
    frac = frac.rstrip("0") or "0"
    return f"{whole}.{frac}"


_RETURNS_INTEGER = frozenset(
    {
        TriccOperator.AGE_DAY,
        TriccOperator.AGE_MONTH,
        TriccOperator.AGE_YEAR,
        TriccOperator.COUNT,
        TriccOperator.GET_NUMBER_OF_REPEAT,
        TriccOperator.CAST_INTEGER,
    }
)
_ITEM_READER_EXPRESSION_URLS = frozenset(
    {
        SDC_EXT_CALCULATED_EXPR,
        SDC_EXT_INITIAL_EXPR,
        SDC_EXT_ENABLE_WHEN_EXPR,
        SDC_EXT_ANSWER_OPTIONS_TOGGLE,
    }
)

# CQL helper library template (based on pyfhirsdc/core_fhir/cql/pyfhirsdc.cql patterns)
# Library names are quoted so FHIR-safe ids with hyphens are valid CQL identifiers.
CQL_HELPER_TEMPLATE = """\
library "{library_id}" version '1.0.0'

using FHIR version '{fhir_version}'

include FHIRHelpers version '{fhir_version}' called FHIRHelpers

// Current-visit Encounter id, passed in by the client at $populate time (null on a
// visit's first process — nothing recorded yet this encounter, which is expected).
// See feature/20260812-intervention-order-and-dedup.md.
parameter encounterid String default null

context Patient

// ── Observation helpers (repeat-aware, current-encounter-scoped) ─────────────

{repeat_helpers}

// ── Populate context helpers ─────────────────────────────────────────────────

{populate_helpers}

{value_helpers}

// ── Condition helpers ─────────────────────────────────────────────────────────

// Matched by code across any system, and by clinical-status code rather than a
// declared concept: neither a `codesystem` nor a `code` declaration exists in this
// library. See fix/20260914-cql-retrieve-codesystem.md.
define function HasCondition(code String):
  exists(
    ("HistoryConditions") C
      where ConditionHasCode(C, code)
        and exists(C.clinicalStatus.coding CS where CS.code = 'active')
  )

// ── Content version ───────────────────────────────────────────────────────────
// Build version of this export. See fix/20261116-content-version-reference.md.
define function GetContentVersion():
  '{content_version}'

// ── Age helpers ───────────────────────────────────────────────────────────────
// From PatientBirthDate (First([Patient])), not the implicit Patient singleton.

define AgeInDays:
  CalculateAgeInDays(PatientBirthDate)

define AgeInMonths:
  CalculateAgeInMonths(PatientBirthDate)

define AgeInYears:
  CalculateAgeInYears(PatientBirthDate)
"""

# CQL child library template (per Questionnaire / PlanDefinition)
CQL_CHILD_TEMPLATE = """\
library "{library_id}" version '1.0.0'

using FHIR version '{fhir_version}'

include FHIRHelpers version '{fhir_version}' called FHIRHelpers
include "{helper_library_id}" version '1.0.0' called Helper

context Patient

"""


_HELPER_CALL_WITH_ARGUMENTS = re.compile(r"\bHelper\.\w+\(\s*[^)\s]")
_CQL_KEYWORDS = frozenset({"null", "true", "false", "and", "or", "not", "is", "as", "xor", "implies", "FHIR"})


def _only_helper_reads(expression: str) -> bool:
    """True when ``expression`` reads nothing but Helper definitions (``Helper.X``), literals
    and system functions, so it can move into the Helper library."""
    text = re.sub(r"'(?:[^'\\]|\\.)*'", "''", expression)
    text = re.sub(r'\bHelper\.(?:"[^"]*"|\w+)', "", text)
    if '"' in text:
        return False
    for match in re.finditer(r"\b[A-Za-z_]\w*\b", text):
        call = text[match.end():].lstrip().startswith("(")
        member = text[:match.start()].endswith(".")
        if match.group(0) not in _CQL_KEYWORDS and not call and not member:
            return False
    return True


def _read_populate(node) -> bool:
    """A populate read from outside the form (not a derived one, computed from the reads:
    feature/20261204-requires-derived-calculates.md)."""
    return isinstance(node, TriccNodePopulate) and not is_derived_populate(node)


# id of the Parameters contained in a Questionnaire holding the diagnosis labels of DiagnosisList
DIAGNOSIS_LABELS_ID = "diagnosis-labels"


#: how FHIR writes these functions (feature/20261226-function-registry.md §4)
AGE_DOC = (
    "CQL only (a FHIRPath expression cannot use it): the Helper library's age of the FHIR Patient, from its "
    "birthDate (CalculateAgeInDays / Months / Years); given a date as argument, CQL's AgeInDays / Months / Years "
    "of that date."
)
FORMAT_DATE_DOC = (
    "CQL only (a FHIRPath expression cannot use it): ToString(date), always ISO YYYY-MM-DD; the format argument "
    "is not used."
)
DATETIME_TO_DECIMAL_DOC = (
    "In CQL, the whole days between 1970-01-01 and the date (the time of day is dropped); in FHIRPath, the "
    "value's toDecimal()."
)

#: the catalogue functions without an operator (the retrievals) that the Helper library defines
#: (``converters/fhir/populate_helper``, ``repeat_helper``): FHIR writes them as they are called
HELPER_LIBRARY_FUNCTIONS = frozenset({
    "GetConditionValue", "GetEncounterConditionValue", "GetEncounterObservationValue", "GetEncounterValue",
    "GetFacilityValue", "GetHistoryCondition", "GetHistoryConditionValue", "GetHistoryObservation",
    "GetHistoryObservationCodesSince", "GetHistoryObservationSince", "GetHistoryObservationValue",
    "GetHistoryObservationValueSince", "GetLocationValue", "GetObservationValue", "GetPatientValue",
    "GetPractitionerValue",
})


@register_output_strategy("FHIRStrategy")
class FHIRStrategy(BaseOutPutStrategy):
    """Standard FHIR SDC output strategy.

    Generates Questionnaire, Library+CQL, StructureMap/FLM, ValueSet, Binary,
    and FSH files from a TRICC project graph.

    Attributes:
        processes: List of process names to handle (default ``["main"]``).
        base_url: Canonical base URL for generated resources.
        questionnaires: Dict mapping process name → Questionnaire resource dict.
        cql_defines: Dict mapping process name → list of CQL define strings.
        structuremaps: Dict mapping process name → StructureMap resource dict.
        valuesets: Dict mapping list_name → ValueSet resource dict.
        binaries: List of Binary resource dicts (images).
    """
    capabilities = Capabilities(
        key="fhir",
        description="FHIR SDC Questionnaire with CQL libraries; inline = FHIRPath, library = CQL.",
        retrieval_contexts=("patient", "facility", "practitioner", "location", "encounter", "history", "custom"),
        populate_contexts=("patient", "facility", "practitioner", "location", "encounter", "history"),
        data_types=("note", "select_one", "select_multiple", "select_yesno", "integer", "decimal", "text", "date",
                    "quantity"),
        features=("decision_table_calls", "function_bodies", "runtime_segment_dispatch"),
        limits={"inline_decision_table_rows": 50},
    )

    processes = ["main"]
    # FHIRPath (Questionnaire extensions) and CQL (the libraries); an @implements without context is CQL
    expression_contexts = ("inline", "library")
    default_context = "library"
    operation_prefixes = {"inline": "tricc_operation_fhirpath_", "library": "tricc_operation_"}
    # catalogue functions with no operator that the Helper library defines (feature/20261226-function-registry.md)
    library_functions = HELPER_LIBRARY_FUNCTIONS
    # Feature.FUNCTION_BODIES: a calculate function call stays a FUNCTION_CALL: FHIRPath writes the body
    # inline, CQL calls a ``define function`` written once in the Helper library
    # (feature/20261125-calculate-functions.md, feature/20261227-function-bodies.md)
    # Feature.DECISION_TABLE_CALLS: decision table calls are kept as DMN_CALL: CQL writes the table
    # inline, FHIRPath reads a large table from a Parameters contained in the Questionnaire
    # (fix/20261209-fhir-decision-table-contained-lookup.md)
    # Feature.RUNTIME_SEGMENT_DISPATCH: a dispatch between segments whose rows are left by patient data is
    # written here: one segment per remaining target, started by its row condition
    # (feature/20261224-dmn-dispatch.md §2.2)
    project = None
    output_path = None

    def __init__(
        self,
        project,
        output_path: str,
        base_url: str = DEFAULT_BASE_URL,
        use_value_sets: bool = False,
        text_format: str = TEXT_FORMAT_MARKDOWN,
    ):
        """Initialise the FHIRStrategy.

        Args:
            project: The TRICC project object.
            output_path: Directory path for output files.
            base_url: Canonical base URL for FHIR resources.
            use_value_sets: If True, generate external ValueSets and reference them via answerValueSet.
                            If False (default), hardcode options directly in the Questionnaire as answerOption
                            (easier for standalone testing).
            text_format: How the formatted label is written next to the plain ``text``:
                ``"markdown"`` (rendering-markdown, default) or ``"html"`` (rendering-xhtml).
                See fix/20261120-fhir-text-format.md.
        """
        super().__init__(project, output_path)
        if text_format not in TEXT_FORMATS:
            raise ValueError(f"FHIRStrategy: text_format must be one of {TEXT_FORMATS}, not {text_format!r}")
        self.text_format = text_format
        self.base_url = (base_url or "https://fhir.tricc").rstrip("/")
        self.use_value_sets = use_value_sets
        self.questionnaires: Dict[str, dict] = {}
        # Build version, also returned by GetContentVersion() (fix/20261116-content-version-reference.md)
        self.content_version = datetime.datetime.now().strftime("%Y%m%d%H%M")
        self.cql_defines: Dict[str, List[str]] = {}
        # populate concept read -> linkIds reading it (unpersisted-concept warning)
        self._populate_reads: Dict[str, set] = {}
        # linkIds another Questionnaire carries (fix/20261208-fhir-cross-questionnaire-reads.md)
        self._carried_link_ids: set = set()
        # decision tables read from a contained Parameters, by id: (table, policy)
        # (fix/20261209-fhir-decision-table-contained-lookup.md)
        self._contained_tables: Dict[str, tuple] = {}
        # calculate node id -> computed only from populated data
        # (fix/20261209-fhir-populate-derived-not-recorded.md)
        self._populate_derived: Dict[str, bool] = {}
        self._ends: Optional[List[TriccNodeEnd]] = None
        # order of the processes not in PROCESSES, assigned once per export (process_order)
        self._custom_process_orders: Dict[object, int] = {}
        self._warned_ends: set = set()
        # a CQL define reads a value of an earlier form from the visit's responses (Helper)
        self._session_cql_reads = False
        # {Questionnaire key: {diagnosis code: label}} read by DiagnosisList (contained table)
        self._diagnosis_label_rows: Dict[str, Dict[str, str]] = {}
        self._end_gates: Dict[int, object] = {}
        # {Questionnaire key: linkIds a later form reads from its response (%session)}: kept
        self._session_reads: Dict[str, set] = {}
        # (carry item, source Questionnaire key, linkId) of the values read from %session
        self._session_carries: List[Tuple[dict, str, str]] = []
        # generated Helper defines replacing Helper function calls in item defines, by name
        # (feature/20261125-requires-and-implied-retrievals.md §4)
        self._helper_defines: Dict[str, str] = {}
        # Create task nodes reached by the walk, per target intervention
        # (feature/20261208-create-task-fhir.md)
        self.create_tasks: Dict[str, list] = {}
        # select_multiple concept names (populate list carry, feature/20260929-cql-populate-wiring.md §10)
        self._select_multiple_concepts: set = set()
        self.structuremaps: Dict[str, dict] = {}
        self.extraction_maps: Dict[str, dict] = {}
        self.extraction_rules: Dict[str, list] = {}
        self.valuesets: Dict[str, dict] = {}
        self.binaries: List[dict] = []
        self._image_binary_ids: Dict[str, str] = {}
        self._project_image_index: Optional[Dict[str, str]] = None
        self._form_id: Optional[str] = None
        self._item_path_index: Optional[Dict[str, Dict[str, List[str]]]] = None
        self._item_path_index_key = None
        self.cql_libraries: Dict[str, str] = {}
        self.libraries: Dict[str, dict] = {}   # Phase 2: actual FHIR Library resources
        self.fml_mappings: Dict[str, str] = {}
        # Simple stack for building nested Questionnaire items (groups/activities)
        # The group item of each activity instance (id) and its Questionnaire: an item nests
        # in its activity's group, an activity's group in its caller's. Keyed by activity, not
        # by walk order: the walk stashes a called activity and goes on with the next segment
        # (fix/20261208-fhir-flow-order.md).
        self._activity_items: Dict[int, Tuple[str, dict]] = {}
        # Item order: path_len (flowchart distance) then emit sequence.
        self._item_sort_keys: Dict[int, tuple] = {}
        self._item_seq: int = 0
        # Which Questionnaire / item an expression is currently serialised for.
        # GET_INHERITED_VALUE needs it to tell "version in this process" (live
        # FHIRPath) from "version elsewhere" (CQL initialExpression dedup).
        self._current_segment: Optional[str] = None
        self._current_node_link_id: Optional[str] = None
        # Display text authored with ``${REF}``: (node, item, CONCATENATE op).
        # Resolved to a cqf-expression once every Questionnaire item exists, so
        # references can use nested item paths. See
        # fix/20260831-fhir-dynamic-display-text.md.
        self._pending_text_expressions: List[Tuple[object, dict, object]] = []
        # True while serialising display text: choice references then render the
        # option label (.value.display) rather than the code.
        self._in_display_text: bool = False
        # Cycle guard for relevance inlined in place of a non-answerable operand
        # (fix/20260828-answer-reference-on-non-answerable-node.md).
        self._inlining_relevance: set[int] = set()
        self._reference_node_index_cache: Optional[Dict[str, object]] = None
        # id(activity) -> group relevance with the previous-instance skip applied
        # (feature/20261117-activity-procedure-dedup.md §1a).
        self._activity_group_relevance: Dict[int, object] = {}
        # activity instances exported as a Questionnaire group, in relevance-walk order
        self._activity_groups: List[object] = []
        # One-level sections (feature/20261120-questionnaire-pages.md): id(item) -> node;
        # segment -> linkIds of the hidden activity items; (segment, linkId) -> its sections
        self._item_nodes: Dict[int, object] = {}
        self._unit_links: Dict[str, set] = {}
        self._unit_sections: Dict[Tuple[str, str], List[dict]] = {}
        # (segment, linkId) -> page TriccGroup opening sections; segment -> [(item, activity
        # linkId)] of items of a non-page activity gated on it (paginated forms)
        self._group_units: Dict[Tuple[str, str], TriccGroup] = {}
        self._absorbed: Dict[str, List[Tuple[dict, str]]] = {}

    def get_tricc_operation_expression(self, operation):
        # For CQL
        ref_expressions = []
        original_references = []
        if not hasattr(operation, "reference"):
            return self.get_tricc_operation_operand(operation)
        if operation.operator == TriccOperator.FUNCTION_CALL:
            return self.function_call_cql(operation)
        if operation.operator == TriccOperator.DMN_CALL:
            # computed once at $populate: the inline expansion
            return self.convert_expression_to_cql(operation.reference[0])
        for r in operation.reference:
            if isinstance(r, list):
                r_expr = [
                    (
                        self.get_tricc_operation_expression(sr)
                        if isinstance(sr, TriccOperation)
                        else self.get_tricc_operation_operand(sr)
                    )
                    for sr in r
                ]
                original_references.append(r)
            elif isinstance(r, TriccOperation):
                r_expr = self.get_tricc_operation_expression(r)
                original_references.append(r)
            else:
                r_expr = self.get_tricc_operation_operand(r)
                original_references.append(r)
            if isinstance(r_expr, TriccReference):
                r_expr = self.get_tricc_operation_operand(r_expr)
            ref_expressions.append(r_expr)

        # build lower level
        writer = self.operator_method(operation.operator)  # @implements (feature/20261226-function-registry.md)
        if writer is not None:
            return writer(ref_expressions, original_references)
        else:
            raise NotImplementedError(
                f"This type of operation '{operation.operator}' is not supported in this strategy"
            )

    def resolve_form_id(self, start_pages=None) -> str:
        """Resolve and cache the form id (folder name; may contain ``_``): the intervention name.

        Args:
            start_pages: Unused; kept for callers. See ``TriccIntervention.intervention_name``.

        Returns:
            Raw form id string used for output paths.
        """
        if getattr(self, "_form_id", None):
            return self._form_id
        resolve = getattr(self.project, "intervention_name", None)
        form_id = (resolve() if callable(resolve) else None) or "fhir-form"
        self._form_id = form_id
        return form_id

    @property
    def fhir_form_id(self) -> str:
        """FHIR-safe form id prefix for resource ids (no underscores)."""
        return to_fhir_id(getattr(self, "_form_id", None) or "fhir-form")

    def execute(self):
        """Run the full FHIR export pipeline."""
        version = self.content_version
        logger.info(f"FHIRStrategy: build version {version}")
        # Resolve form id before library assembly so Library ids match PlanDefinitions
        self.resolve_form_id()
        if "main" in self.project.start_pages:
            self._activity_items = {}  # reset nesting for a fresh run
            self._pending_text_expressions = []
            self.process_base(self.project.start_pages, pages=self.project.pages, version=version)
        else:
            logger.critical("Main process required")
            return

        logger.info("FHIRStrategy: generating relevance (enableWhenExpression)")
        self.process_relevance(self.project.start_pages, pages=self.project.pages)
        self._apply_absorbed_gates()
        logger.info("FHIRStrategy: generating calculate (initialExpression / CQL)")
        self.process_calculate(self.project.start_pages, pages=self.project.pages)
        logger.info("FHIRStrategy: generating dynamic display text (cqf-expression)")
        self.process_display_text(self.project.start_pages, pages=self.project.pages)
        logger.info("FHIRStrategy: generating export (StructureMap)")
        self.process_export(self.project.start_pages, pages=self.project.pages)

        self._add_activity_done_items()

        logger.info("FHIRStrategy: writing output files")
        self._sanitize_questionnaires()
        self._sync_session_carry_types()
        self._prune_unused_hidden_calculates()
        # A group whose last hidden calculate just went is now a dangling section header
        # (fix/20260828-empty-group-pruning.md).
        self._prune_empty_groups()
        self._hide_hidden_only_sections()
        # StructureMaps and CQL libraries must see the pruned Questionnaire
        # (fix/20260824-prune-unused-initial-calculates.md).
        self._assemble_extraction_maps()
        self._warn_unpersisted_populate_concepts()
        self._drop_undefined_cql_initial_expressions()
        self._assemble_cql_libraries()
        self._attach_target_structuremap_extensions()
        self._attach_cqf_library_extensions()
        self._attach_decision_table_resources()
        self._attach_diagnosis_label_resources()
        self.export(self.project.start_pages, version=version)
        logger.info("FHIRStrategy: validating")
        self.validate()

        # Final visibility log (helps developers immediately see the state of the FHIR export)
        logger.info(
            f"FHIRStrategy complete: {len(self.questionnaires)} questionnaire(s), "
            f"{len(self.cql_libraries)} CQL library file(s) written, "
            f"{len(self.fml_mappings)} FML mapping(s). "
            "See validate() output above for completeness warnings."
        )

    _YESNO_TRUE_MARKERS = {"true", "yes", "1", "y"}
    _YESNO_FALSE_MARKERS = {"false", "no", "0", "n"}

    def _boolean_choice_orientation_extension(self) -> Optional[dict]:
        """Rendering hint for visible boolean Questionnaire items.

        Generic FHIR SDC has none. ``OpenSRPStrategy`` overrides this to emit
        ``questionnaire-choiceOrientation=horizontal`` so Yes/No sit side by
        side. See ``feature/20260819-boolean-choice-orientation.md``.
        """
        return None

    @classmethod
    def _is_yesno_boolean_select(cls, node):
        """True if a select_one node's 2 options are a yes/no (true/false) pair,
        the case rendered as a native FHIR boolean item instead of a choice."""
        options = getattr(node, "options", None) or {}
        if len(options) != 2:
            return False
        markers = cls._YESNO_TRUE_MARKERS | cls._YESNO_FALSE_MARKERS
        opt_names = {str(o.name).lower() for o in options.values()}
        opt_codes = {str(getattr(o, "code", "")).lower() for o in options.values()}
        return bool(opt_names & markers or opt_codes & markers)

    @classmethod
    def _yesno_option_boolean_literal(cls, option):
        """FHIRPath boolean literal ('true'/'false', unquoted) for a select option
        belonging to a yes/no boolean-mapped select, or None if it isn't one."""
        marker = str(getattr(option, "code", None) or option.name).lower()
        if marker in cls._YESNO_TRUE_MARKERS:
            return "true"
        if marker in cls._YESNO_FALSE_MARKERS:
            return "false"
        return None

    def _get_project_image_content(self, file_name: str) -> Optional[str]:
        """Look up the base64 payload for a draw.io-embedded image by file name.

        ``project.images`` is populated once, at parse time, by
        ``xml_to_tricc.enrich_node``/``process_edges`` for every node/option
        that had an image-decorator box wired to it — it is the only place
        the actual image bytes live once parsing is done (the on-disk
        ``media-tmp/images/`` copy is not reachable from an output strategy,
        which only knows ``output_path``). Indexed lazily and cached since
        every question/option in a form is resolved against it.

        Args:
            file_name: Image file name as stored on ``node.image``/``opt.image``.

        Returns:
            The base64-encoded image payload, or ``None`` if not found.
        """
        if self._project_image_index is None:
            self._project_image_index = {
                entry["file_path"]: entry["image_content"]
                for entry in (getattr(self.project, "images", None) or [])
                if entry.get("file_path")
            }
        return self._project_image_index.get(file_name)

    def _register_image_binary(self, file_name: Optional[str]) -> Optional[Tuple[str, str]]:
        """Ensure a Binary resource exists for an image file, returning (id, contentType).

        Idempotent: the same file name always resolves to the same Binary id
        (deterministic UUID5, like every other resource id in this strategy),
        and is only appended to ``self.binaries`` once even if referenced from
        several questions/options.

        Args:
            file_name: Image file name as stored on ``node.image``/``opt.image``,
                or ``None``/empty if the node/option has no image.

        Returns:
            ``(binary_id, content_type)``, or ``None`` if there is no image,
            its type is unsupported, or its content could not be found.
        """
        if not file_name:
            return None
        content_type = image_content_type(file_name)
        if content_type is None:
            logger.warning("Image '%s' has no recognizable content type, skipping", file_name)
            return None
        if file_name in self._image_binary_ids:
            return self._image_binary_ids[file_name], content_type
        content = self._get_project_image_content(file_name)
        if content is None:
            logger.warning("Image '%s' referenced by a node but no content found, skipping", file_name)
            return None
        form_key = self.resolve_form_id()
        binary_id = fhir_resource_id(form_key, "Binary", file_name)
        self.binaries.append({
            "resourceType": "Binary",
            "id": binary_id,
            "contentType": content_type,
            "data": content,
        })
        self._image_binary_ids[file_name] = binary_id
        return binary_id, content_type

    def _build_item_media_extension(self, file_name: Optional[str]) -> Optional[dict]:
        """Build an itemMedia extension for a question's ``.image``, if any."""
        registered = self._register_image_binary(file_name)
        if registered is None:
            return None
        binary_id, content_type = registered
        return build_item_media_extension(binary_id, content_type)

    def _build_item_answer_media_extension(self, file_name: Optional[str]) -> Optional[dict]:
        """Build an itemAnswerMedia extension for an answer option's ``.image``, if any."""
        registered = self._register_image_binary(file_name)
        if registered is None:
            return None
        binary_id, content_type = registered
        return build_item_answer_media_extension(binary_id, content_type)

    def generate_base(
        self, node, processed_nodes=None, stashed_nodes=None, process=None, warn=False, **kwargs
    ):
        """Build a Questionnaire.item from a TRICC node using the central mapper.

        Supports basic nesting: group-like nodes (activity_start, start, etc.)
        become "group" items and subsequent siblings are attached under them
        until a corresponding end node is seen. ``_flatten_sections`` then turns
        that nesting into one level of sections.
        """
        if isinstance(node, TriccNodeCreateTask):
            self._register_create_task(node)
        tricc_type = getattr(node, 'tricc_type', None)
        if tricc_type is None:
            tricc_type = getattr(node, 'type', None) or str(getattr(node, '__class__', '')).lower()
        if tricc_type == TriccNodeType.select_multiple and getattr(node, "name", None):
            # populate nodes reading this concept get the whole option list (§10)
            self._select_multiple_concepts.add(node.name)

        if should_skip(tricc_type) or isinstance(node, TriccNodeSelectOption):
            return True

        carried = self._in_each_carried_segment(
            self.generate_base, node, processed_nodes, stashed_nodes, process, warn, **kwargs
        )
        if carried is not None:
            return carried

        if processed_nodes is None:
            processed_nodes = kwargs.get("processed_nodes")
        if processed_nodes is not None and node in processed_nodes:
            # Same node object re-stashed by a later predecessor (diamond / fan-in).
            # XLSForm skips the write; FHIR used to append another sibling item.
            # See fix/20260821-opensrp-questionnaire-duplicate-calculates.md.
            return True

        if processed_nodes is not None and not is_ready_to_process(
            node, processed_nodes, strict=False
        ):
            # Same gate as XLSForm generate_base: do not emit until prevs are
            # done, otherwise later pages appear first in the Questionnaire.
            # See fix/20260823-questionnaire-item-order.md.
            return False

        # Segment / process
        segment = self._node_segment(node)

        if segment not in self.questionnaires:
            form_key = self.resolve_form_id()
            q_id = fhir_resource_id(form_key, "Questionnaire", segment)
            q_name = to_fhir_id("questionnaire", segment)
            # "main" is the project's single root process (1 project = 1 Intervention):
            # its human title is the root node's authored label (same source other
            # output strategies use, e.g. xls_form.py/html_form.py), not the segment slug.
            # Every project has a "registration" process: the bare slug made the Start
            # care chooser list identical "questionnaire-registration" entries.
            process_title = segment.replace("-", " ").replace("_", " ").title()
            q_title = f"{form_key} – {process_title}"
            if segment == "main":
                main_page = self.project.start_pages.get("main")
                root_label = getattr(getattr(main_page, "root", None), "label", None)
                if root_label:
                    q_title = plain_text(self._display_value(root_label)) or q_name
            self.questionnaires[segment] = {
                "resourceType": "Questionnaire",
                "id": q_id,
                "url": f"{self.base_url}/Questionnaire/{q_id}",
                "name": q_name,
                "title": q_title,
                "status": "draft",
                # openSRP QuestionnaireActivity requires subjectType: what the intervention is
                # about (feature/20261208-intervention-subject.md)
                "subjectType": [self.intervention_subject()],
                "item": []
            }

        fhir_type = get_fhir_item_type(tricc_type)

        if fhir_type is None:
            # Purely structural/navigation node (activity_end, end, goto, link_in,
            # link_out, exclusive) — never rendered as a Questionnaire item.
            return True

        # Special case requested: treat "yesno" style select_one as native boolean
        if fhir_type == "choice" and self._is_yesno_boolean_select(node):
            fhir_type = "boolean"

        if _read_populate(node):
            # The item is seeded with an `initial` built from this node's CQL
            # accessor, so its type has to match the value that comes back.
            declared_type = populate_fhir_item_type(node)
            if declared_type:
                fhir_type = declared_type
        elif fhir_type == "string" and self._expression_returns_boolean(node):
            fhir_type = "boolean"
        elif fhir_type == "string":
            number_type = self._expression_fhir_number_type(node)
            if number_type:
                fhir_type = number_type

        q = self.questionnaires[segment]
        link_id = get_export_name(node)
        if self._find_item_by_link_id(q.get("item", []), link_id) is not None:
            return True

        raw_label = getattr(node, 'label', None) or getattr(node, 'text', None) or ''
        # ``${REF}`` injection keeps a readable static text here; the live value is
        # rendered from the cqf-expression attached in process_display_text().
        label, text_operation = self._display_text_and_operation(raw_label)
        label = label or ''
        hidden = fhir_type != "group" and (
            is_hidden(tricc_type) or isinstance(node, TriccNodeDisplayCalculateBase)
        )
        if hidden:
            label = self._sanitize_hidden_item_text(node, label)
            # Nothing is rendered for a hidden item, so a text expression there is
            # dead weight the renderer would still have to evaluate.
            text_operation = None
        item = {
            "linkId": link_id,
            "text": label if hidden else self._plain_text(node, "q-display", raw_label),
            "type": fhir_type,
        }
        self._apply_item_required(item, node, hidden=hidden, fhir_type=fhir_type)

        if not hidden:
            set_text_rendering(item, "text", self._display_value(raw_label), self.text_format)
            add_translations(item, "text", self._concept_translations(node, "q-display"))

        if is_repeating(tricc_type):
            item["repeats"] = True

        extensions = get_display_type_extensions(
            getattr(node, 'display_type', None), tricc_type
        )
        # Groups must never carry questionnaire-hidden: SDC-aware renderers hide
        # a group's entire subtree along with it, masking all nested questions.
        if hidden:
            extensions.append(build_hidden_extension())
        media_extension = self._build_item_media_extension(getattr(node, "image", None))
        if media_extension:
            extensions.append(media_extension)
        if fhir_type == "quantity":
            unit = populate_unit(node) if isinstance(node, TriccNodePopulate) else getattr(node, "unit", None)
            if unit:
                extensions.append(
                    build_unit_extension(
                        unit,
                        getattr(node, "unit_system", None),
                        getattr(node, "unit_code", None),
                    )
                )
            else:
                logger.warning(
                    f"FHIRStrategy: quantity item '{link_id}' has no unit; "
                    "the answer Quantity will carry a value with no unit of measure"
                )
        if fhir_type == "boolean" and not hidden:
            orientation_ext = self._boolean_choice_orientation_extension()
            if orientation_ext:
                extensions.append(orientation_ext)
        if extensions:
            item["extension"] = extensions

        if should_emit_repeat_metadata(node):
            item.setdefault("extension", []).append(
                build_questionnaire_repeat_extension(get_repeat(node))
            )

        # Handle options (same logic as before)
        # Skip for boolean (e.g. select_yesno) — they use native true/false instead of choice options
        if fhir_type != "boolean" and hasattr(node, 'options') and node.options:
            if self.use_value_sets:
                pass  # Phase 3
            item["answerOption"] = []
            for opt in node.options.values():
                option_entry = {"valueCoding": self._answer_option_coding(opt)}
                set_text_rendering(
                    option_entry["valueCoding"], "display", self._display_value(opt), self.text_format
                )
                add_translations(
                    option_entry["valueCoding"], "display", self._concept_translations(opt, "q-display")
                )
                answer_media_extension = self._build_item_answer_media_extension(
                    getattr(opt, "image", None)
                )
                if answer_media_extension:
                    option_entry["extension"] = [answer_media_extension]
                item["answerOption"].append(option_entry)

        # === Nesting logic (basic) ===
        is_group_starter = fhir_type == "group" and tricc_type in (
            "start", "activity_start", "page"
        )

        target_list = q["item"]
        parent = self._parent_group_item(node, segment, is_group_starter)
        if parent is not None:
            target_list = parent.setdefault("item", [])

        self._item_seq += 1
        self._item_sort_keys[id(item)] = (
            int(getattr(node, "path_len", 0) or 0),
            self._item_seq,
        )
        self._item_nodes[id(item)] = node
        target_list.append(item)
        if text_operation is not None:
            self._pending_text_expressions.append((node, item, text_operation))

        if is_group_starter and getattr(node, "activity", None) is not None:
            # the items of this activity instance nest under it
            self._activity_items[id(node.activity)] = (segment, item)

        if not hidden:
            self._attach_help_hint_items(item, node)

        return True

    def _apply_item_required(self, item: dict, node, hidden: bool, fhir_type: str) -> None:
        """Set ``item.required`` from a static bool, or ``_required`` from an operation.

        A disabled item stays required in the Questionnaire. The SDC renderer ignores
        ``required`` while ``enableWhen`` or ``enableWhenExpression`` is false, and
        while the item is hidden. Display, group, hidden and trigger items are never
        required.
        """
        if hidden or fhir_type in ("group", "display"):
            return
        if not isinstance(node, TriccNodeInputModel) or isinstance(node, TriccNodeTrigger):
            return
        required = shield_required(getattr(node, "required", None))
        if isinstance(required, TriccStatic) and isinstance(required.value, bool):
            if required.value:
                item["required"] = True
            return
        if not isinstance(required, TriccOperation):
            return
        self._enter_serialisation_context(node)
        try:
            fhirpath_expr = self.convert_expression_to_fhirpath(required)
        except NotImplementedError as exc:
            logger.warning(
                "FHIRStrategy: required expression on %s is not exported (%s)",
                get_export_name(node),
                exc,
            )
            return
        finally:
            self._leave_serialisation_context()
        # The primitive keeps a value next to its expression: HAPI's getRequired() throws on a
        # required with an extension and no value, which crashed the openSRP form as it drew the
        # item. A renderer that evaluates the expression ignores the value; android-fhir does not
        # evaluate it (fix/20261209-fhir-required-expression-value.md).
        item["required"] = False
        item["_required"] = build_required_expression(fhirpath_expr)

    def _display_text_and_operation(self, value) -> Tuple[Optional[str], Optional[object]]:
        """Split a display-text field into static text and its dynamic tree.

        ``${REF}`` injection is loaded as a ``TriccText``
        (``feature/20260909-display-message-ast.md``). FHIR keeps the author's
        tokens in ``item.text`` as a fallback and returns the tree so a
        ``cqf-expression`` can be attached once every Questionnaire item exists.

        Args:
            value: Raw ``label`` / ``hint`` / ``help`` value (str, dict of locales,
                node, ``TriccText``, or leftover ``TriccOperation``).

        Returns:
            ``(static text or None, message/CONCATENATE or None)``.
        """
        if value is None:
            return None, None
        if issubclass(value.__class__, TriccNodeBaseModel) and not isinstance(value, TriccText):
            return self._display_text_and_operation(getattr(value, "label", None))
        if isinstance(value, dict):
            for locale_value in value.values():
                text, operation = self._display_text_and_operation(locale_value)
                if text:
                    return text, operation
            return None, None
        if isinstance(value, TriccText):
            static = serialize_injection_for_js_text(value, self._injection_export_name).strip()
            dynamic = message_to_concatenate_operation(value)
            return (static or None), dynamic
        if isinstance(value, TriccOperation):
            if value.operator != TriccOperator.CONCATENATE:
                # Not produced by ${REF} injection — no dynamic text to render.
                logger.warning(
                    "FHIRStrategy: display text holds a %s operation; only ${REF} "
                    "injection renders dynamically",
                    value.operator,
                )
                rendered = self.get_tricc_operation_expression(value)
                text = str(rendered).strip() if rendered is not None else ""
                return (text or None), None
            static = serialize_injection_for_js_text(value, self._injection_export_name).strip()
            return (static or None), value
        text = str(value).strip()
        return (text or None), None

    def _concept_translations(self, node, use) -> List[Tuple[str, str]]:
        """``(language, text)`` from the node concept's ``use`` designations for every
        tricc.yaml language but the default one (whose text is ``item.text``)."""
        project = self.project
        if not translations_active(project):
            return []
        concept = node_concept(project, node)
        if concept is None:
            return []
        translations = []
        for language in project.languages:
            if language != project.lang_code:
                text = concept_text(concept, use, language, project.lang_code)
                if text:
                    translations.append((language, text))
        return translations

    def _display_value(self, value):
        """The display-text value to render: a node's label, the first non-empty locale
        of a dict, the tree or string itself. A non-``${REF}`` operation gives its
        static text."""
        if issubclass(value.__class__, TriccNodeBaseModel) and not isinstance(value, TriccText):
            return self._display_value(getattr(value, "label", None))
        if isinstance(value, dict):
            return next((v for v in value.values() if v), None)
        if isinstance(value, TriccOperation) and value.operator != TriccOperator.CONCATENATE:
            return self._display_text_and_operation(value)[0]
        return value

    @staticmethod
    def _data_dictionary_text(text: Optional[str], value) -> Optional[str]:
        """``text`` from the data dictionary when it is its own wording, not the label's
        Markdown it was filled with at load (``check_and_add_concept``)."""
        if not isinstance(text, str) or not text.strip():
            return None
        return None if text == serialize_injection_for_js_text(value) else text

    def _plain_text(self, node, use: str, value) -> str:
        """Plain ``text`` of a node: its concept's ``use`` text in the default language
        (data dictionary) when it has its own wording, else the plain rendering of the
        display-text tree, ``${...}`` shown as ``…`` (fix/20261120-fhir-text-format.md)."""
        project = self.project
        value = self._display_value(value)
        concept = node_concept(project, node)
        if concept is not None:
            text = concept_text(concept, use, project.lang_code, project.lang_code)
            curated = self._data_dictionary_text(text, value)
            if curated:
                return curated
        return plain_text(value)

    @staticmethod
    def _injection_export_name(value) -> str:
        """Export name used for a ``${...}`` token in the static fallback text."""
        target = value.value if isinstance(value, TriccReference) else value
        try:
            return str(get_export_name(target))
        except Exception:
            return str(getattr(target, "name", None) or target)

    def _attach_help_hint_items(self, item: dict, node) -> None:
        """Nest help-message / hint-message as itemControl help and flyover children."""
        parent_id = item.get("linkId")
        if not parent_id:
            return
        path_len = int(getattr(node, "path_len", 0) or 0)
        children = []
        help_value = getattr(node, "help", None)
        help_text, help_operation = self._display_text_and_operation(help_value)
        if help_text:
            child = build_item_control_display_item(
                f"{parent_id}-help", self._plain_text(node, "help", help_value), "help"
            )
            set_text_rendering(child, "text", self._display_value(help_value), self.text_format)
            add_translations(child, "text", self._concept_translations(node, "help"))
            children.append(child)
            if help_operation is not None:
                self._pending_text_expressions.append((node, child, help_operation))
        hint_value = getattr(node, "hint", None)
        hint_text, hint_operation = self._display_text_and_operation(hint_value)
        if hint_text:
            child = build_item_control_display_item(
                f"{parent_id}-hint", self._plain_text(node, "hint", hint_value), "flyover"
            )
            set_text_rendering(child, "text", self._display_value(hint_value), self.text_format)
            add_translations(child, "text", self._concept_translations(node, "hint"))
            children.append(child)
            if hint_operation is not None:
                self._pending_text_expressions.append((node, child, hint_operation))
        if not children:
            return
        nested = item.setdefault("item", [])
        item["item"] = children + nested
        for child in children:
            self._item_seq += 1
            self._item_sort_keys[id(child)] = (path_len, self._item_seq)

    def _parent_group_item(self, node, segment: str, is_group_starter: bool) -> Optional[dict]:
        """The group item ``node`` nests in: its activity's group, or for the group of an
        activity (its start), the group of the activity calling it; None at the top level.
        Only a group of the same Questionnaire."""
        owner = getattr(node, "activity", None)
        if is_group_starter:
            caller = getattr(owner, "activity", None)
            owner = caller if caller is not owner else None
        entry = self._activity_items.get(id(owner)) if owner is not None else None
        if entry is None or entry[0] != segment:
            return None
        return entry[1]

    def process_base(self, start_pages, **kwargs):
        self._activity_items = {}
        self._item_sort_keys = {}
        self._item_seq = 0
        self._item_path_index = None
        self._item_nodes = {}
        self._unit_links = {}
        self._unit_sections = {}
        self._group_units = {}
        self._absorbed = {}
        super().process_base(start_pages, **kwargs)
        self._sort_questionnaires()
        self._sort_questionnaire_items()
        # expressions are written after this, so every item path resolves on the flat tree
        self._flatten_sections()
        self._item_path_index = None

    def _sort_questionnaires(self) -> None:
        """Questionnaires in the order of the care processes (``main`` first), as the flow runs
        them, not in the order the walk reached them (fix/20261208-fhir-flow-order.md). A process
        is placed by its number (``_process_rank``), so a tricc.yaml custom process sits where its
        ``after`` puts it (feature/20261224-dmn-dispatch.md §2.1)."""
        walked = list(self.questionnaires or {})
        ranked = sorted(walked, key=lambda k: (-1 if k == "main" else self._process_rank(k), walked.index(k)))
        self.questionnaires = {k: self.questionnaires[k] for k in ranked}

    def _sort_questionnaire_items(self) -> None:
        """Put earlier flowchart nodes first within each Questionnaire / group."""

        def sort_key(item):
            return self._item_sort_keys.get(id(item), (10**9, 10**9))

        def sort_list(items):
            if not items:
                return
            items.sort(key=sort_key)
            for child in items:
                nested = child.get("item")
                if nested:
                    sort_list(nested)

        for q in (self.questionnaires or {}).values():
            sort_list(q.get("item"))

    # ── One-level sections (feature/20261120-questionnaire-pages.md) ──

    SECTION_SEPARATOR = "_Ss_"

    def _is_activity_group_item(self, item: dict, node) -> bool:
        """The group of an activity instance, or of a segment start with a relevance.

        It becomes the hidden item holding the activity relevance; a segment start without
        relevance is dropped (its items kept).
        """
        if item.get("type") != FHIR_TYPE_GROUP:
            return False
        tricc_type = getattr(node, "tricc_type", None)
        if tricc_type == TriccNodeType.activity_start:
            return True
        if tricc_type == TriccNodeType.start:
            return self._is_effective_relevance(self._effective_relevance(node))
        return False

    @staticmethod
    def _is_transparent_group(item: dict, node) -> bool:
        """A segment start without relevance: its group is dropped, its items kept."""
        return item.get("type") == FHIR_TYPE_GROUP and getattr(node, "tricc_type", None) == TriccNodeType.start

    @staticmethod
    def _node_groups(node) -> List[TriccGroup]:
        """The ``TriccGroup`` frames around a node, innermost first (up to its activity)."""
        groups, group, seen = [], getattr(node, "group", None), set()
        while isinstance(group, TriccGroup) and id(group) not in seen:
            seen.add(id(group))
            groups.append(group)
            group = getattr(group, "group", None)
        return groups

    def _is_paged(self, items: List[dict]) -> bool:
        """At least one activity instance or ``TriccGroup`` of the Questionnaire is a page."""
        for item in items or []:
            node = self._item_nodes.get(id(item))
            if node is not None:
                if getattr(node, "tricc_type", None) == TriccNodeType.activity_start and getattr(
                    getattr(node, "activity", None), "page", False
                ):
                    return True
                if any(g.page for g in self._node_groups(node)):
                    return True
            if self._is_paged(item.get("item")):
                return True
        return False

    def _flatten_sections(self) -> None:
        """Replace the nested activity groups of each Questionnaire by top-level sections.

        An activity no longer nests in its caller: the caller's section stops, the called
        activity gets its own, and the caller continues in a new one (``P_Ss_1``, ``C_Ss_1``,
        ``P_Ss_2``). Items outside every activity go to default sections. The activity group
        itself becomes a hidden boolean item (same linkId) that holds the activity relevance
        (``generate_relevance``); its sections are gated on it.

        A Questionnaire with a page (an activity or a ``TriccGroup`` with ``page``) is
        paginated: only pages open sections, every section is a page, and the items of an
        activity that is not a page join the enclosing section, gated on its hidden item.
        Without pages, a block called with ``asGroup`` (its generated group) is a section like
        an activity; with pages, it is a sub-heading unless it is a page.
        """
        for segment, q in (self.questionnaires or {}).items():
            q["item"] = self._flatten_items(segment, q.get("item") or [])

    def _flatten_items(self, segment: str, items: List[dict]) -> List[dict]:
        paged = self._is_paged(items)
        top: List[dict] = []
        # open activities, outermost first: {"linkId", "text", "_text", "unit"}
        activities: List[dict] = []
        state = {"section": None, "unit": None, "sub": None, "subgroup": None, "default": 0}
        counters: Dict[str, int] = {}
        # an authored name may end like a section linkId: never reuse one
        used = self._collect_all_link_ids(items)

        def fresh_link_id(base: str) -> str:
            link_id, k = base, 0
            while link_id in used:
                k += 1
                link_id = f"{base}_{k}"
            used.add(link_id)
            return link_id

        def group_text(target: dict, group: TriccGroup) -> None:
            text, _ = self._display_text_and_operation(getattr(group, "label", None) or "")
            target["text"] = text or ""
            add_translations(target, "text", self._concept_translations(group, "q-display"))

        def open_section(unit: Optional[dict]) -> dict:
            if unit is not None:
                counters[unit["linkId"]] = counters.get(unit["linkId"], 0) + 1
                # Only the first section of a unit carries its title: a call in the middle of an
                # activity splits it, and each continuation repeated the title, shown empty when
                # its items were all off (fix/20261210-fhir-repeated-section-titles.md). A page
                # keeps its title.
                titled = paged or counters[unit["linkId"]] == 1
                section = {
                    "linkId": fresh_link_id(f"{unit['linkId']}{self.SECTION_SEPARATOR}{counters[unit['linkId']]}"),
                    "text": (unit.get("text") or "") if titled else "",
                    "type": FHIR_TYPE_GROUP,
                }
                if titled and unit.get("_text"):
                    section["_text"] = copy.deepcopy(unit["_text"])
                self._unit_sections.setdefault((segment, unit["linkId"]), []).append(section)
                if unit.get("activity"):
                    # a page group of an activity: shown only with its activity
                    section["extension"] = [build_enable_when_expression(self._activity_item_true(unit["activity"]))]
            else:
                state["default"] += 1
                section = {
                    "linkId": fresh_link_id(f"{segment}{self.SECTION_SEPARATOR}d{state['default']}"),
                    "text": "",
                    "type": FHIR_TYPE_GROUP,
                }
            if paged:
                section.setdefault("extension", []).append(build_page_item_control_extension())
            section["item"] = []
            top.append(section)
            return section

        def place(item: dict, node) -> None:
            groups = [g for g in self._node_groups(node) if g.as_group]
            # innermost unit: a page group (paged) or a block call group (not paged) of the
            # innermost activity, else an activity unit
            unit, inner = None, groups
            unit_groups = [g for g in groups if (g.page if paged else g.call)]
            if unit_groups:
                group = unit_groups[0]
                inner = groups[:groups.index(group)]
                link_id = get_export_name(group)
                owner = activities[-1]["linkId"] if activities else None
                unit = {"key": id(group), "linkId": link_id, "activity": owner, "group": group}
                self._group_units[(segment, link_id)] = group
            else:
                for act in reversed(activities):
                    if act["unit"]:
                        unit = act
                        break
            key = unit["key"] if unit else None
            if state["section"] is None or state["unit"] != key:
                if unit is not None and unit.get("group") is not None and "text" not in unit:
                    group_text(unit, unit["group"])
                state["section"] = open_section(unit)
                state["unit"] = key
                state["subgroup"] = None
            # an activity that is not a unit here: its items carry its gate
            own = activities[-1] if activities else None
            if own is not None and own is not unit and not (unit and unit.get("activity") == own["linkId"]):
                self._absorbed.setdefault(segment, []).append((item, own["linkId"]))
            # a group of questions that is not a unit: a sub-heading inside the section
            sub = next((g for g in inner if not (g.page if paged else g.call)), None) if inner else None
            if sub is None:
                state["subgroup"] = None
                state["section"]["item"].append(item)
                return
            if state["subgroup"] is None or state["subgroup"][0] is not sub:
                sub_link_id = get_export_name(sub)
                subgroup = {"linkId": fresh_link_id(sub_link_id), "type": FHIR_TYPE_GROUP}
                group_text(subgroup, sub)
                subgroup["item"] = []
                # the group's own relevance is set on it by generate_relevance
                self._unit_sections.setdefault((segment, sub_link_id), []).append(subgroup)
                self._group_units[(segment, sub_link_id)] = sub
                state["section"]["item"].append(subgroup)
                state["subgroup"] = (sub, subgroup)
            state["subgroup"][1]["item"].append(item)

        def visit(children: List[dict]) -> None:
            for item in children:
                node = self._item_nodes.get(id(item))
                if self._is_activity_group_item(item, node):
                    nested = item.pop("item", None) or []
                    act = {
                        "key": item["linkId"],
                        "linkId": item["linkId"],
                        "text": item.get("text"),
                        "_text": item.get("_text"),
                        "unit": (not paged) or bool(getattr(getattr(node, "activity", None), "page", False)),
                    }
                    self._to_hidden_activity_item(item, node)
                    self._unit_links.setdefault(segment, set()).add(item["linkId"])
                    top.append(item)
                    activities.append(act)
                    visit(nested)
                    activities.pop()
                elif self._is_transparent_group(item, node):
                    visit(item.pop("item", None) or [])
                else:
                    place(item, node)

        visit(items)
        return top

    def _to_hidden_activity_item(self, item: dict, node) -> None:
        """Turn an activity group into the hidden boolean item holding its relevance."""
        item["type"] = "boolean"
        item["text"] = self._sanitize_hidden_item_text(node, item.get("text") or "")
        for key in ("_text", "repeats", "required"):
            item.pop(key, None)
        item["extension"] = [build_hidden_extension(), build_calculated_expression_fhirpath("true")]

    def _is_hidden_activity_item(self, segment: Optional[str], link_id: Optional[str]) -> bool:
        if not link_id:
            return False
        if segment is not None:
            return link_id in self._unit_links.get(segment, ())
        return any(link_id in links for links in self._unit_links.values())

    @staticmethod
    def _activity_item_true(link_id: str) -> str:
        """FHIRPath: the hidden activity item ``link_id`` (always a top-level item) is true."""
        return f"%resource.item.where(linkId='{link_id}').answer.where(value = true).exists()"

    def _gate_unit_sections(self, segment: str, link_id: str) -> None:
        """Gate every section of an activity on its hidden item."""
        gate = self._activity_item_true(link_id)
        for section in self._unit_sections.get((segment, link_id)) or []:
            set_item_extension(section, build_enable_when_expression(gate))

    def _gate_group_unit(self, group: TriccGroup, relevance) -> None:
        """AND the relevance of a page ``TriccGroup`` into the enableWhen of its sections."""
        try:
            link_id = get_export_name(group)
        except Exception:
            return
        for (segment, key), unit_group in self._group_units.items():
            if key != link_id or unit_group is not group:
                continue
            self._current_segment = segment
            try:
                expression = self.convert_expression_to_fhirpath(relevance)
            except NotImplementedError as exc:
                logger.warning("FHIRStrategy: no enableWhenExpression for page %s - %s", link_id, exc)
                continue
            finally:
                self._current_segment = None
            if not expression or expression == "true":
                continue
            for section in self._unit_sections.get((segment, link_id)) or []:
                current = self._extension_expression(section, SDC_EXT_ENABLE_WHEN_EXPR)
                combined = f"{current} and ({expression})" if current else expression
                set_item_extension(section, build_enable_when_expression(combined))

    def _apply_absorbed_gates(self) -> None:
        """Gate the items of an activity that is not a page on its hidden item (paged forms).

        Their own enableWhen is kept and ANDed with the gate; no relevance is copied.
        """
        for segment, entries in self._absorbed.items():
            for item, activity_link_id in entries:
                gate = self._activity_item_true(activity_link_id)
                current = self._extension_expression(item, SDC_EXT_ENABLE_WHEN_EXPR)
                if current and gate in current:
                    continue
                if current == "false":
                    continue
                set_item_extension(item, build_enable_when_expression(f"{gate} and ({current})" if current else gate))

    @staticmethod
    def _extension_expression(item: dict, url: str) -> Optional[str]:
        return next(
            (
                (ext.get("valueExpression") or {}).get("expression")
                for ext in item.get("extension") or []
                if ext.get("url") == url
            ),
            None,
        )

    def _enter_serialisation_context(self, node) -> None:
        """Record the Questionnaire / item an expression is being serialised for.

        ``GET_INHERITED_VALUE`` may only stay FHIRPath when one of its operands is
        an item of the *current* Questionnaire, so the operator handlers need to
        know which Questionnaire that is. ``node.segment`` is unreliable here
        (frequently unset), so the item's own Questionnaire is resolved the same
        way extraction does, through ``_segment_for_item``.
        """
        try:
            link_id = get_export_name(node)
        except Exception:
            link_id = None
        self._current_node_link_id = link_id
        self._current_segment = self._segment_for_item(node, link_id)

    def _leave_serialisation_context(self) -> None:
        self._current_segment = None
        self._current_node_link_id = None

    # ============================================================
    # DYNAMIC DISPLAY TEXT (${REF} injection)
    # See fix/20260831-fhir-dynamic-display-text.md
    # ============================================================
    def process_display_text(self, start_pages=None, pages=None, **kwargs) -> None:
        """Attach the ``cqf-expression`` that renders ``${REF}`` text live.

        Runs after every item exists so references resolve to nested
        ``%resource.item.where(linkId=…)`` paths rather than the ``repeat(item)``
        fallback.

        Args:
            start_pages: Unused; kept for pipeline-pass symmetry.
            pages: Unused; kept for pipeline-pass symmetry.
        """
        attached = 0
        for node, item, operation in self._pending_text_expressions:
            self._enter_serialisation_context(node)
            try:
                expression = self._display_text_fhirpath(item, operation)
            finally:
                self._leave_serialisation_context()
            if expression:
                set_item_text_expression(item, expression)
                attached += 1
        if attached:
            logger.info(
                "FHIRStrategy: attached %s dynamic display text expression(s)", attached
            )

    def _display_text_fhirpath(self, item: dict, operation) -> Optional[str]:
        """Build the FHIRPath string expression for one display-text tree.

        Args:
            item: Questionnaire item the text belongs to (for diagnostics).
            operation: ``CONCATENATE`` emitted from a ``TriccText`` at serialize time.

        Returns:
            FHIRPath expression returning a single string, or ``None`` when the
            text cannot be rendered dynamically (the static fallback then stands).
        """
        if isinstance(operation, TriccText):
            operation = message_to_concatenate_operation(operation)
            if operation is None:
                return None
        link_id = item.get("linkId")
        repeating = sorted(
            {lid for lid in self._text_reference_link_ids(operation) if self._link_id_repeats(lid)}
        )
        if repeating:
            # The renderer takes singleOrNull() of the result; a repeating answer
            # (select_multiple) can yield several values and would render nothing.
            logger.warning(
                "FHIRStrategy: display text of '%s' references repeating item(s) %s; "
                "keeping static text only",
                link_id,
                ", ".join(repeating),
            )
            return None
        self._in_display_text = True
        try:
            expression = self.convert_expression_to_fhirpath(operation)
        except NotImplementedError as exc:
            logger.error(
                "FHIRStrategy: display text of '%s' is not expressible in FHIRPath (%s); "
                "keeping static text only",
                link_id,
                exc,
            )
            return None
        finally:
            self._in_display_text = False
        expression = (expression or "").strip()
        return expression or None

    def _text_reference_link_ids(self, operation) -> List[str]:
        """Every Questionnaire ``linkId`` a display-text operation reads."""
        if isinstance(operation, TriccText):
            operation = message_to_concatenate_operation(operation)
            if operation is None:
                return []
        link_ids: List[str] = []
        for r in getattr(operation, "reference", None) or []:
            if isinstance(r, list):
                for sub in r:
                    link_ids.extend(self._text_reference_link_ids(sub))
            elif isinstance(r, TriccOperation):
                link_ids.extend(self._text_reference_link_ids(r))
            else:
                link_id = self._operand_link_id(r)
                if link_id:
                    link_ids.append(link_id)
        return link_ids

    @staticmethod
    def _operand_link_id(operand) -> Optional[str]:
        """Questionnaire ``linkId`` for a reference operand, or ``None`` for literals."""
        if isinstance(operand, TriccReference):
            target = operand.value
        elif isinstance(operand, (TriccStatic, TriccNodeSelectOption)):
            return None
        elif issubclass(operand.__class__, TriccNodeBaseModel):
            target = operand
        else:
            return None
        try:
            return str(get_export_name(target))
        except Exception:
            return None

    def generate_relevance(
        self, node, processed_nodes=None, stashed_nodes=None, process=None, warn=False, **kwargs
    ):
        """Attach enableWhenExpression / option toggles (or hide the item)."""
        if isinstance(node, TriccGroup):
            # a page group: its sections; a group that is not a page has no relevance item
            relevance = getattr(node, "relevance", None)
            if self._is_effective_relevance(relevance):
                self._gate_group_unit(node, relevance)
            return True
        self._attach_option_toggles(node)

        self._compose_activity_group_relevance(node, processed_nodes, process)
        relevance = self._effective_relevance(node)
        gate = self._end_gate(node)
        if gate is not None:
            relevance = and_join([gate, relevance]) if self._is_effective_relevance(relevance) else gate
        if is_display_skip_widget(node):
            base = relevance if self._is_effective_relevance(relevance) else TriccStatic(True)
            relevance = serialize_display_relevance(node, processed_nodes, base)
        if not self._is_effective_relevance(relevance):
            return True

        self._enter_serialisation_context(node)
        segment = self._current_segment
        link_id = self._current_node_link_id
        q = self.questionnaires.get(segment) if segment else None
        if not q:
            self._leave_serialisation_context()
            return True
        try:
            fhirpath_expr = self.convert_expression_to_fhirpath(relevance)
        except NotImplementedError as exc:
            # e.g. an inherited value whose versions all live in another process:
            # enableWhenExpression is FHIRPath-only, so there is nothing to emit.
            # Fail open (item shown) rather than aborting the whole export.
            logger.warning(
                "FHIRStrategy: no enableWhenExpression for %s - %s",
                link_id or get_export_name(node),
                exc,
            )
            return True
        finally:
            self._leave_serialisation_context()

        item = self._find_item_by_link_id(q.get("item", []), link_id)
        if item is not None and self._is_hidden_activity_item(segment, link_id):
            # the activity relevance, computed once; its sections are gated on it
            set_item_extension(item, build_calculated_expression_fhirpath(fhirpath_expr))
            if fhirpath_expr != 'true':
                self._gate_unit_sections(segment, link_id)
        elif item is not None:
            if fhirpath_expr == 'false':
                set_item_extension(item, build_hidden_extension())
            elif fhirpath_expr != 'true':
                set_item_extension(item, build_enable_when_expression(fhirpath_expr))
        return True

    @staticmethod
    def _is_activity_group_node(node) -> bool:
        """True for the start node of an activity instance (the activity's Questionnaire group)."""
        act = getattr(node, "activity", None)
        return (
            getattr(node, "tricc_type", None) == "activity_start"
            and act is not None
            and getattr(act, "root", None) is node
            and getattr(act, "base_instance", None) is not None
        )

    def _process_rank(self, process) -> int:
        """Order of a process in the intervention (``PROCESS_ORDER``, or its tricc.yaml ``processes:``
        number); a process neither in ``PROCESSES`` nor declared gets the next free slot after the known ones,
        the same everywhere in this export (``process_order``), in the order the Questionnaires were created
        (the process chain of the PlanDefinition)."""
        declared = getattr(getattr(self, "project", None), "process_numbers", None) or {}
        for name, number in declared.items():
            # tricc.yaml processes: numbered among the CPG processes (feature/20261224-dmn-dispatch.md §2.1)
            self._custom_process_orders.setdefault(name, number)
        if process not in PROCESS_ORDER and process not in self._custom_process_orders:
            for segment in self.questionnaires or {}:
                process_order(segment, self._custom_process_orders)
        return process_order(process, self._custom_process_orders)

    def _end_value(self, end) -> int:
        """Value of an End item when reached: the order of the process it sends to; an End
        without process (or ``pause``) sends after the last process
        (feature/20261210-fhir-session-cql-and-intervention-skip.md)."""
        target = getattr(end, "process", None)
        if target in (None, "", "pause"):
            return END_OF_INTERVENTION_ORDER
        return self._process_rank(target)

    def _warn_end_to_earlier_process(self, end) -> None:
        """An End sending to its own or an earlier process skips nothing: warn once."""
        warned = self._warned_ends
        source = get_process(end)
        if end.id in warned or source is None:
            return
        if self._end_value(end) <= self._process_rank(source):
            warned.add(end.id)
            logger.warning(
                "W_END_TO_EARLIER_PROCESS: End %s of process %s sends to %s: it skips nothing",
                get_export_name(end),
                source,
                getattr(end, "process", None),
            )

    def _end_nodes(self) -> List[TriccNodeEnd]:
        """Every End node of the project, once."""
        if self._ends is None:
            ends, seen = [], set()
            for page in (getattr(self.project, "pages", None) or {}).values():
                for node in (getattr(page, "nodes", None) or {}).values():
                    if isinstance(node, TriccNodeEnd) and node.id not in seen:
                        seen.add(node.id)
                        ends.append(node)
            self._ends = ends
        return self._ends

    def _end_link_ids(self) -> List[str]:
        """linkIds of the End items written in a Questionnaire of this export."""
        link_ids = []
        for end in self._end_nodes():
            try:
                link_id = get_export_name(end)
            except Exception:
                continue
            if link_id not in link_ids and self._find_item_anywhere(link_id) is not None:
                link_ids.append(link_id)
        return link_ids

    def _segment_position(self, segment) -> Optional[int]:
        """Index of the first exported item of a segment in its Questionnaire."""
        positions = [
            p[1] for p in (self._group_position(n) for n in (getattr(segment, "nodes", None) or {}).values()) if p
        ]
        return min(positions) if positions else None

    def _end_skip_expression(self, segment, relevance):
        """``relevance`` and "no End reached before this activity", the XLSForm group rule.

        An End reached in a form of process S, sending to process T (none or ``pause``: the
        end of the intervention), hides every activity of a process P with S <= P < T; in
        the End's own form only the activities after it. An End of an earlier form is read
        from the visit's responses (feature/20261209-fhir-session-values.md). The End's value
        is T's order, so the test is "End > P" (feature/20261210-fhir-session-cql-and-intervention-skip.md).
        """
        process = get_process(segment.root)
        rank = self._process_rank(process)
        position = self._segment_position(segment)
        terms = []
        for end in self._end_nodes():
            source = get_process(end)
            if self._process_rank(source) > rank:
                continue
            if self._end_value(end) <= rank:
                # never above this process order: it cannot skip this activity
                continue
            if source == process:
                end_segment = self._segment_activity(end)
                end_position = self._segment_position(end_segment) if end_segment is not None else None
                if position is None or end_position is None or end_position >= position:
                    continue
            # the End's value is the order of its target process, empty when not reached
            terms.append(
                TriccOperation(
                    TriccOperator.ISNOTTRUE, [TriccOperation(TriccOperator.MORE, [end, TriccStatic(rank)])]
                )
            )
        if not terms:
            return relevance
        if relevance is not None:
            terms.append(relevance)
        return terms[0] if len(terms) == 1 else and_join(terms)

    @staticmethod
    def _segment_activity(node):
        """The top-level activity (a segment of a Questionnaire) ``node`` is in."""
        act = getattr(node, "activity", None)
        seen = set()
        while act is not None and id(act) not in seen:
            if isinstance(getattr(act, "root", None), TriccNodeMainStart):
                break
            seen.add(id(act))
            act = getattr(act, "activity", None)
        return act

    def _end_gate(self, node):
        """"No End reached before this segment" for an item of a top-level activity.

        A called activity's group gets it in its relevance (``_compose_activity_group_relevance``)
        and gates its items; an End is never gated (feature/20261209-fhir-session-values.md).
        """
        own = getattr(node, "activity", None)
        if own is None or isinstance(node, (TriccNodeEnd, TriccNodeMainStart)):
            return None
        if not isinstance(getattr(own, "root", None), TriccNodeMainStart):
            return None
        return self._segment_end_gate(node)

    def _segment_end_gate(self, node):
        """"No End reached before" the segment ``node`` is in, or None."""
        segment = self._segment_activity(node)
        if segment is None:
            return None
        if id(segment) not in self._end_gates:
            self._end_gates[id(segment)] = self._end_skip_expression(segment, None)
        return self._end_gates[id(segment)]

    def _compose_activity_group_relevance(self, node, processed_nodes, process) -> None:
        """Apply the XLSForm group rule to an activity group: applicability, then
        "no earlier instance of this activity with the same repeat was shown".

        "Earlier" is the order of the groups in the Questionnaire, not the walk order (the
        relevance walk can reach a later call first). Only instances in the **same**
        Questionnaire count; one in another Questionnaire is not readable from FHIRPath
        (feature/20261117-activity-procedure-dedup.md §1a). The result is cached so
        ``_effective_relevance`` (and so any inlined copy of the group relevance) sees it.
        """
        if processed_nodes is None:
            return
        if not self._is_activity_group_node(node):
            return
        act = node.activity
        if id(act) in self._activity_group_relevance:
            return
        position = self._group_position(node)
        past_instances = []
        if position is not None:
            for past in act.base_instance.instances.values():
                root = getattr(past, "root", None)
                if past is act or root is None:
                    continue
                past_position = self._group_position(root)
                if past_position is not None and past_position[0] == position[0] and past_position[1] < position[1]:
                    past_instances.append(past)

        relevance = act.relevance if self._is_effective_relevance(act.relevance) else None
        relevance = get_applicability_expression(act, processed_nodes, process, relevance)
        relevance = get_prev_instance_skip_expression(
            act, processed_nodes, process, relevance, past_instances=past_instances
        )
        gate = self._segment_end_gate(node)
        if gate is not None:
            relevance = and_join([gate, relevance]) if relevance is not None else gate
        self._activity_group_relevance[id(act)] = relevance
        self._activity_groups.append(act)

    # ── Activity done → Procedure (feature/20261117-activity-procedure-dedup.md §1b) ──

    @staticmethod
    def _activity_repeat(act) -> int:
        """Repeat slot of an activity instance: the goto's, else the activity_start's."""
        if getattr(act, "repeat", None) is not None:
            return get_repeat(act)
        return get_repeat(getattr(act, "root", None))

    @staticmethod
    def _activity_code(act) -> Optional[str]:
        """Procedure code of an activity: the name of its base activity (start node first)."""
        base = getattr(act, "base_instance", None) or act
        return getattr(getattr(base, "root", None), "name", None) or getattr(base, "name", None)

    @staticmethod
    def _activity_done_link_id(code: str, repeat: int) -> str:
        suffix = "" if repeat == 1 else f"_Rr_{str(repeat).replace('-', 'n')}"
        return f"{code}{suffix}_done"

    def _activity_groups_by_base(self) -> Dict[int, List[Tuple[str, object]]]:
        """{id(base activity): [(Questionnaire key, instance), …]} for activities exported in
        more than one Questionnaire: only those need a cross-Questionnaire record."""
        by_base: Dict[int, List[Tuple[str, object]]] = {}
        for act in self._activity_groups:
            position = self._group_position(act.root)
            if position is not None:
                by_base.setdefault(id(act.base_instance), []).append((position[0], act))
        by_base = {key: entries for key, entries in by_base.items() if len({s for s, _ in entries}) > 1}
        # Two activities with one code would skip each other: record neither.
        bases_by_code: Dict[str, List[int]] = {}
        for key, entries in by_base.items():
            code = self._activity_code(entries[0][1])
            if code:
                bases_by_code.setdefault(code, []).append(key)
        for code, keys in bases_by_code.items():
            if len(keys) > 1:
                logger.error(
                    "FHIRStrategy: %s activities have the code '%s'; none of them is recorded as a "
                    "Procedure (they would skip each other)",
                    len(keys),
                    code,
                )
                for key in keys:
                    del by_base[key]
        return by_base

    def _add_activity_done_items(self) -> None:
        """Run an activity used by several Questionnaires once per encounter (§1b, §1c).

        In each Questionnaire, per activity code and repeat slot:

        - a hidden boolean ``<code>_done_prev`` item reads, at ``$populate``, whether a
          completed Procedure with that code and repeat is already in this encounter
          (``GetEncounterProcedureValue``); its negation is ANDed into the enableWhen of
          every group of that activity here.
        - a hidden boolean ``<code>_done`` item is true when one of those groups is shown
          (its whole enableWhen), and a ``procedure`` extraction rule writes the Procedure
          when it is true. A group skipped because it was already done writes nothing.
        """
        codesystems = getattr(self.project, "code_systems", None)
        for entries in self._activity_groups_by_base().values():
            slots: Dict[Tuple[str, int], List[object]] = {}
            for segment, act in entries:
                slots.setdefault((segment, self._activity_repeat(act)), []).append(act)
            for (segment, repeat), acts in slots.items():
                code = self._activity_code(acts[0])
                if not code:
                    logger.warning(
                        "FHIRStrategy: activity %s has no name; it is not recorded as a Procedure",
                        acts[0].get_name(),
                    )
                    continue
                link_id = self._activity_done_link_id(code, repeat)
                q = self.questionnaires[segment]
                if self._find_item_by_link_id(q.get("item", []), link_id) is not None:
                    continue
                not_done_before = None
                if any(other != segment and slot == repeat for other, slot in slots):
                    not_done_before = self._add_activity_done_before_item(segment, code, repeat, link_id)
                    for act in acts:
                        self._and_group_enable_when(segment, act.root, not_done_before)
                expression = self._activity_shown_fhirpath(acts)
                if expression is None:
                    continue
                if not_done_before:
                    expression = (
                        not_done_before if expression == "true" else f"({expression}) and {not_done_before}"
                    )
                q.setdefault("item", []).append({
                    "linkId": link_id,
                    "text": link_id,
                    "type": "boolean",
                    "extension": [
                        build_hidden_extension(),
                        build_calculated_expression_fhirpath(expression),
                    ],
                })
                label = getattr(getattr(acts[0], "root", None), "label", None)
                # Not in the project terminology: same default system as any other concept
                # (CodeSystems are written at load, so none is added here).
                self.extraction_rules.setdefault(segment, []).append(
                    build_procedure_extraction_rule(
                        link_id,
                        code,
                        label if isinstance(label, str) else code,
                        repeat,
                        codesystems=codesystems,
                        default_code_system=f"{self.base_url}/CodeSystem/tricc",
                    )
                )

    def _add_activity_done_before_item(self, segment: str, code: str, repeat: int, done_link_id: str) -> str:
        """Add the hidden ``<done>_prev`` populate item; return FHIRPath "not done before"."""
        link_id = f"{done_link_id}_prev"
        q = self.questionnaires[segment]
        item = {
            "linkId": link_id,
            "text": link_id,
            "type": "boolean",
            "extension": [build_hidden_extension()],
        }
        q.setdefault("item", []).append(item)
        safe_code = code.replace("'", "\\'")
        repeat_arg = "null" if repeat == 1 else str(repeat)
        self._attach_cql_initial_expression(
            segment,
            item,
            f"ActivityDone_{link_id}",
            f"Helper.GetEncounterProcedureValue('{safe_code}', {repeat_arg})",
            source_type="boolean",
        )
        return (
            f"(%resource.item.where(linkId='{link_id}').answer.where($this.exists()).value = true).not()"
        )

    def _and_group_enable_when(self, segment: str, root, term: str) -> None:
        """AND ``term`` into the enableWhenExpression of ``root``'s group in ``segment``."""
        link_id = get_export_name(root)
        group = self._find_item_by_link_id(self.questionnaires[segment].get("item", []), link_id)
        if group is None:
            return
        if self._is_hidden_activity_item(segment, link_id):
            current = next(
                (
                    (ext.get("valueExpression") or {}).get("expression")
                    for ext in group.get("extension") or []
                    if ext.get("url") == SDC_EXT_CALCULATED_EXPR
                ),
                None,
            )
            expression = term if current in (None, "true") else f"{current} and {term}"
            set_item_extension(group, build_calculated_expression_fhirpath(expression))
            self._gate_unit_sections(segment, link_id)
            return
        current = next(
            (
                (ext.get("valueExpression") or {}).get("expression")
                for ext in group.get("extension") or []
                if ext.get("url") == SDC_EXT_ENABLE_WHEN_EXPR
            ),
            None,
        )
        set_item_extension(
            group, build_enable_when_expression(f"{current} and {term}" if current else term)
        )

    def _activity_shown_fhirpath(self, acts) -> Optional[str]:
        """FHIRPath true when one of ``acts`` (same Questionnaire) is shown, or None when one
        group relevance cannot be written in FHIRPath (no record rather than a wrong one)."""
        terms = []
        for act in acts:
            relevance = self._activity_group_relevance.get(id(act))
            if not self._is_effective_relevance(relevance):
                return "true"
            self._enter_serialisation_context(act.root)
            try:
                terms.append(self.convert_expression_to_fhirpath(relevance))
            except NotImplementedError as exc:
                logger.warning(
                    "FHIRStrategy: activity %s is not recorded as a Procedure - %s", act.get_name(), exc
                )
                return None
            finally:
                self._leave_serialisation_context()
        if "true" in terms:
            return "true"
        return terms[0] if len(terms) == 1 else " or ".join(f"({t})" for t in terms)

    def _group_position(self, node) -> Optional[Tuple[str, int]]:
        """(Questionnaire key, depth-first index) of ``node``'s item, or None if not exported."""
        try:
            link_id = get_export_name(node)
        except Exception:
            return None
        for segment, q in (self.questionnaires or {}).items():
            index = 0
            stack = list(reversed(q.get("item") or []))
            while stack:
                item = stack.pop()
                if item.get("linkId") == link_id:
                    return segment, index
                index += 1
                stack.extend(reversed(item.get("item") or []))
        return None

    @staticmethod
    def _is_effective_relevance(rel) -> bool:
        if rel is None or rel is True or rel == "":
            return False
        if isinstance(rel, TriccStatic) and rel.value in (True, "true", ""):
            return False
        return isinstance(rel, (TriccOperation, TriccReference, TriccStatic, str)) or rel is False

    def _effective_relevance(self, node):
        """Relevance to emit on this Questionnaire item.

        Page / activity groups are authored as ``activity.relevance`` (XLSForm
        begin-group relevant). The activity_start node's own ``relevance`` is
        often ``true`` even when the page is gated (demo Page-2 = hungry OR bad_p).
        """
        tricc_type = getattr(node, "tricc_type", None)
        act = getattr(node, "activity", None)
        act_rel = getattr(act, "relevance", None) if act is not None else None
        if self._is_activity_group_node(node):
            act_rel = self._activity_group_relevance.get(id(act), act_rel)
        if (
            isinstance(tricc_type, str)
            and tricc_type in ("start", "activity_start", "page")
            and self._is_effective_relevance(act_rel)
        ):
            return act_rel
        node_rel = getattr(node, "relevance", None)
        if self._is_effective_relevance(node_rel):
            return node_rel
        return None

    # FHIR item types that carry no ``answer`` element, so a ``…answer…`` path
    # against them can only ever yield an empty collection.
    _NON_ANSWERABLE_FHIR_TYPES = frozenset({FHIR_TYPE_GROUP, FHIR_TYPE_DISPLAY})

    def _is_answerable_item(self, node) -> bool:
        """Return True if ``node`` is exported as an answerable Questionnaire item.

        Only answerable items have ``QuestionnaireResponse.item.answer``. Activity /
        segment / page containers and ``activity_start`` are ``group`` items, notes are
        ``display``, and routing nodes (``end``, ``goto``, ``link_in``/``link_out``,
        ``exclusive``) produce no item at all - emitting ``.answer`` for any of them gives
        an empty collection, which makes the whole expression evaluate false forever
        (``fix/20260828-answer-reference-on-non-answerable-node.md``).

        ``NODE_TYPE_TO_FHIR`` / ``SKIP_NODE_TYPES`` are the authority here rather than the
        class hierarchy, because they are the same tables ``generate_base`` emits items
        from - so this predicate cannot drift from what is actually in the Questionnaire.
        Hidden calculates (``bridge``, ``wait``, ``rhombus``, ``factor``, ``populate``)
        *are* answerable despite being routing-ish nodes.

        Args:
            node: A TRICC node or ``TriccGroup`` used as an expression operand.

        Returns:
            True if a ``…answer…`` FHIRPath may be emitted for ``node``.
        """
        tricc_type = getattr(node, "tricc_type", None)
        if tricc_type is None:
            return True
        if should_skip(tricc_type):
            return False
        if tricc_type in (TriccNodeType.activity_start, TriccNodeType.start):
            # an activity is a hidden boolean item holding its relevance (one-level sections)
            try:
                link_id = get_export_name(node)
            except Exception:
                link_id = None
            if self._is_hidden_activity_item(None, link_id):
                return True
        mapping = NODE_TYPE_TO_FHIR.get(tricc_type)
        if mapping is None:
            # Unmapped type: keep the historical answer idiom rather than guessing.
            return True
        return bool(mapping[0]) and mapping[0] not in self._NON_ANSWERABLE_FHIR_TYPES

    @staticmethod
    def _operand_label(node) -> str:
        """Best-effort human name for a node, for log messages only."""
        return str(getattr(node, "export_name", None) or getattr(node, "name", None) or node.__class__.__name__)

    def _fhirpath_inlined_relevance(self, node) -> str:
        """FHIRPath for a non-answerable operand: that node's own relevance, inlined.

        Branching on a container means "this container is relevant", so the operand is
        replaced by the very expression the container's own ``enableWhenExpression``
        carries - ``_effective_relevance`` + ``convert_expression_to_fhirpath`` are the
        same primitives ``generate_relevance`` uses, so the two texts match. The operand
        stays inside the referencing item's own relevance operation, so an item with
        conditions of its own ends up with ``own and (container relevance)``, while an item
        whose only condition is the container gets a verbatim copy.

        Args:
            node: The non-answerable node being referenced.

        Returns:
            Parenthesised FHIRPath, or ``'true'`` when the node is unconditionally
            relevant / its relevance cannot be expressed in FHIRPath. Never an empty
            ``.answer`` path.
        """
        relevance = self._effective_relevance(node)
        if relevance is None:
            return "true"

        node_key = id(node)
        if node_key in self._inlining_relevance:
            logger.warning(
                "FHIRStrategy: relevance cycle through '%s'; inlining 'true' instead of recursing",
                self._operand_label(node),
            )
            return "true"

        self._inlining_relevance.add(node_key)
        try:
            expression = self.convert_expression_to_fhirpath(relevance)
        except NotImplementedError as exc:
            # Same fail-open policy as generate_relevance: an inexpressible relevance
            # must not disable the referencing item for the life of the form.
            logger.warning(
                "FHIRStrategy: cannot inline relevance of '%s' (%s); using 'true'",
                self._operand_label(node),
                exc,
            )
            return "true"
        finally:
            self._inlining_relevance.discard(node_key)

        if not expression or expression == "true":
            return "true"
        return f"({expression})"

    def _reference_node_index(self) -> Dict[str, object]:
        """Lazy ``export_name`` -> node index over every activity, group and node.

        Used only to decide answerability of a ``TriccReference`` (a bare name), so a
        cached snapshot is enough: the graph no longer changes once ``process_base`` ran.
        """
        if self._reference_node_index_cache is not None:
            return self._reference_node_index_cache

        index: Dict[str, object] = {}

        def register(candidate) -> None:
            export_name = getattr(candidate, "export_name", None)
            if export_name and export_name not in index:
                index[export_name] = candidate

        activities = list((getattr(self.project, "pages", None) or {}).values())
        seen_activities = set()
        while activities:
            activity = activities.pop()
            if activity is None or id(activity) in seen_activities:
                continue
            seen_activities.add(id(activity))
            register(activity)
            for node in (getattr(activity, "nodes", None) or {}).values():
                register(node)
            for group in (getattr(activity, "groups", None) or {}).values():
                register(group)
            activities.extend((getattr(activity, "instances", None) or {}).values())

        self._reference_node_index_cache = index
        return index

    def _resolve_reference_node(self, ref):
        """Node behind a ``TriccReference`` name, or None when it cannot be resolved."""
        name = getattr(ref, "value", None)
        if not isinstance(name, str) or not name:
            return None
        return self._reference_node_index().get(name)

    def _answer_option_coding(self, opt) -> dict:
        """Return the valueCoding dict used on both answerOption and toggle slices."""
        label = self._display_value(opt)
        concept = lookup_codesystems_code(self.project.code_systems, opt.name)
        if concept:
            display = self._data_dictionary_text(concept.display, label) or plain_text(label)
            coding = {"code": concept.code, "display": display or concept.code}
            system = getattr(concept, "system", None)
            if system:
                coding["system"] = system
            return coding
        return {"code": opt.name, "display": plain_text(label) or opt.name}

    def _option_relevance_is_always_on(self, relevance) -> bool:
        if relevance is None or relevance is True:
            return True
        if isinstance(relevance, TriccStatic) and relevance.value in (True, "true"):
            return True
        return False

    def _attach_option_toggles(self, node) -> None:
        """Emit answerOptionsToggleExpression for options that have relevance.

        Select options are not Questionnaire items, so their relevance is attached
        to the parent choice item (SDC context is Questionnaire.item).
        """
        options = getattr(node, "options", None)
        if not options or self._is_yesno_boolean_select(node):
            return

        self._enter_serialisation_context(node)
        segment = self._current_segment
        link_id = self._current_node_link_id
        self._leave_serialisation_context()
        q = self.questionnaires.get(segment) if segment else None
        if not q:
            return
        item = self._find_item_by_link_id(q.get("item", []), link_id)
        if item is None:
            return

        grouped = {}
        order = []
        for opt in options.values():
            relevance = getattr(opt, "relevance", None)
            if self._option_relevance_is_always_on(relevance):
                continue
            self._enter_serialisation_context(node)
            try:
                fhirpath_expr = self.convert_expression_to_fhirpath(relevance)
            except NotImplementedError as exc:
                logger.debug(
                    "Skipping option toggle for %s on %s: %s",
                    getattr(opt, "name", None),
                    get_export_name(node),
                    exc,
                )
                continue
            finally:
                self._leave_serialisation_context()
            if fhirpath_expr == "true":
                continue
            if fhirpath_expr not in grouped:
                grouped[fhirpath_expr] = []
                order.append(fhirpath_expr)
            grouped[fhirpath_expr].append(self._answer_option_coding(opt))

        for fhirpath_expr in order:
            item.setdefault("extension", []).append(
                build_answer_options_toggle_expression(grouped[fhirpath_expr], fhirpath_expr)
            )

    @staticmethod
    def _find_item_by_link_id(items, link_id):
        """Recursively search a Questionnaire item list (including group children)
        for an item with the given linkId."""
        for item in items:
            if item.get("linkId") == link_id:
                return item
            child = FHIRStrategy._find_item_by_link_id(item.get("item", []), link_id)
            if child is not None:
                return child
        return None

    @staticmethod
    def _collect_calculate_references(expression):
        """Flatten a calculate node's expression_reference/reference into the leaf
        node/TriccReference objects it depends on (skips plain literals)."""
        if isinstance(expression, TriccOperation):
            return list(expression.get_references())
        if isinstance(expression, list):
            refs = []
            for e in expression:
                refs.extend(FHIRStrategy._collect_calculate_references(e))
            return refs
        if isinstance(expression, TriccReference):
            return [expression]
        if expression is not None and issubclass(expression.__class__, TriccNodeBaseModel):
            return [expression]
        return []

    def generate_calculate(
        self, node, processed_nodes=None, stashed_nodes=None, process=None, warn=False, **kwargs
    ):
        """Record the calculate node's value source and attach the matching SDC
        extension: calculatedExpression (FHIRPath) when it can be recomputed live
        from other items already in this Questionnaire, otherwise initialExpression
        (CQL, evaluated once at $populate) when it depends on data outside the form
        (e.g. observation history reachable only through the CQL Helper library)."""
        tricc_type = getattr(node, "tricc_type", None)
        if tricc_type not in CALCULATE_NODE_TYPES and not isinstance(node, TriccNodePopulate):
            # Not a value-producing calculate node (e.g. a group/navigation node
            # such as activity_start/activity_end/link_out) — nothing to attach.
            return True

        carried = self._in_each_carried_segment(
            self.generate_calculate, node, processed_nodes, stashed_nodes, process, warn, **kwargs
        )
        if carried is not None:
            return carried

        link_id = get_export_name(node)
        calc_name = f"Calc_{link_id}"
        self._enter_serialisation_context(node)
        try:
            segment = self._current_segment
            q = self.questionnaires.get(segment) if segment else None
            if not q:
                return True

            if is_derived_populate(node) and node.expression is not None:
                # computed from the encounter reads, once at $populate: the populate layer
                # (feature/20261204-requires-derived-calculates.md)
                item = self._find_item_by_link_id(q.get("item", []), link_id)
                try:
                    cql_expr = self.convert_expression_to_cql(node.expression)
                except Exception as e:
                    logger.warning(f"derived populate {link_id}: no CQL for its expression ({e})")
                    return True
                if item is not None:
                    self._apply_calculate_item_type(item, node.expression)
                self._attach_cql_initial_expression(
                    segment, item, calc_name, cql_expr, source_type=self._cql_expression_type(node.expression)
                )
                return True
            if isinstance(node, TriccNodePopulate):
                multiple = self._populate_is_multiple(node)
                source_type = "string" if multiple else populate_value_type(node)
                if node.context in (ENCOUNTER_CONTEXT, HISTORY_CONTEXT):
                    self._populate_reads.setdefault(populate_source_concept(node), set()).add(link_id)
                item = self._find_item_by_link_id(q.get("item", []), link_id)
                cql_expr = resolve_populate_reference(node, qualified=False, multiple=multiple)
                if not is_retrieval_node(node) and "(" in cql_expr:
                    # the item names a Helper define, never a Helper function call
                    seeds_item = item is not None and item_allows_initial(item) and not item.get("answerOption")
                    cql_expr = self._typed_populate_read(
                        node, cql_expr, multiple, item.get("type") if seeds_item else None
                    )
                    name = self._helper_define(populate_define_name(node, multiple), cql_expr)
                    cql_expr, source_type = f'Helper."{name}"', None
                else:
                    cql_expr = "Helper." + cql_expr
                self._attach_cql_initial_expression(segment, item, calc_name, cql_expr, source_type=source_type)
                return True

            expression = getattr(node, "expression_reference", None) or getattr(node, "reference", None)
            if not expression:
                # Synthetic nodes (e.g. the "path" bridges GoTo/Rhombus branches are
                # rewired through, see inject_bridge_path) never get an
                # expression_reference/reference of their own. Derive their value the
                # same way xls_form/dhis2/openmrs already do via the shared visitor,
                # instead of silently skipping the calculatedExpression/initialExpression.
                if (
                    getattr(node, "expression", None) is None
                    and issubclass(node.__class__, TriccNodeCalculateBase)
                ):
                    processed = processed_nodes if processed_nodes is not None else kwargs.get("processed_nodes")
                    if (
                        processed is not None
                        and not warn
                        and not kwargs.get("warn", False)
                        and not is_ready_to_process(node, processed_nodes=processed)
                    ):
                        # This pass has not visited the node's prevs yet, so deriving
                        # now yields nothing (and used to be stored as a constant
                        # `true`). Report failure so the walkthrough stashes the node
                        # and returns to it later. `warn` marks the last attempt before
                        # stashed_node_func gives up — there we fall through and derive
                        # whatever is available
                        # (fix/20260821-output-pass-calculate-readiness.md).
                        return False
                    node.expression = get_node_expressions(
                        node, processed, process=process if process is not None else kwargs.get("process")
                    )
                expression = getattr(node, "expression", None)
            if not expression:
                return True
            if isinstance(node, TriccNodeEnd):
                return self._generate_end_value(node, q, segment, calc_name, expression)

            # calculatedExpression is FHIRPath-only; it can only reach values already
            # answered/computed in *this* Questionnaire (nested item.where(linkId=...)).
            # If at least one reference is captured here, prefer the live-recalculating
            # calculatedExpression; otherwise fall back to a one-time CQL initialExpression.
            references = self._collect_calculate_references(expression)
            captured_in_questionnaire = any(
                not isinstance(ref, TriccReference)
                and self._find_item_by_link_id(q.get("item", []), get_export_name(ref)) is not None
                for ref in references
            )

            if captured_in_questionnaire:
                try:
                    fhirpath_expr = self.convert_expression_to_fhirpath(expression)
                except NotImplementedError as e:
                    logger.debug(f"Falling back to CQL for {link_id}: {e}")
                    fhirpath_expr = None
            else:
                fhirpath_expr = None

            item = self._find_item_by_link_id(q.get("item", []), link_id)

            if fhirpath_expr:
                if item is not None:
                    self._apply_calculate_item_type(item, expression)
                    set_item_extension(item, build_calculated_expression_fhirpath(fhirpath_expr))
                return True

            # No in-form reference (or the expression isn't FHIRPath-representable):
            # compute once via CQL and expose it through initialExpression instead.
            try:
                cql_expr = self.convert_expression_to_cql(expression)
            except Exception as e:
                logger.warning(f"Could not convert calculate expression for {link_id}: {e!r}")
                return True

            if item is not None:
                self._apply_calculate_item_type(item, expression)
            self._attach_cql_initial_expression(
                segment, item, calc_name, cql_expr, source_type=self._cql_expression_type(expression)
            )

            return True
        finally:
            self._leave_serialisation_context()

    def _generate_end_value(self, node, q: dict, segment: str, calc_name: str, expression) -> bool:
        """An End item holds the order of the process it sends to when reached, nothing otherwise
        (feature/20261210-fhir-session-cql-and-intervention-skip.md).

        FHIRPath ``iif(<reached>, <order>)`` when the condition reads this form (or the visit's
        responses), a constant when it is always reached, else CQL
        ``if <reached> then <order> else null`` once at populate.
        """
        self._warn_end_to_earlier_process(node)
        order = self._end_value(node)
        item = self._find_item_by_link_id(q.get("item", []), get_export_name(node))
        if item is not None:
            item["type"] = FHIR_TYPE_INTEGER
        if isinstance(expression, TriccStatic):
            if expression.value in (True, 1, "true", "1") and item is not None:
                set_item_extension(item, build_calculated_expression_fhirpath(str(order)))
            return True
        references = self._collect_calculate_references(expression)
        captured = any(
            not isinstance(ref, TriccReference)
            and (
                self._find_item_by_link_id(q.get("item", []), get_export_name(ref)) is not None
                or self._is_session_value(ref)
            )
            for ref in references
        )
        if captured:
            try:
                condition = self.convert_expression_to_fhirpath(expression)
            except NotImplementedError as e:
                logger.debug(f"Falling back to CQL for End {get_export_name(node)}: {e}")
            else:
                if item is not None:
                    set_item_extension(item, build_calculated_expression_fhirpath(f"iif({condition}, {order})"))
                return True
        try:
            condition = self.convert_expression_to_cql(expression)
        except Exception as e:
            logger.warning(f"Could not convert the condition of End {get_export_name(node)}: {e!r}")
            return True
        self._attach_cql_initial_expression(
            segment, item, calc_name, f"if {condition} then {order} else null", source_type="integer"
        )
        return True

    def _attach_cql_initial_expression(
        self,
        segment: str,
        item: Optional[dict],
        name: str,
        cql_expr: str,
        source_type: Optional[str] = None,
    ) -> bool:
        """Record define ``name`` and point ``item``'s CQL ``initialExpression`` at it.

        fhircore copies the result into ``item.initial`` unchanged, so the define is
        converted to the item's answer type (a mismatch makes the whole form fail to
        load). Items with ``answerOption`` get no CQL ``initialExpression``: ``initial``
        next to ``answerOption`` breaks que-11 and the SDK throws. The define is still
        recorded (unconverted) when not attached, so other defines can reference it.
        See fix/20260929-cql-initial-expression-on-device.md §4-5.

        Args:
            segment: Library / Questionnaire key.
            item: Questionnaire item receiving the expression (may be None).
            name: CQL define name (``Calc_*`` / ``Dedup_*``).
            cql_expr: CQL expression of the define.
            source_type: Known result type of ``cql_expr`` when it is not a Helper
                Observation-value accessor (see ``_cql_expression_type``).

        Returns:
            True when the ``initialExpression`` was attached.
        """
        attach = item is not None and item_allows_initial(item) and not item.get("answerOption")
        if not attach:
            if item is not None and item.get("answerOption"):
                logger.debug(
                    "FHIRStrategy: no CQL initialExpression on %s (answerOption forbids initial)",
                    item.get("linkId"),
                )
            self._record_cql_define(segment, name, cql_expr)
            return False
        expression = wrap_cql_for_item_type(cql_expr, item.get("type"), source_type=source_type)
        self._record_cql_define(segment, name, self._helper_read(expression))
        set_item_extension(item, build_initial_expression(name))
        return True

    def _helper_read(self, expression: str) -> str:
        """An item define calling Helper functions with arguments reads a generated Helper define
        instead (``Helper."@weight"``): the engine caches a define, not a function call
        (feature/20261125-requires-and-implied-retrievals.md §4). An expression that also reads
        this library's own defines stays as it is.
        """
        if not _HELPER_CALL_WITH_ARGUMENTS.search(expression) or not _only_helper_reads(expression):
            return expression
        body = re.sub(r"\bHelper\.", "", expression)
        literal = re.search(r"'((?:[^'\\]|\\.)*)'", body)
        name = self._helper_define("@" + (literal.group(1) if literal else "read"), body)
        return f'Helper."{name}"'

    def _cql_expression_type(self, expression) -> Optional[str]:
        """``boolean`` / ``integer`` / ``decimal`` / ``date`` when a TRICC expression's
        CQL result type is known, else None (treated as possibly text)."""
        literal = expression.value if isinstance(expression, TriccStatic) else expression
        if isinstance(literal, bool):
            return "boolean"
        if isinstance(literal, (int, float)):
            return "integer" if isinstance(literal, int) else "decimal"
        if self._expression_returns_boolean(expression):
            return "boolean"
        number_type = self._expression_fhir_number_type(expression)
        if number_type:
            return number_type
        operation = self._unwrap_operation(expression)
        if isinstance(operation, TriccOperation) and operation.operator in (
            TriccOperator.TODAY,
            TriccOperator.CAST_DATE,
        ):
            return "date"
        return None

    def _record_cql_define(self, segment: str, name: str, expression: str) -> None:
        """Store one CQL define, replacing any earlier definition of the same name.

        The output walkthrough visits a node more than once; appending on every visit
        produced duplicate ``define``s in a single library (38 copies of one name in the
        etat export), which is invalid CQL
        (fix/20260821-output-pass-calculate-readiness.md).
        """
        defines = self.cql_defines.setdefault(segment, [])
        statement = f"define {name}: {expression}"
        prefix = f"define {name}:"
        for index, existing in enumerate(defines):
            if existing.startswith(prefix):
                if existing != statement:
                    logger.debug(
                        "FHIRStrategy: redefining CQL define %s in %s", name, segment
                    )
                defines[index] = statement
                return
        defines.append(statement)

    def _node_segment(self, node) -> str:
        """Return the Questionnaire / process key for a node."""
        if getattr(self, "_segment_override", None):
            # a value carried over by requires, written in each segment that reads it
            return self._segment_override
        segment = getattr(node, "segment", None) or getattr(node, "process", None) or "main"
        try:
            proc = get_process(node)
            if proc:
                return proc
        except Exception:
            pass
        return segment

    def _segment_for_item(self, node, link_id: str) -> str:
        """Return the Questionnaire that already contains ``link_id``.

        Group nesting can place an item under a parent in ``main`` even when
        ``get_process(node)`` reports another cpg-common-process (e.g.
        ``registration``). Extraction must follow the Questionnaire, not the
        graph process, or prune-empty will drop the rules.
        """
        if getattr(self, "_segment_override", None):
            return self._segment_override
        if link_id:
            for process, q in (self.questionnaires or {}).items():
                if self._find_item_by_link_id(q.get("item", []), link_id) is not None:
                    return process
        return self._node_segment(node)

    # ── Values carried over by requires (feature/20261204-requires-derived-calculates.md) ──

    def _carried_segments(self, node) -> Optional[List[str]]:
        """The segments that read ``node``, a value ``requires`` hangs on the start page (an encounter
        read, a calculate computed again, a derived populate), or None for any other node.

        With several segments, the start page is in none of their Questionnaires: the value is written
        in each segment that reads it (a hidden item, and its define in that segment's library).
        """
        carried = getattr(self.project, "required_read_nodes", None) or []
        if all(node is not c for c in carried):
            return None
        if getattr(self, "_carried_segment_map", None) is None:
            self._carried_segment_map = self._compute_carried_segments(carried)
        return self._carried_segment_map.get(node.id) or None

    def _compute_carried_segments(self, carried) -> Dict[str, List[str]]:
        """``{carried node id: [segment, …]}`` from the names each segment's nodes read (their
        expressions and texts), then through what the carried values read in turn."""
        from tricc_oo.converters.requires import _text_names, _walked_pages
        from tricc_oo.converters.retrieval import _EXPRESSION_FIELDS

        carried_ids = {c.id for c in carried}
        by_name: Dict[str, List[Any]] = {}
        for c in carried:
            by_name.setdefault(c.name, []).append(c)

        def names(node) -> Set[str]:
            found: Set[str] = set()

            def walk(value):
                if isinstance(value, TriccOperation):
                    for ref in value.reference:
                        walk(ref)
                elif isinstance(value, TriccReference):
                    if isinstance(value.value, str):
                        found.add(value.value)
                elif isinstance(value, (list, tuple, set)) or type(value).__name__ == "OrderedSet":
                    for ref in value:
                        walk(ref)
                elif isinstance(value, TriccNodeBaseModel) and getattr(value, "name", None):
                    found.add(value.name)

            for field in _EXPRESSION_FIELDS:
                walk(getattr(node, field, None))
            for field in ("label", "hint", "help"):
                found.update(_text_names(getattr(node, field, None)))
            return found

        segments: Dict[str, Set[str]] = {}
        saved, self._segment_override = getattr(self, "_segment_override", None), None
        try:
            for page in _walked_pages(self.project):
                for node in (getattr(page, "nodes", None) or {}).values():
                    if node.id in carried_ids:
                        continue
                    read = [c for name in names(node) for c in by_name.get(name, [])]
                    if not read:
                        continue
                    segment = self._node_segment(node)
                    for c in read:
                        segments.setdefault(c.id, set()).add(segment)
        finally:
            self._segment_override = saved
        # a carried value read by another one is needed where that one is
        changed = True
        while changed:
            changed = False
            for c in carried:
                for name in names(c):
                    for dep in by_name.get(name, []):
                        if dep is c:
                            continue
                        missing = segments.get(c.id, set()) - segments.get(dep.id, set())
                        if missing:
                            segments.setdefault(dep.id, set()).update(missing)
                            changed = True
        return {key: sorted(value) for key, value in segments.items()}

    def _in_each_carried_segment(self, method, node, *args, **kwargs):
        """Run ``method`` for ``node`` once per segment that reads it, or None when ``node`` is not a
        carried value (the caller then runs as usual)."""
        if getattr(self, "_segment_override", None):
            return None
        segments = self._carried_segments(node)
        if not segments:
            return None
        result = True
        for segment in segments:
            self._segment_override = segment
            try:
                result = method(node, *args, **kwargs) is not False and result
            finally:
                self._segment_override = None
        return result

    def generate_export(
        self, node, processed_nodes=None, stashed_nodes=None, process=None, warn=False, **kwargs
    ):
        """Collect conceptType-driven extraction rules and attach dedup expressions."""
        from tricc_oo.converters.fhir.concept_mapper import resolve_concept_type

        if processed_nodes is None:
            processed_nodes = kwargs.get("processed_nodes")
        if processed_nodes is not None and node in processed_nodes:
            # Same node re-stashed on diamond / fan-in. generate_base already
            # skips; extract groups must stay unique too.
            # See fix/20260824-structuremap-duplicate-extract-groups.md.
            return True

        concept_type = resolve_concept_type(
            node, getattr(self.project, "code_systems", None)
        )
        fhir_resource, _, _ = get_fhir_resource(concept_type, getattr(node, "tricc_type", None))
        try:
            link_id = get_export_name(node)
        except Exception:
            link_id = getattr(node, "name", None) or ""

        if self._is_populate_derived(node):
            # recomputed where it is read, never recorded
            # (fix/20261209-fhir-populate-derived-not-recorded.md)
            return True
        rule = build_extraction_rule(
            node,
            codesystems=getattr(self.project, "code_systems", None),
            default_code_system=f"{self.base_url}/CodeSystem/tricc",
            carried=link_id in self._carried_link_ids,
        )
        if rule is not None:
            q_item = self._find_item_anywhere(rule.link_id)
            apply_questionnaire_item_to_rule(rule, q_item)
            segment = self._segment_for_item(node, rule.link_id)
            existing = self.extraction_rules.setdefault(segment, [])
            collected = {
                lid
                for prior in existing
                for lid in extraction_rule_link_ids(prior)
            }
            if rule.link_id in collected:
                return True
            prior = next((r for r in existing if r.group_name == rule.group_name), None)
            if prior is not None and extraction_rules_conflict(prior, rule):
                logger.warning(
                    "FHIRStrategy: extra extract source '%s' for group '%s' "
                    "(kept kind=%s type=%s; skipped kind=%s type=%s)",
                    rule.link_id,
                    rule.group_name,
                    prior.kind,
                    prior.item_type,
                    rule.kind,
                    rule.item_type,
                )
            existing.append(rule)
            # Dedup only on items that are actually extracted as Observation/Condition.
            # Notes/groups default to Observation in get_fhir_resource() and must not
            # receive initialExpression (SDC + openSRP $populate).
            if link_id:
                self._attach_dedup_initial_expression(node, fhir_resource, link_id)
        return True

    def _assemble_extraction_maps(self, version: str = "1.0.0") -> None:
        """Build one QuestionnaireResponse → Bundle StructureMap per process."""
        form_key = self.resolve_form_id()
        # Ordered union (graph discovery order): a set of strings follows the per-run
        # hash seed, which reordered the StructureMaps in the Composition between runs.
        processes = list(dict.fromkeys([*(self.questionnaires or {}), *(self.extraction_rules or {})]))
        for process in processes:
            rules = merge_extraction_rules(self.extraction_rules.get(process) or [])
            self.extraction_rules[process] = rules
            sm = build_extraction_structuremap(
                rules=rules,
                form_id=form_key,
                process=process,
                base_url=self.base_url,
                version=version,
            )
            self.extraction_maps[process] = sm
            self.fml_mappings[process] = sm.get("_fml") or ""

    def _attach_dedup_initial_expression(self, node, fhir_resource: str, link_id: str) -> None:
        """Auto-attach a dedup ``initialExpression`` for Observation/Condition-typed items.

        Pulls the same code from the current encounter (if already recorded by an
        earlier process in this visit) so the item pre-fills instead of re-asking the
        same question twice. Skipped when the item already has an author-authored
        populate/calculate `initialExpression`/`calculatedExpression` — that takes
        precedence. MedicationRequest/MedicationDispense are out of scope (no node
        type produces them yet — see
        feature/20260812-medication-request-dispense-node.md). See
        feature/20260812-intervention-order-and-dedup.md.
        """
        if fhir_resource not in ("Observation", "Condition"):
            return
        segment = self._segment_for_item(node, link_id)
        q = self.questionnaires.get(segment)
        if not q:
            return
        item = self._find_item_by_link_id(q.get("item", []), link_id)
        if item is None:
            return
        # SDC: initialExpression is illegal on group/display (openSRP ResourceMapper
        # throws IllegalStateException at $populate).
        if not item_allows_initial(item):
            return
        existing = item.get("extension") or []
        if any(e.get("url") in (SDC_EXT_INITIAL_EXPR, SDC_EXT_CALCULATED_EXPR) for e in existing):
            return  # author-authored populate/calculate already covers this item

        if fhir_resource == "Observation":
            # Repeat-aware: a repeat-slot-N item must dedup against slot N specifically,
            # not just any past Observation with this code (see get_observation_cql_accessor).
            cql_expr = get_observation_cql_accessor_for_node(node)
        else:
            code = (getattr(node, "name", None) or link_id).replace("'", "\\'")
            cql_expr = f"Helper.GetConditionValue('{code}')"

        self._attach_cql_initial_expression(
            segment,
            item,
            f"Dedup_{link_id}",
            cql_expr,
            source_type="boolean" if fhir_resource == "Condition" else None,
        )

    def _sanitize_questionnaires(self) -> None:
        """Strip SDC-illegal ``initial`` / ``initialExpression`` before write.

        Last-line defence: group and display items must never carry them, or
        openSRP FHIR Data Capture refuses to render the Questionnaire.
        Also collapse duplicate 0..1 SDC expression extensions (a second
        ``calculatedExpression`` crashes the openSRP renderer).
        """
        for segment, q in (self.questionnaires or {}).items():
            removed = strip_illegal_initials(q.get("item"))
            if removed:
                logger.warning(
                    "FHIRStrategy: stripped illegal initial/initialExpression from "
                    "%s group/display item(s) in Questionnaire '%s'",
                    removed,
                    segment,
                )
            dupes = dedupe_singleton_item_extensions(q.get("item"))
            if dupes:
                logger.warning(
                    "FHIRStrategy: collapsed %s duplicate SDC expression extension(s) "
                    "on Questionnaire '%s'",
                    dupes,
                    segment,
                )

    def _prune_unused_hidden_calculates(self) -> None:
        """Drop hidden calculate items this Questionnaire does not need.

        Needed means a remaining item here reads the ``linkId``, or *this*
        process extracts it. A CQL ``initialExpression`` alone is not enough
        (graph-routing calculates fall back to ``true``). Extraction keep is
        per Questionnaire. See fix/20260824-prune-unused-initial-calculates.md.
        """
        for segment, q in (self.questionnaires or {}).items():
            extract_here = {
                lid
                for rule in (self.extraction_rules or {}).get(segment, [])
                for lid in extraction_rule_link_ids(rule)
            }
            total = 0
            while True:
                referenced = self._collect_expression_link_ids(q.get("item"))
                keep_ids = referenced | extract_here | self._session_reads.get(segment, set())
                new_items, removed = self._filter_unused_hidden_calculates(q.get("item"), keep_ids)
                q["item"] = new_items
                total += removed
                if removed == 0:
                    break
            self._resync_segment_assets(segment, q)
            if total:
                logger.info(
                    "FHIRStrategy: pruned %s unused hidden calculate item(s) from Questionnaire '%s'",
                    total,
                    segment,
                )

    @staticmethod
    def _item_is_hidden(item: Optional[dict]) -> bool:
        if not item:
            return False
        return any(
            e.get("url") == SDC_EXT_HIDDEN and e.get("valueBoolean")
            for e in item.get("extension") or []
        )

    @staticmethod
    def _collect_expression_link_ids(items) -> set:
        """Return every ``linkId`` mentioned in SDC expressions on ``items``."""
        refs = set()
        for item in items or []:
            for ext in item.get("extension") or []:
                if ext.get("url") not in _ITEM_READER_EXPRESSION_URLS:
                    continue
                expr = (ext.get("valueExpression") or {}).get("expression") or ""
                refs.update(_LINK_ID_IN_EXPRESSION.findall(expr))
                for nested in ext.get("extension") or []:
                    nested_expr = (nested.get("valueExpression") or {}).get("expression") or ""
                    refs.update(_LINK_ID_IN_EXPRESSION.findall(nested_expr))
            # Dynamic display text reads items too — a calculate shown only inside
            # a note's text must not be pruned as unused.
            for ext in (item.get("_text") or {}).get("extension") or []:
                if ext.get("url") != CQF_EXT_TEXT_EXPRESSION:
                    continue
                expr = (ext.get("valueExpression") or {}).get("expression") or ""
                refs.update(_LINK_ID_IN_EXPRESSION.findall(expr))
            refs.update(FHIRStrategy._collect_expression_link_ids(item.get("item")))
        return refs

    @staticmethod
    def _collect_all_link_ids(items) -> set:
        """Every ``linkId`` still present on ``items`` (nested groups included)."""
        ids = set()
        for item in items or []:
            link_id = item.get("linkId")
            if link_id:
                ids.add(link_id)
            ids.update(FHIRStrategy._collect_all_link_ids(item.get("item")))
        return ids

    @staticmethod
    def _collect_initial_expression_names(items) -> set:
        """CQL define names referenced by remaining ``initialExpression``s."""
        names = set()
        for item in items or []:
            for ext in item.get("extension") or []:
                if ext.get("url") != SDC_EXT_INITIAL_EXPR:
                    continue
                expr = ((ext.get("valueExpression") or {}).get("expression") or "").strip()
                if expr:
                    names.add(expr)
            names.update(FHIRStrategy._collect_initial_expression_names(item.get("item")))
        return names

    def _warn_unpersisted_populate_concepts(self) -> None:
        """Warn when a populate node reads a concept no extraction rule here records.

        Such a node can only ever be empty unless another project records the concept —
        the silent case behind feature/20260929-cql-populate-wiring.md §7.
        """
        extracted = {
            rule.concept_code
            for rules in (self.extraction_rules or {}).values()
            for rule in rules
        }
        for concept, link_ids in sorted(self._populate_reads.items()):
            if concept not in extracted:
                logger.warning(
                    "FHIRStrategy: populate %s reads concept '%s', which no form of this project "
                    "records; it stays empty unless another project records it (set `source`?)",
                    ", ".join(sorted(link_ids)),
                    concept,
                )

    def _drop_undefined_cql_initial_expressions(self) -> None:
        """Remove CQL ``initialExpression``s naming no define of their form's library.

        fhircore evaluates all of a Questionnaire's CQL expressions in one call, and one
        unknown name fails the call — every other prefill in the form is lost with it.
        See fix/20260929-cql-initial-expression-on-device.md §7.
        """
        for segment, q in (self.questionnaires or {}).items():
            defined = {
                statement.split(":", 1)[0].replace("define", "", 1).strip()
                for statement in self.cql_defines.get(segment) or []
            }
            self._drop_undefined_in_items(segment, q.get("item"), defined)

    @classmethod
    def _drop_undefined_in_items(cls, segment: str, items, defined: set) -> None:
        for item in items or []:
            extensions = item.get("extension") or []
            kept = []
            for ext in extensions:
                value = ext.get("valueExpression") or {}
                if (
                    ext.get("url") == SDC_EXT_INITIAL_EXPR
                    and (value.get("language") or "").startswith("text/cql")
                    and (value.get("expression") or "").strip() not in defined
                ):
                    logger.warning(
                        "FHIRStrategy: %s: initialExpression '%s' on item '%s' has no define; removed",
                        segment,
                        value.get("expression"),
                        item.get("linkId"),
                    )
                    continue
                kept.append(ext)
            if len(kept) != len(extensions):
                if kept:
                    item["extension"] = kept
                else:
                    item.pop("extension", None)
            cls._drop_undefined_in_items(segment, item.get("item"), defined)

    def _drop_orphan_cql_defines(self, segment: str, items) -> None:
        """Drop ``Calc_*`` / ``Dedup_*`` defines no remaining item or kept define names.

        A define can read another node's ``Calc_*`` define (``_cql_node_reference``), so
        the kept set is closed over references between defines.
        """
        used = self._collect_initial_expression_names(items)
        defines = self.cql_defines.get(segment) or []
        if not defines:
            return
        bodies = {
            statement.split(":", 1)[0].replace("define", "", 1).strip(): statement.split(":", 1)[1]
            for statement in defines
        }
        pending = [name for name in bodies if name in used or not name.startswith(("Calc_", "Dedup_"))]
        while pending:
            body = bodies[pending.pop()]
            for name in bodies:
                if name not in used and re.search(rf"\b{re.escape(name)}\b", body):
                    used.add(name)
                    pending.append(name)
        kept = []
        for statement in defines:
            name = statement.split(":", 1)[0].replace("define", "", 1).strip()
            if name.startswith(("Calc_", "Dedup_")) and name not in used:
                continue
            kept.append(statement)
        self.cql_defines[segment] = kept

    @staticmethod
    def _filter_unused_hidden_calculates(items, keep_ids) -> Tuple[list, int]:
        """Remove droppable hidden calculates whose ``linkId`` is not in ``keep_ids``.

        Returns:
            (kept items, number removed at this level and below)
        """
        kept = []
        removed = 0
        for item in items or []:
            children = item.get("item")
            if children:
                new_children, child_removed = FHIRStrategy._filter_unused_hidden_calculates(
                    children, keep_ids
                )
                removed += child_removed
                if new_children:
                    item["item"] = new_children
                else:
                    item.pop("item", None)
            if FHIRStrategy._is_unused_hidden_calculate(item, keep_ids):
                removed += 1
                continue
            kept.append(item)
        return kept, removed

    @staticmethod
    def _is_unused_hidden_calculate(item: dict, keep_ids) -> bool:
        if item.get("type") not in _PRUNE_CALC_ITEM_TYPES:
            return False
        if not FHIRStrategy._item_is_hidden(item):
            return False
        link_id = item.get("linkId")
        if link_id in keep_ids:
            return False
        return True

    def _resync_segment_assets(self, segment: str, questionnaire: dict) -> None:
        """Re-point one segment's extraction rules / CQL defines at surviving items.

        Shared by every pass that removes items from a Questionnaire, so pruning
        passes cannot drift apart. A rule that names no surviving ``linkId`` is
        dropped; one that names some keeps only those.

        Args:
            segment: Process / Questionnaire key.
            questionnaire: The Questionnaire resource dict, already filtered.
        """
        surviving = self._collect_all_link_ids(questionnaire.get("item"))
        if segment in (self.extraction_rules or {}):
            kept = []
            for rule in self.extraction_rules[segment]:
                ids = [lid for lid in extraction_rule_link_ids(rule) if lid in surviving]
                if not ids:
                    continue
                if hasattr(rule, "link_ids"):
                    rule.link_ids = ids
                rule.link_id = ids[0]
                kept.append(rule)
            self.extraction_rules[segment] = kept
        self._drop_orphan_cql_defines(segment, questionnaire.get("item"))

    @staticmethod
    def _filter_empty_groups(items) -> Tuple[list, int]:
        """Drop ``group`` items left with no children, depth-first.

        Children are resolved before the parent is judged, so a group whose only
        content was itself empty groups goes too, transitively.

        Args:
            items: Questionnaire.item list (may be None).

        Returns:
            (kept items, number of groups removed at this level and below)
        """
        kept = []
        removed = 0
        for item in items or []:
            children = item.get("item")
            if children:
                new_children, child_removed = FHIRStrategy._filter_empty_groups(children)
                removed += child_removed
                if new_children:
                    item["item"] = new_children
                else:
                    item.pop("item", None)
            if item.get("type") == FHIR_TYPE_GROUP and not item.get("item"):
                removed += 1
                continue
            kept.append(item)
        return kept, removed

    def _prune_empty_groups(self) -> None:
        """Remove ``group`` items with no children from every Questionnaire.

        A FHIR SDC group is a container: it has no ``answer`` and nothing of its own to
        render, so a childless one is a dangling section header. Runs after
        ``_prune_unused_hidden_calculates`` (which is what empties groups) and before the
        StructureMap / CQL assembly, so those see the final tree. See
        ``fix/20260828-empty-group-pruning.md``.
        """
        for segment, q in (self.questionnaires or {}).items():
            new_items, removed = self._filter_empty_groups(q.get("item"))
            if not removed:
                continue
            q["item"] = new_items
            self._resync_segment_assets(segment, q)
            logger.info(
                "FHIRStrategy: pruned %s empty group item(s) from Questionnaire '%s'",
                removed,
                segment,
            )
            if not new_items:
                logger.warning(
                    "FHIRStrategy: Questionnaire '%s' has no items left after pruning empty groups",
                    segment,
                )

    def _hide_hidden_only_sections(self) -> None:
        """Mark hidden a top-level section left with hidden items only.

        Nothing in it is shown, so it must not be an empty screen of a paginated form; its
        calculations still run (hidden, not disabled). See
        ``feature/20261120-questionnaire-pages.md``.
        """
        for q in (self.questionnaires or {}).values():
            for item in q.get("item") or []:
                children = item.get("item") or []
                if (
                    item.get("type") == FHIR_TYPE_GROUP
                    and self.SECTION_SEPARATOR in item.get("linkId", "")
                    and children
                    and all(self._item_is_hidden(child) for child in children)
                ):
                    set_item_extension(item, build_hidden_extension())

    def export(self, start_pages, version):
        form_id = self.resolve_form_id(start_pages)
        base_path = os.path.join(self.output_path, form_id)
        if not os.path.exists(base_path):
            os.makedirs(base_path)

        # Export Questionnaires — readable filenames; REST id is JSON ``id`` (UUID)
        q_dir = os.path.join(base_path, "questionnaire")
        os.makedirs(q_dir, exist_ok=True)
        for segment, q in self.questionnaires.items():
            file_name = readable_resource_filename(
                q, prefix="Questionnaire", fallback=segment
            )
            path = os.path.join(q_dir, file_name)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(q, f, indent=2, ensure_ascii=False)

        # Export CQL source + Library JSON resources (Phase 2)
        lib_dir = os.path.join(base_path, "library")
        os.makedirs(lib_dir, exist_ok=True)
        for key, cql in self.cql_libraries.items():
            lib = self.libraries.get(key) if self.libraries else None
            stem = to_fhir_id(
                (lib or {}).get("name") or key if isinstance(lib, dict) else key
            )
            # .cql source (useful for debugging)
            cql_path = os.path.join(lib_dir, f"{stem}.cql")
            with open(cql_path, "w", encoding="utf-8") as f:
                f.write(cql)

            # Corresponding FHIR Library JSON (filename from name; id is UUID)
            if isinstance(lib, dict):
                lib_path = os.path.join(
                    lib_dir,
                    readable_resource_filename(lib, prefix="Library", fallback=stem),
                )
                with open(lib_path, "w", encoding="utf-8") as f:
                    json.dump(lib, f, indent=2, ensure_ascii=False)

        # Export extraction StructureMaps (JSON + companion FML)
        if self.extraction_maps:
            sm_dir = os.path.join(base_path, "structure-map")
            os.makedirs(sm_dir, exist_ok=True)
            for process, sm in self.extraction_maps.items():
                payload = {k: v for k, v in sm.items() if not k.startswith("_")}
                file_name = readable_resource_filename(
                    sm, prefix="StructureMap", fallback=f"{process}-extract"
                )
                path = os.path.join(sm_dir, file_name)
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(payload, f, indent=2, ensure_ascii=False)
                fml = sm.get("_fml")
                if fml:
                    map_stem = file_name[: -len(".json")] if file_name.endswith(".json") else file_name
                    with open(os.path.join(sm_dir, f"{map_stem}.map"), "w", encoding="utf-8") as f:
                        f.write(fml)

        logger.info(f"Exported FHIR resources to {base_path}")

    def get_tricc_operation_operand(self, r):
        if isinstance(r, TriccOperation):
            return self.get_tricc_operation_expression(r)
        elif isinstance(r, TriccNull):
            return "null"
        elif isinstance(r, TriccReference):
            if isinstance(r.value, str):
                return get_observation_cql_accessor(r.value, 1)
            return get_export_name(r.value)
        elif isinstance(r, TriccStatic):
            if isinstance(r.value, str):
                value = quoted_literal(r.value)
            else:
                value = str(r.value)
            if value == "True":
                return "true"
            elif value == "False":
                return "false"
            else:
                return value
        elif isinstance(r, bool):
            return 'true' if r else 'false'
        elif isinstance(r, str):
            return quoted_literal(r)
        elif isinstance(r, (int, float)):
            return str(r)
        elif isinstance(r, TriccNodeSelectOption):
            return quoted_literal(r.name)
        elif _read_populate(r):
            return self._populate_reference(r)
        elif issubclass(r.__class__, TriccNodeBaseModel):
            return self._cql_node_reference(r)
        else:
            raise NotImplementedError(f"This type of node {r.__class__} is not supported within an operation")

    def function_call_cql(self, operation) -> str:
        """A calculate function called from CQL: ``Helper."Name"(arguments)``; the function is
        written once in the Helper library (:meth:`function_cql_defines`)."""
        name = function_call_name(operation)
        args = [
            "null" if a is None else (
                self.get_tricc_operation_expression(a) if isinstance(a, TriccOperation)
                else self.get_tricc_operation_operand(a)
            )
            for a in function_call_arguments(operation)
        ]
        args = [a if isinstance(a, str) else str(self.get_tricc_operation_operand(a)) for a in args]
        if not hasattr(self, "_used_functions"):
            self._used_functions = set()
        self._used_functions.add(name)
        return f'Helper."{name}"({", ".join(args)})'

    def function_cql_defines(self) -> str:
        """``define function`` of each calculate function called from CQL, for the Helper.

        Raises:
            FunctionError: ``E_FUNCTION_NOT_EXPORTABLE``, a function without its CQL body.
        """
        from tricc_oo.converters.cql_library import FunctionError, function_signature

        blocks = []
        for name in sorted(getattr(self, "_used_functions", set())):
            signature = function_signature(self.project, name)
            if signature is None or not signature.body_text:
                raise FunctionError(
                    E_FUNCTION_NOT_EXPORTABLE, f"function {name!r}: {type(self).__name__} has no CQL body to write"
                )
            params = ", ".join(f"{p.name} {_cql_type(p.type)}" for p in signature.call_params)
            blocks.append(
                f'define function "{signature.name}"({params}) returns {_cql_type(signature.return_type)}:\n'
                f"  {signature.body_text}\n"
            )
        return "\n".join(blocks)

    def retrieval_expression(self, retrieval) -> str:
        """CQL of a project retrieval's Helper define (``retrieval_cql_expression``)."""
        return retrieval_cql_expression(retrieval, type(self).__name__)

    def _populate_is_multiple(self, node) -> bool:
        """True when a populate node reads a select_multiple concept (§10)."""
        return populate_reads_multiple(node, self._select_multiple_concepts)

    def _populate_reference(self, node) -> str:
        """Qualified CQL accessor for a populate node (whole option list for a multi-select).

        A Helper function call becomes a generated Helper define (``Helper."@weight"``),
        evaluated once (feature/20261125-requires-and-implied-retrievals.md §4).
        """
        multiple = self._populate_is_multiple(node)
        expression = resolve_populate_reference(node, qualified=False, multiple=multiple)
        if is_retrieval_node(node) or "(" not in expression:
            return "Helper." + expression
        expression = self._typed_populate_read(node, expression, multiple)
        return f'Helper."{self._helper_define(populate_define_name(node, multiple), expression)}"'

    def _typed_populate_read(self, node, expression: str, multiple: bool, item_type: Optional[str] = None) -> str:
        """A populate read converted from ``Observation.value[x]`` to a system type.

        A raw ``Observation.value[x]`` is a FHIR choice: ``'a' in x``, ``x = true`` and
        ``Coalesce(<String>, x)`` do not translate, and one such define fails the Helper and
        every library including it (fix/20261207-cql-typed-populate-reads.md). The read is
        converted to ``item_type`` (the item it seeds), else to the type the logic compares it
        with: Boolean for a yes/no, String (the option code) for a select, the item's type
        otherwise. A select_multiple read is already a list of codes.
        """
        source_type = "string" if multiple else populate_value_type(node)
        if item_type:
            return wrap_cql_for_item_type(expression, item_type, qualified=False, source_type=source_type)
        if multiple or not is_observation_value_accessor(expression):
            return expression
        logic_type = populate_logic_type(node) or self._cql_reference_item_type(node)
        return wrap_cql_for_item_type(expression, logic_type, qualified=False)

    #: How recent the trigger of a Create task node must be when the PlanDefinition is applied
    CREATE_TASK_TRIGGER_WINDOW = "1 day"

    def intervention_subject(self) -> str:
        """The FHIR resource type the intervention is about (``tricc.yaml`` ``subject``), Patient
        by default (feature/20261208-intervention-subject.md)."""
        config = getattr(getattr(self, "project", None), "config", None)
        return getattr(config, "subject", None) or "Patient"

    @staticmethod
    def create_task_define(target: str) -> str:
        """Name of the Helper define that is true when a Create task node for ``target`` fired."""
        return f"task.{target}"

    def _register_create_task(self, node) -> None:
        """Record a Create task node reached by the walk, and the Helper define reading its
        trigger: the calculate ``task.<target>`` recorded true within the last day (the
        PlanDefinition is applied after the form, outside its encounter)."""
        expression = getattr(node, "expression", None)
        if isinstance(expression, TriccStatic) and expression.value is False:
            return  # switched off where it is read (a block call's parameter)
        nodes = self.create_tasks.setdefault(node.intervention, [])
        if node not in nodes:
            nodes.append(node)
        code = node.name.replace("'", "\\'")
        self._helper_defines[self.create_task_define(node.intervention)] = (
            f"ValueAsBoolean(GetHistoryObservationValueSince('{code}', Now() - "
            f"{self.CREATE_TASK_TRIGGER_WINDOW}, 1, null)) is true"
        )

    def _helper_define(self, base: str, body: str) -> str:
        """Name of the generated Helper define holding ``body`` (``base``, ``base:2``… when
        ``base`` already holds another body)."""
        name, index = base, 1
        while name in self._helper_defines and self._helper_defines[name] != body:
            index += 1
            name = f"{base}:{index}"
        self._helper_defines[name] = body
        return name

    def _cql_node_reference(self, node) -> str:
        """CQL for a reference to another node's value — never its bare item name.

        A bare ``linkId`` is not a CQL identifier: one such define made the whole library
        fail to translate, blanking every ``initialExpression`` in the form. The node's own
        define is used when this library already has one; otherwise the value it recorded
        is read through the Helper, converted to the node's answer type so comparisons
        and arithmetic type-check (a select compares by code). See
        fix/20260929-cql-initial-expression-on-device.md §6.

        Args:
            node: Referenced TRICC node.

        Returns:
            CQL expression for the node's value.
        """
        from tricc_oo.converters.fhir.concept_mapper import resolve_concept_type

        calc_name = self._calc_define_name(node)
        if calc_name:
            return calc_name
        if self._is_populate_derived(node):
            # not recorded: computed again from the same populated data
            return f"({self.convert_expression_to_cql(self._value_expression(node))})"
        name = get_export_name(node)
        concept_type = resolve_concept_type(node, getattr(self.project, "code_systems", None))
        resource, _, _ = get_fhir_resource(concept_type, getattr(node, "tricc_type", None))
        if resource == "Condition":
            code = (getattr(node, "name", None) or name).replace("'", "\\'")
            return f"Helper.GetConditionValue('{code}')"
        session = self._earlier_session_form(name) if self._is_session_value(node) else None
        if session is not None:
            # read from the visit's response to that form, never recorded for this
            # (feature/20261210-fhir-session-cql-and-intervention-skip.md)
            session_segment, questionnaire_id = session
            self._session_reads.setdefault(session_segment, set()).add(name)
            self._session_cql_reads = True
            if self._is_select_multiple_node(node):
                return session_codes_cql([questionnaire_id], name)
            item_type = (self._find_item_anywhere(name) or {}).get("type") or get_fhir_item_type(
                getattr(node, "tricc_type", None)
            )
            return session_answer_cql([questionnaire_id], name, item_type)
        accessor = get_observation_cql_accessor_for_node(node)
        if self._is_select_multiple_node(node):
            # the option codes of the answer, like a select_multiple populate read
            codes = re.sub(r"^Helper\.GetObservationValue\(", "Helper.GetEncounterObservationCodes(", accessor)
            if codes != accessor:
                return codes
        return wrap_cql_for_item_type(accessor, self._cql_reference_item_type(node))

    def _is_select_multiple_node(self, node) -> bool:
        """True when ``node`` is a select_multiple question (its value is a list of codes)."""
        return getattr(node, "tricc_type", None) == TriccNodeType.select_multiple or (
            isinstance(node, TriccNodeSelect) and getattr(node, "name", None) in self._select_multiple_concepts
            and not isinstance(node, TriccNodeSelectOne)
        )

    def _selected_reads_codes(self, original_ref) -> Optional[str]:
        """How ``SELECTED`` tests an option on ``original_ref``: ``list`` (a select_multiple read
        as a list of codes), ``text`` (a history select_multiple, space-separated codes), or None
        (one code: a select_one)."""
        ref = self._value_source_reference(original_ref)
        if isinstance(ref, TriccReference):
            ref = ref.value
        if isinstance(ref, TriccNodePopulate):
            if not self._populate_is_multiple(ref):
                return None
            return "text" if ref.context == HISTORY_CONTEXT else "list"
        if ref is not None and issubclass(ref.__class__, TriccNodeBaseModel):
            return "list" if self._is_select_multiple_node(ref) else None
        return "list"

    def _calc_define_name(self, node) -> Optional[str]:
        """Name of the node's own ``Calc_`` define when this library already has it, else None."""
        calc_name = f"Calc_{get_export_name(node)}"
        segment = getattr(self, "_current_segment", None)
        if segment and any(
            statement.startswith(f"define {calc_name}:") for statement in self.cql_defines.get(segment, [])
        ):
            return calc_name
        return None

    def _cql_reference_item_type(self, node) -> str:
        """Answer type a referenced node's recorded value is read as in CQL."""
        if self._is_yesno_boolean_select(node):
            return "boolean"
        item = self._find_item_anywhere(get_export_name(node))
        item_type = (item or {}).get("type") or get_fhir_item_type(getattr(node, "tricc_type", None))
        if item_type in (None, "choice", "open-choice", "text"):
            # choice answers are compared with option codes, i.e. strings
            return "string"
        return item_type

    def convert_expression_to_cql(self, expression):
        if isinstance(expression, TriccOperation):
            return self.get_tricc_operation_expression(expression)
        else:
            return self.get_tricc_operation_operand(expression)

    def _assemble_cql_libraries(self):
        """Turn collected cql_defines into full CQL text + Library resources (Phase 2)."""
        if not self.cql_defines:
            return

        form_id = self.resolve_form_id()
        fhir_form = self.fhir_form_id
        # CQL names stay human-readable; FHIR Library.id is a UUID (REST / openSRP style)
        # Dict keys use logical names so export filenames stay readable.
        helper_cql_name = to_fhir_id(fhir_form, "Helper")
        helper_id = fhir_resource_id(form_id, "Library", "Helper")
        helper_key = "Helper"

        # Build helper library (once)
        helper_cql = CQL_HELPER_TEMPLATE.format(
            library_id=helper_cql_name,
            fhir_version=FHIR_VERSION,
            repeat_helpers=cql_helper_repeat_block(FHIR_VERSION),
            populate_helpers=cql_helper_populate_block(),
            value_helpers=cql_helper_value_block(),
            content_version=self.content_version,
        )
        retrievals = retrieval_cql_defines(iter_retrievals(self.project), type(self).__name__)
        if retrievals:
            helper_cql += "\n" + retrievals
        if self._helper_defines:
            helper_cql += "\n// ── Populate reads (feature/20261125-requires-and-implied-retrievals.md §4) ─────\n\n"
            helper_cql += "\n\n".join(f'define "{n}":\n  {b}' for n, b in sorted(self._helper_defines.items())) + "\n"
        functions = self.function_cql_defines()
        if functions:
            helper_cql += "\n" + functions
        end_link_ids = self._end_link_ids()
        if self._session_cql_reads or end_link_ids:
            orders = {process: self._process_rank(process) for process in (self.questionnaires or {})}
            helper_cql += "\n" + cql_helper_session_block(end_link_ids, orders)
        self.cql_libraries[helper_key] = helper_cql

        # Create FHIR Library resource for helper
        helper_resource = self._make_library_resource(
            helper_id, helper_cql, form_id, name=helper_cql_name
        )
        self.libraries[helper_key] = helper_resource

        # Build one child library per segment/process
        for segment, defines in self.cql_defines.items():
            cql_name = to_fhir_id(fhir_form, segment)
            lib_id = fhir_resource_id(form_id, "Library", segment)
            defines_block = "\n\n".join(defines)

            child_cql = CQL_CHILD_TEMPLATE.format(
                library_id=cql_name,
                fhir_version=FHIR_VERSION,
                helper_library_id=helper_cql_name,
            )
            child_cql += "\n\n" + defines_block + "\n"

            self.cql_libraries[segment] = child_cql

            # Create FHIR Library resource
            self.libraries[segment] = self._make_library_resource(
                lib_id, child_cql, form_id, name=cql_name, depends_on=[helper_resource["url"]]
            )

    def _set_questionnaire_extension(self, q: dict, extension: dict) -> None:
        """Set one Questionnaire-level extension, replacing any entry with the same URL."""
        existing = q.setdefault("extension", [])
        for ext in existing:
            if (ext or {}).get("url") == extension["url"]:
                ext.clear()
                ext.update(extension)
                return
        existing.append(extension)

    def _attach_target_structuremap_extensions(self) -> None:
        """Link each Questionnaire to the StructureMap that extracts its answers.

        ``ResourceMapper.extract`` resolves the map from this extension; a
        Questionnaire without it cannot be StructureMap-extracted at all, however
        complete the emitted ``.map`` is. Counterpart of
        ``_attach_cqf_library_extensions`` — the Questionnaire is the only place a
        client looks for either link.
        """
        for segment, q in (self.questionnaires or {}).items():
            sm = (self.extraction_maps or {}).get(segment)
            if not isinstance(sm, dict):
                continue
            url = sm.get("url")
            if not url:
                continue
            self._set_questionnaire_extension(q, target_structuremap_extension(url))
            logger.debug(f"FHIRStrategy: linked Questionnaire '{segment}' to StructureMap {url}")

    def _attach_cqf_library_extensions(self) -> None:
        """Link each Questionnaire to the Library holding its CQL ``define``s.

        Questionnaire expressions reference bare define names
        (``Calc_load_fever``), so a client has no way to find the Library they
        live in unless the Questionnaire says so. FHIR-Core reads exactly this
        extension before evaluating any CQL ``initialExpression``
        (``Questionnaire.cqfLibraryUrls()``); without it the expressions are
        silently ignored and the item opens blank.

        The per-segment (child) Library is the target, not the Helper — the child
        ``include``s the Helper, and only the child declares the defines.
        """
        for segment, q in (self.questionnaires or {}).items():
            library = (self.libraries or {}).get(segment)
            if not isinstance(library, dict):
                continue
            url = library.get("url")
            if not url:
                continue
            self._set_questionnaire_extension(
                q, {"url": CQF_LIBRARY_EXT, "valueCanonical": url}
            )
            logger.debug(f"FHIRStrategy: linked Questionnaire '{segment}' to Library {url}")

    def _make_library_resource(
        self,
        lib_id: str,
        cql_text: str,
        form_id: str,
        name: Optional[str] = None,
        depends_on: Optional[List[str]] = None,
    ) -> dict:
        """Create a FHIR Library resource with embedded CQL.

        The canonical ``url`` ends in the CQL library name, not the id: CQL engines
        (cqf-fhir-cr, on HAPI and on device) derive the library identifier from the last
        URL segment, so a UUID there leaves the library unresolvable. ``id`` stays the
        UUID used for REST addressing. See fix/20260929-cql-initial-expression-on-device.md.

        Args:
            lib_id: Server resource id (UUID preferred).
            cql_text: CQL source text.
            form_id: Human form id for titles.
            name: Optional human-readable ``name`` (CQL library token).
            depends_on: Canonical URLs of included libraries (``relatedArtifact``).

        Returns:
            Library resource dict.
        """
        import base64

        # lib_id is already a UUID from fhir_resource_id; do not re-sanitize hyphens away
        resource_id = lib_id if is_valid_fhir_id(lib_id) else to_fhir_id(lib_id)
        lib_name = name or to_fhir_id(lib_id)
        encoded = base64.b64encode(cql_text.encode("utf-8")).decode("ascii")

        library = {
            "resourceType": "Library",
            "id": resource_id,
            "url": f"{self.base_url}/Library/{lib_name}",
            "version": "1.0.0",
            "name": lib_name,
            "title": f"{form_id} - {lib_name} CQL Library",
            "status": "draft",
            "type": {
                "coding": [
                    {
                        "system": "http://terminology.hl7.org/CodeSystem/library-type",
                        "code": "logic-library",
                    }
                ]
            },
            # Supplied by fhircore from the Encounter in the launch context
            # (feature/20260929-cql-populate-wiring.md §3).
            "parameter": [
                {"name": "encounterid", "use": "in", "min": 0, "max": "1", "type": "string"}
            ],
            "content": [
                {
                    "contentType": "text/cql",
                    "data": encoded,
                }
            ],
        }
        if depends_on:
            library["relatedArtifact"] = [
                {"type": "depends-on", "resource": url} for url in depends_on
            ]
        return library

    def _fhirpath_table_argument(self, arg) -> str:
        """A ``DMN_CALL`` argument as a FHIRPath value (empty when not answered)."""
        expr = self.convert_expression_to_fhirpath(arg)
        return expr if isinstance(arg, TriccOperation) else self._wrap_operand_if_needed(expr, arg)

    def table_call_expression(self, operation) -> str:
        """A kept decision table call (``DMN_CALL``) in FHIRPath: inline when the table is small,
        else a lookup in the ``Parameters`` the Questionnaire contains
        (fix/20261209-fhir-decision-table-contained-lookup.md). CQL writes the inline expansion.

        Written inline, a growth chart is one ``iif`` per row and per lookup: 2 MB for a
        weight-for-length zscore, which the SDK scans and evaluates before the form shows.
        """
        from tricc_oo.converters.decision_table import conversion_source, resolve_table
        from tricc_oo.serializers.dmn_instance import valid_row_count

        table_id, policy, output = (r.value for r in operation.reference[1:4])
        table = resolve_table(table_id, getattr(self.project, "decision_tables", None) or {})
        limit = getattr(self.project, "decision_table_max_inline_rows", 10)
        if table is None or policy == "rule_order" or valid_row_count(table) <= limit:
            return self.convert_expression_to_fhirpath(operation.reference[0])
        arguments = []
        for column, arg in zip(table.inputs, operation.reference[4:]):
            raw = self._fhirpath_table_argument(arg)
            source = conversion_source(arg)
            if source is not arg:  # a unit conversion: empty when its question is
                raw = f"iif(({self._fhirpath_table_argument(source)}).empty(), {{}}, {raw})"
            number = f"({raw}).toDecimal()"
            if column.type == "integer":
                number = f"{number}.floor()"

            def boolean_test(value, arg=arg):
                return self.convert_expression_to_fhirpath(
                    TriccOperation(TriccOperator.EQUAL, [arg, TriccStatic(value=value)])
                )

            arguments.append((raw, number, boolean_test))
        self._contained_tables[table.id] = (table, policy)
        return self.table_lookup_expression(table, policy, output, arguments)

    def table_lookup_expression(self, table, policy, output, arguments) -> str:
        """The FHIRPath reading the table from the Questionnaire's contained ``Parameters``
        (``first`` / ``unique``: the first row that matches).

        Args:
            arguments: Per input ``(raw, number, boolean_test)`` as FHIRPath.
        """
        from tricc_oo.converters.fhir.decision_table_resource import contained_id
        from tricc_oo.serializers.dmn_instance import output_column, table_tests

        tests = table_tests(table, policy, arguments, self)
        rows = f"%questionnaire.contained.where(id='{contained_id(table.id)}').parameter"
        where = f".where({' and '.join(tests)})" if tests else ""
        return f"{rows}{where}.first().{self.table_item_column(output_column(table, output))}"

    # a row of the contained Parameters: column ``c`` is its part named ``c``
    def table_item_column(self, name: str) -> str:
        return f"part.where(name='{name}').value"

    def table_empty_test(self, raw: str) -> str:
        return f"({raw}).empty()"

    def table_not_empty_test(self, raw: str) -> str:
        return f"({raw}).exists()"

    def _attach_decision_table_resources(self) -> None:
        """Contain each looked-up table in the Questionnaires whose expressions read it."""
        from tricc_oo.converters.fhir.decision_table_resource import contained_id, contained_parameters

        for q in (self.questionnaires or {}).values():
            text = json.dumps(q.get("item") or [])
            for table, policy in self._contained_tables.values():
                resource_id = contained_id(table.id)
                if f"contained.where(id='{resource_id}')" not in text:
                    continue
                contained = q.setdefault("contained", [])
                if not any(c.get("id") == resource_id for c in contained):
                    contained.append(contained_parameters(table, policy))

    def convert_expression_to_fhirpath(self, expression):
        # For FHIRPath, similar to CQL but in FHIR context
        # For questionnaire, references to other questions
        if isinstance(expression, TriccOperation):
            return self.get_tricc_operation_expression_fhirpath(expression)
        else:
            return self.get_tricc_operation_operand_fhirpath(expression)

    def _wrap_operand_if_needed(self, r_expr, original_ref) -> str:
        """Wrap a single operand expression with .where($this.exists()).first()
        if the original reference is a Questionnaire answer collection.

        - TriccOperation references are *not* wrapped (the inner operation
          already handles its own scalar output).
        - List sub-references are wrapped element-by-element.
        - TriccReference / TriccNodeInputModel / TriccNodeBaseModel references
          produce answer collections and therefore need the wrapper.
        """
        if isinstance(original_ref, TriccOperation):
            # Inner operation already returns a scalar – do not double-wrap.
            return r_expr

        if isinstance(original_ref, list):
            # Each element in the list is an independent sub-reference.
            for o_r in original_ref:
                r_expr = self._wrap_operand_if_needed(r_expr, o_r)
            # Fallback: treat the whole list expression as a single item.
            return r_expr

        if self._should_wrap_first(original_ref):
            search = self.get_tricc_operation_operand_fhirpath(original_ref)
            replace = f"{search}.where($this.exists()){self._answer_value_suffix(original_ref)}"
            # Only occurrences not wrapped yet: a list can name the same reference twice
            # (display text injecting one value twice), and a second plain replace
            # turned `….value` into `….value.where($this.exists()).value`.
            return re.sub(re.escape(search) + _NOT_WRAPPED_YET, lambda _: replace, r_expr)

        return r_expr

    def get_tricc_operation_expression_fhirpath(self, operation):
        ref_expressions = []
        original_references = []
        if not hasattr(operation, "reference"):
            return self.get_tricc_operation_operand_fhirpath(operation)
        if operation.operator == TriccOperator.FUNCTION_CALL:
            # an argument is an item of this Questionnaire: the body, inline
            return inline_function_call(
                operation, self.get_tricc_operation_expression_fhirpath, type(self).__name__
            )
        if operation.operator == TriccOperator.DMN_CALL:
            return self.table_call_expression(operation)
        for r in operation.reference:
            if isinstance(r, list):
                r_expr = [
                    (
                        self.get_tricc_operation_expression_fhirpath(sr)
                        if isinstance(sr, TriccOperation)
                        else self.get_tricc_operation_operand_fhirpath(sr)
                    )
                    for sr in r
                ]
                original_references.append(r)
            elif isinstance(r, TriccOperation):
                r_expr = self.get_tricc_operation_expression_fhirpath(r)
                original_references.append(r)
            else:
                r_expr = self.get_tricc_operation_operand_fhirpath(r)
                original_references.append(r)
            if isinstance(r_expr, TriccReference):
                r_expr = self.get_tricc_operation_operand_fhirpath(r_expr)
            # ───────────────────────────────────────────────────────────────
            ref_expressions.append(r_expr)

        writer = self.operator_method(operation.operator, "inline")  # @implements(..., context="inline")
        if writer is not None:
            return writer(ref_expressions, original_references)
        # No FHIRPath writer: not supported in FHIRPath (the CQL writer's text is not FHIRPath,
        # DiagnosisList gave a bare `.answer`); the calculate falls back to CQL, a relevance gets
        # no enableWhenExpression (fix/20261210-fhir-diagnosis-list.md).
        raise NotImplementedError(f"'{operation.operator}' has no FHIRPath form")

    def get_tricc_operation_operand_fhirpath(self, r):
        if isinstance(r, TriccOperation):
            return self.get_tricc_operation_expression_fhirpath(r)
        elif isinstance(r, TriccNull):
            return "{}"
        elif isinstance(r, TriccReference):
            node = self._resolve_reference_node(r)
            if node is not None and not self._is_answerable_item(node):
                return self._fhirpath_inlined_relevance(node)
            return self._fhirpath_node_answer(node if node is not None else r.value)
        elif isinstance(r, TriccStatic):
            if isinstance(r.value, bool):
                return "true" if r.value else "false"
            if isinstance(r.value, (int, float, Decimal)):
                return format_fhirpath_decimal(r.value)
            if isinstance(r.value, str):
                return quoted_literal(r.value)
            return str(r.value)
        elif isinstance(r, bool):
            return "true" if r else "false"
        elif isinstance(r, str):
            return quoted_literal(r)
        elif isinstance(r, (int, float, Decimal)):
            return format_fhirpath_decimal(r)
        elif isinstance(r, TriccNodeSelectOption):
            if self._is_yesno_boolean_select(getattr(r, "select", None)):
                literal = self._yesno_option_boolean_literal(r)
                if literal is not None:
                    return literal
            return quoted_literal(r.name)
        elif isinstance(r, (TriccNodeBaseModel, TriccGroup)):
            # Containers and non-materialised routing nodes have no `answer`: branching on
            # them means "this container is relevant", so inline their relevance instead
            # (fix/20260828-answer-reference-on-non-answerable-node.md).
            if not self._is_answerable_item(r):
                return self._fhirpath_inlined_relevance(r)
            return self._fhirpath_node_answer(r)
        else:
            raise NotImplementedError(f"This type of node {r.__class__} is not supported within an operation")

    # FHIRPath operations, same as CQL for now
    @implements(TriccOperator.AND, context="inline")
    def tricc_operation_fhirpath_and(self, ref_expressions, original_references=None):
        return " and ".join(self.bracket_or_operands(ref_expressions))

    @implements(TriccOperator.OR, context="inline")
    def tricc_operation_fhirpath_or(self, ref_expressions, original_references=None):
        return " or ".join(ref_expressions)

    @implements(TriccOperator.NOT, context="inline")
    def tricc_operation_fhirpath_not(self, ref_expressions, original_references=None):
        # FHIRPath has no unary `not` operator. `not` is a 0-arg function; HAPI
        # rejects `not (expr)` with "The function \"not\" requires 0 parameters".
        return f"({ref_expressions[0]}).not()"

    @implements(TriccOperator.PLUS, context="inline")
    def tricc_operation_fhirpath_plus(self, ref_expressions, original_references=None):
        return " + ".join(self._fhirpath_numeric_parts(ref_expressions, original_references))

    @implements(TriccOperator.MINUS, context="inline")
    def tricc_operation_fhirpath_minus(self, ref_expressions, original_references=None):
        parts = self._fhirpath_numeric_parts(ref_expressions, original_references)
        if len(parts) > 1:
            return " - ".join(parts)
        return f"-{parts[0]}" if parts else ""

    @implements(TriccOperator.MORE, context="inline")
    def tricc_operation_fhirpath_more(self, ref_expressions, original_references=None):
        return self._fhirpath_numeric_compare(">", ref_expressions, original_references)

    @implements(TriccOperator.LESS, context="inline")
    def tricc_operation_fhirpath_less(self, ref_expressions, original_references=None):
        return self._fhirpath_numeric_compare("<", ref_expressions, original_references)

    # Operation methods for CQL
    @implements(TriccOperator.EQUAL)
    def tricc_operation_equal(self, ref_expressions, original_references=None):
        return self._cql_equality("=", ref_expressions, original_references)

    @implements(TriccOperator.NOTEQUAL)
    def tricc_operation_not_equal(self, ref_expressions, original_references=None):
        return self._cql_equality("!=", ref_expressions, original_references)

    def _cql_equality(self, operator: str, ref_expressions, original_references=None) -> str:
        """CQL ``=`` / ``!=``, yes/no-aware.

        A yes/no select is persisted as ``Observation.valueBoolean``, so the
        authored ``'yes'`` / ``'no'`` code has to become a boolean literal here
        too. Coded (CodeableConcept) equality is *not* rewritten — see §8 of
        fix/20260902-select-operand-coded-equality.md.
        """
        operands = self._boolean_item_operands(ref_expressions, original_references)
        return f"{operands[0]} {operator} {operands[1]}"

    @implements(TriccOperator.AND)
    def tricc_operation_and(self, ref_expressions, original_references=None):
        return " and ".join(self.bracket_or_operands(ref_expressions))

    @implements(TriccOperator.OR)
    def tricc_operation_or(self, ref_expressions, original_references=None):
        return " or ".join(ref_expressions)

    @implements(TriccOperator.NOT)
    def tricc_operation_not(self, ref_expressions, original_references=None):
        # CQL ``not`` binds tighter than a comparison: ``not a < 12`` is ``(not a) < 12``.
        return f"not ({ref_expressions[0]})"

    @implements(TriccOperator.PLUS)
    def tricc_operation_plus(self, ref_expressions, original_references=None):
        return " + ".join(bracket_arithmetic(ref_expressions, original_references))

    @implements(TriccOperator.MINUS)
    def tricc_operation_minus(self, ref_expressions, original_references=None):
        parts = bracket_arithmetic(ref_expressions, original_references)
        if len(parts) > 1:
            return " - ".join(parts)
        return f"-{parts[0]}"

    @implements(TriccOperator.MORE)
    def tricc_operation_more(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]} > {ref_expressions[1]}"

    @implements(TriccOperator.LESS)
    def tricc_operation_less(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]} < {ref_expressions[1]}"

    @implements(TriccOperator.MORE_OR_EQUAL)
    def tricc_operation_more_or_equal(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]} >= {ref_expressions[1]}"

    @implements(TriccOperator.LESS_OR_EQUAL)
    def tricc_operation_less_or_equal(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]} <= {ref_expressions[1]}"

    # ============================================================
    # HELPER: Flexible .first() for FHIRPath only (per operation level)
    # ============================================================
    def _should_wrap_first(self, original_ref) -> bool:
        """Return True if the original reference is known to produce a collection
        that needs .first() in FHIRPath."""
        if original_ref is None:
            return False
        if isinstance(original_ref, TriccReference):
            node = self._resolve_reference_node(original_ref)
            return node is None or self._is_answerable_item(node)
        if isinstance(original_ref, (TriccStatic, str, TriccOperation, TriccNodeSelectOption)):
            return False
        if isinstance(original_ref, (TriccNodeInputModel, TriccNodeBaseModel, TriccGroup)):
            # A non-answerable operand was emitted as an inlined relevance (a boolean
            # expression), not an answer collection: appending
            # `.where($this.exists()).value` to it would corrupt it.
            return self._is_answerable_item(original_ref)
        return False

    def _item_path_index_fingerprint(self):
        """Detect Questionnaire tree replacement so the path index is rebuilt."""
        return tuple(
            (segment, id(q), len(q.get("item") or []))
            for segment, q in (self.questionnaires or {}).items()
        )

    def _ensure_item_path_index(self) -> None:
        key = self._item_path_index_fingerprint()
        if self._item_path_index is not None and self._item_path_index_key == key:
            return
        index: Dict[str, Dict[str, List[str]]] = {}
        for segment, q in (self.questionnaires or {}).items():
            bucket: Dict[str, List[str]] = {}
            self._index_item_paths(q.get("item") or [], [], bucket)
            index[segment] = bucket
        self._item_path_index = index
        self._item_path_index_key = key

    @staticmethod
    def _index_item_paths(items, prefix: List[str], bucket: Dict[str, List[str]]) -> None:
        for item in items or []:
            lid = item.get("linkId")
            here = list(prefix)
            if lid:
                here = prefix + [lid]
                bucket[lid] = here
            nested = item.get("item")
            if nested:
                FHIRStrategy._index_item_paths(nested, here, bucket)

    def _item_path_for_link_id(self, link_id: str) -> Optional[List[str]]:
        """Root-to-item ``linkId`` path on the current Questionnaire, if known."""
        if not link_id:
            return None
        self._ensure_item_path_index()
        index = self._item_path_index or {}
        segment = getattr(self, "_current_segment", None)
        if segment and segment in index and link_id in index[segment]:
            return index[segment][link_id]
        for bucket in index.values():
            if link_id in bucket:
                return bucket[link_id]
        return None

    def _link_id_repeats(self, link_id: str) -> bool:
        """True when the Questionnaire item for ``link_id`` has ``repeats=true``.

        ``select_multiple`` is exported as repeating choice (Android FHIR
        rejects multiple answers on a non-repeating question). See
        fix/20260824-fhirpath-select-multiple-membership.md.
        """
        item = self._find_item_anywhere(link_id)
        return bool(item and item.get("repeats") is True)

    def _fhirpath_item(self, link_id: str) -> str:
        """QuestionnaireResponse item for ``link_id``.

        Nested ``item.where(linkId=…)`` when the item lives on a Questionnaire
        (cheap at OpenSRP eval time). ``repeat(item)`` only if the path is
        unknown. Repeating items (``select_multiple``) use a parent-scoped
        ``repeat(item)`` so sibling copies and nested wrappers are included.
        See fix/20260824-fhirpath-nested-item-path.md and
        fix/20260824-fhirpath-select-multiple-membership.md.
        """
        path = self._item_path_for_link_id(link_id)
        if not path:
            return f"%resource.repeat(item).where(linkId='{link_id}')"
        if self._link_id_repeats(link_id):
            if len(path) == 1:
                return f"%resource.repeat(item).where(linkId='{link_id}')"
            parent = "".join(f".item.where(linkId='{lid}')" for lid in path[:-1])
            return f"%resource{parent}.repeat(item).where(linkId='{link_id}')"
        return "%resource" + "".join(f".item.where(linkId='{lid}')" for lid in path)

    def _fhirpath_answer(self, link_id: str) -> str:
        """QuestionnaireResponse.answer collection for ``link_id``."""
        return f"{self._fhirpath_item(link_id)}.answer"

    def _fhirpath_node_answer(self, node) -> str:
        """Answer collection of ``node``: its item here, or the item carrying it from another form."""
        link_id = get_export_name(node)
        carry = self._encounter_carry_item(node, link_id)
        if carry is None:
            return self._fhirpath_answer(link_id)
        return f"%resource.item.where(linkId='{carry}').answer"

    @staticmethod
    def _value_expression(node):
        """The expression a calculate node's value comes from."""
        return (
            getattr(node, "expression_reference", None)
            or getattr(node, "reference", None)
            or getattr(node, "expression", None)
        )

    def _is_populate_derived(self, node, _seen: Optional[set] = None) -> bool:
        """True for a calculate computed only from populated data: the patient (``AgeInDays()``),
        populate nodes, retrievals, or other such calculates — no answer of the forms.

        Its value is generated, not collected: it is not recorded as an Observation, and a
        later form computes it again from the same data instead of reading it back
        (fix/20261209-fhir-populate-derived-not-recorded.md). Only plain calculates: a
        diagnosis or a Create task trigger is still recorded.
        """
        if getattr(node, "tricc_type", None) != TriccNodeType.calculate or isinstance(
            node, (TriccNodePopulate, TriccNodeCreateTask)
        ):
            return False
        node_id = getattr(node, "id", None)
        if node_id in self._populate_derived:
            return self._populate_derived[node_id]
        seen = _seen if _seen is not None else set()
        if node_id in seen:
            return False
        seen.add(node_id)
        expression = self._value_expression(node)
        if expression is None:
            return False
        references = self._collect_calculate_references(expression)
        derived = True
        for ref in references:
            value = ref.value if isinstance(ref, TriccReference) else ref
            if isinstance(value, str):
                derived = value.startswith("#")  # a retrieval
            elif isinstance(value, TriccNodePopulate):
                derived = True
            elif value is not None and issubclass(value.__class__, TriccNodeBaseModel):
                derived = self._is_populate_derived(value, seen)
            else:
                derived = False
            if not derived:
                break
        if derived and not references:
            # no reference: generated only when it reads stored data (a constant is left alone)
            derived = isinstance(expression, TriccOperation) and expression.get_stored_data()
        if _seen is None:
            self._populate_derived[node_id] = derived
        return derived

    def _encounter_carry_item(self, node, link_id: str) -> Optional[str]:
        """linkId of the hidden item carrying ``node``'s value from another Questionnaire.

        FHIRPath reaches only the form being filled (``%resource``): an item of another
        process's Questionnaire is always empty there. Its value was recorded in the current
        encounter, so a hidden item of this form reads it at ``$populate``, as a populate node
        does (CQL ``initialExpression`` on the encounter's Observations / Conditions), and the
        expression reads that item. Same type as the source item, so every operator reads it
        alike. None when the item is in this form, or in none.
        See fix/20261208-fhir-cross-questionnaire-reads.md.
        """
        segment = getattr(self, "_current_segment", None)
        q = (self.questionnaires or {}).get(segment) if segment else None
        if q is None or self._find_item_by_link_id(q.get("item", []), link_id) is not None:
            return None
        source = self._find_item_anywhere(link_id)
        if source is None or not item_allows_initial(source):
            return None
        carry_id = f"enc_{link_id}"
        if self._find_item_by_link_id(q.get("item", []), carry_id) is not None:
            return carry_id
        item = {
            "linkId": carry_id,
            "text": source.get("text") or link_id,
            "type": source["type"],
            "extension": [build_hidden_extension()],
        }
        if source.get("repeats"):
            item["repeats"] = True
        from tricc_oo.converters.fhir.concept_mapper import resolve_concept_type

        code = str(getattr(node, "save", None) or getattr(node, "name", None) or link_id)
        safe_code = code.replace("'", "\\'")
        concept_type = resolve_concept_type(node, getattr(self.project, "code_systems", None))
        resource, _, _ = get_fhir_resource(concept_type, getattr(node, "tricc_type", None))
        source_type = None
        derived = self._is_populate_derived(node)
        session_q = None if derived or isinstance(node, TriccNodePopulate) else self._earlier_session_form(link_id)
        if session_q is not None:
            session_segment, session_q = session_q
            # read from the visit's response to that form, never recorded for this
            # (feature/20261209-fhir-session-values.md)
            set_item_extension(item, build_initial_expression_fhirpath(session_answer_fhirpath(session_q, link_id)))
            self._session_reads.setdefault(session_segment, set()).add(link_id)
            self._session_carries.append((item, session_segment, link_id))
            self._declare_session_context(q)
            q.setdefault("item", []).append(item)
            return carry_id
        if derived:
            # computed from populated data, not recorded: compute it again here
            # (fix/20261209-fhir-populate-derived-not-recorded.md)
            expression = self._value_expression(node)
            cql = self.convert_expression_to_cql(expression)
            source_type = self._cql_expression_type(expression)
        elif isinstance(node, TriccNodePopulate):
            # the source form received it (not recorded): read it the same way here
            multiple = self._populate_is_multiple(node)
            cql = resolve_populate_reference(node, qualified=False, multiple=multiple)
            if is_retrieval_node(node) or "(" not in cql:
                cql = "Helper." + cql
            else:
                cql = self._typed_populate_read(node, cql, multiple, item_type=item["type"])
                cql = f'Helper."{self._helper_define(populate_define_name(node, multiple), cql)}"'
        elif resource == "Condition":
            cql, source_type = f"Helper.GetConditionValue('{safe_code}')", "boolean"
        elif item.get("repeats"):
            cql = f"Helper.GetEncounterObservationCodings('{safe_code}')"
        else:
            cql = get_observation_cql_accessor(code, get_repeat(node))
        self._attach_cql_initial_expression(segment, item, f"Calc_{carry_id}", cql, source_type=source_type)
        q.setdefault("item", []).append(item)
        if not derived:
            self._carried_link_ids.add(link_id)
        if not derived and not isinstance(node, TriccNodePopulate):  # a populate reports its own read
            self._populate_reads.setdefault(code, set()).add(carry_id)
        return carry_id

    @staticmethod
    def _sanitize_hidden_item_text(node, label) -> str:
        """Drop graph-routing labels from hidden items; keep author-facing copy."""
        text = "" if label is None else str(label)
        stripped = text.strip()
        if not stripped or stripped.lower().startswith(_INTERNAL_ITEM_LABEL_PREFIXES):
            return getattr(node, "name", None) or ""
        return text

    def _expression_returns_boolean(self, node_or_expression, _seen=None) -> bool:
        """True when a calculate node's value is a boolean operation.

        A conditional (``if`` / ``ifs`` / ``case``) is boolean when every value branch is
        (fix/20260929-cql-initial-expression-on-device.md §8).
        """
        expr = node_or_expression
        if not isinstance(expr, TriccOperation):
            expr = getattr(node_or_expression, "expression_reference", None) or getattr(
                node_or_expression, "expression", None
            )
        expr = self._unwrap_operation(expr) if isinstance(expr, TriccOperation) else expr
        if isinstance(expr, TriccOperation):
            if expr.operator in (TriccOperator.IF, TriccOperator.IFS, TriccOperator.CASE):
                return self._conditional_returns_boolean(expr, _seen)
            if expr.operator == TriccOperator.COALESCE:
                return self._coalesce_returns_boolean(expr, _seen)
            return self._operation_returns_boolean(expr)
        return False

    def _coalesce_returns_boolean(self, expr: TriccOperation, _seen=None) -> bool:
        """True when a COALESCE has a boolean operand and no known non-boolean one.

        ``Coalesce(<boolean rule>, <value recorded earlier>)`` keeps the earlier answer
        when the rule cannot be computed; that fallback (the node itself, a populate, a
        hidden text calculate) has no type of its own, so it does not decide.
        """
        operands = list(expr.reference or [])
        known = [self._operand_boolean_kind(operand, _seen) for operand in operands]
        return any(kind is True for kind in known) and not any(kind is False for kind in known)

    def _operand_boolean_kind(self, operand, _seen=None) -> Optional[bool]:
        """True: boolean. False: known to be another type. None: type unknown."""
        if self._operand_returns_boolean(operand, _seen):
            return True
        operand = self._unwrap_operation(operand)
        if isinstance(operand, TriccReference):  # subclasses TriccStatic: check it first
            return None
        if isinstance(operand, TriccStatic) or isinstance(operand, (str, int, float)):
            return False
        if isinstance(operand, TriccOperation):
            return False if operand.get_datatype() in ("number", "date", "list") else None
        if isinstance(operand, TriccNodeBaseModel) and not _read_populate(operand):
            item = self._find_item_anywhere(get_export_name(operand))
            item_type = (item or {}).get("type")
            return None if item_type in (None, "string", "text") else False
        return None

    def _conditional_returns_boolean(self, expr: TriccOperation, _seen=None) -> bool:
        """True when every then/else / CASE value of ``expr`` is boolean."""
        values = self._conditional_branch_values(expr)
        return bool(values) and all(self._operand_returns_boolean(v, _seen) for v in values)

    def _operand_returns_boolean(self, operand, _seen=None) -> bool:
        """Boolean literal, boolean operation, or reference to a boolean calculate."""
        if isinstance(operand, bool):
            return True
        if isinstance(operand, TriccStatic):
            return isinstance(operand.value, bool)
        if isinstance(operand, TriccOperation):
            return self._expression_returns_boolean(operand, _seen)
        if isinstance(operand, TriccNodeBaseModel) and not _read_populate(operand):
            seen = set(_seen or ())
            if id(operand) in seen:
                return False
            seen.add(id(operand))
            if self._is_yesno_boolean_select(operand):
                return True
            item = self._find_item_anywhere(get_export_name(operand))
            if item is not None and item.get("type") == "boolean":
                return True
            return self._expression_returns_boolean(operand, seen)
        return False

    def _unwrap_operation(self, expr):
        """Strip wrappers that forward one operand's value unchanged (for type checks).

        Parenthesis, and ``get_inherited_value`` with a single operand: a calculate's
        ``coalesce(get_inherited_value(<rule>), get_inherited_value(<itself>))`` has the
        type of ``<rule>``. A kept table call (``DMN_CALL``) has its inline expansion's type.
        """
        while (
            isinstance(expr, TriccOperation)
            and expr.reference
            and (
                expr.operator in (TriccOperator.PARENTHESIS, TriccOperator.DMN_CALL)
                or (expr.operator == TriccOperator.GET_INHERITED_VALUE and len(expr.reference) == 1)
            )
        ):
            expr = expr.reference[0]
        return expr

    def _expression_fhir_number_type(self, node_or_expression) -> Optional[str]:
        """``integer`` / ``decimal`` when the calculate expression is numeric, else None."""
        expr = node_or_expression
        if not isinstance(expr, TriccOperation):
            expr = getattr(node_or_expression, "expression_reference", None) or getattr(
                node_or_expression, "expression", None
            )
        expr = self._unwrap_operation(expr)
        if isinstance(expr, TriccOperation) and expr.operator == TriccOperator.COALESCE:
            return self._coalesce_fhir_number_type(expr)
        if isinstance(expr, TriccOperation) and expr.operator in (
            TriccOperator.CASE,
            TriccOperator.IFS,
            TriccOperator.IF,
        ):
            return self._conditional_fhir_number_type(expr)
        native_type = self._native_return_type(expr)
        if native_type in ("integer", "decimal"):
            return native_type
        if not isinstance(expr, TriccOperation) or expr.operator not in RETURNS_NUMBER:
            return None
        if expr.operator in _RETURNS_INTEGER:
            return "integer"
        return "decimal"

    def _operand_fhir_number_type(self, operand) -> Optional[str]:
        """Number type of one COALESCE / arithmetic operand, or None if unknown."""
        if isinstance(operand, TriccStatic):
            value = operand.value
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return None
            return "decimal" if isinstance(value, float) else "integer"
        if isinstance(operand, bool):
            return None
        if isinstance(operand, float):
            return "decimal"
        if isinstance(operand, int):
            return "integer"
        if isinstance(operand, TriccNodeInteger):
            return "integer"
        if isinstance(operand, TriccNodeDecimal):
            return "decimal"
        return self._expression_fhir_number_type(operand)

    def _coalesce_fhir_number_type(self, expr: TriccOperation) -> Optional[str]:
        """``integer`` / ``decimal`` when every COALESCE operand is numeric."""
        types = [self._operand_fhir_number_type(operand) for operand in expr.reference or []]
        if not types or any(t is None for t in types):
            return None
        return "integer" if all(t == "integer" for t in types) else "decimal"

    def _conditional_branch_values(self, expr: TriccOperation) -> list:
        """Then/else (or CASE value) operands, skipping conditions."""
        refs = list(expr.reference or [])
        if expr.operator == TriccOperator.IF:
            return refs[1:]
        if refs and isinstance(refs[0], list):
            values = []
            for item in refs:
                if isinstance(item, list) and len(item) >= 2:
                    values.append(item[1])
                else:
                    values.append(item)
            return values
        values = []
        for item in refs[1:]:
            if isinstance(item, list) and len(item) >= 2:
                values.append(item[1])
            else:
                values.append(item)
        return values

    def _conditional_fhir_number_type(self, expr: TriccOperation) -> Optional[str]:
        """``integer`` / ``decimal`` when every CASE / IFS / IF value branch is numeric."""
        types = [self._operand_fhir_number_type(operand) for operand in self._conditional_branch_values(expr)]
        if not types or any(t is None for t in types):
            return None
        return "integer" if all(t == "integer" for t in types) else "decimal"

    def _apply_calculate_item_type(self, item: Optional[dict], expression) -> None:
        """Coerce a default ``string`` calculate item to boolean / integer / decimal.

        A decision table list (``DMNList``) gives several answers: the item repeats. A kept table
        call (``DMN_CALL``) has the type of its inline expansion.
        """
        if isinstance(expression, TriccOperation) and expression.operator == TriccOperator.DMN_CALL:
            expression = expression.reference[0]
        if item and isinstance(expression, TriccOperation) and expression.operator == TriccOperator.LIST_IF:
            item["repeats"] = True
        if not item or item.get("type") != "string":
            return
        if self._expression_returns_boolean(expression):
            item["type"] = "boolean"
            return
        number_type = self._expression_fhir_number_type(expression)
        if number_type:
            item["type"] = number_type

    def _sync_session_carry_types(self) -> None:
        """Give each item read from %session the final type of its source item.

        The carry copies the source item when it is created, before the source calculate gets
        its type from its expression (``_apply_calculate_item_type``); the value is read as it
        was answered, so a string carry of a boolean answer broke the form (android-fhir checks
        the answer types). feature/20261209-fhir-session-values.md.
        """
        for item, segment, link_id in self._session_carries:
            q = (self.questionnaires or {}).get(segment)
            source = self._find_item_by_link_id(q.get("item", []), link_id) if q else None
            if source is None:
                continue
            item["type"] = source["type"]
            if source.get("repeats"):
                item["repeats"] = True
            else:
                item.pop("repeats", None)

    def _is_session_value(self, node) -> bool:
        """True for a value of an earlier form of the visit that is read from its response."""
        if not issubclass(node.__class__, TriccNodeBaseModel) or isinstance(node, TriccNodePopulate):
            return False
        if self._is_populate_derived(node):
            return False
        try:
            link_id = get_export_name(node)
        except Exception:
            return False
        return self._earlier_session_form(link_id) is not None

    def _earlier_session_form(self, link_id: str) -> Optional[Tuple[str, str]]:
        """(key, id) of the Questionnaire of an earlier process holding ``link_id``, else None.

        Its response is saved before the current form opens, so the value is read from the
        visit's responses (``%session``), feature/20261209-fhir-session-values.md.
        """
        current = getattr(self, "_current_segment", None)
        if current is None:
            return None
        for segment, q in (self.questionnaires or {}).items():
            if segment == current or self._find_item_by_link_id(q.get("item", []), link_id) is None:
                continue
            if self._process_rank(segment) < self._process_rank(current) and q.get("id"):
                return segment, q["id"]
            return None
        return None

    def _declare_session_context(self, q: dict) -> None:
        """Declare ``%session`` (the visit's responses) on a Questionnaire that reads it."""
        extensions = q.setdefault("extension", [])
        if any(
            e.get("url") == SDC_EXT_LAUNCH_CONTEXT
            and any(x.get("valueCoding", {}).get("code") == SESSION_LAUNCH_CONTEXT for x in e.get("extension", []))
            for e in extensions
        ):
            return
        extensions.append(
            build_launch_context_extension(
                SESSION_LAUNCH_CONTEXT, "Bundle", "The completed responses of this visit, most recent first"
            )
        )

    def _find_item_anywhere(self, link_id: str):
        """Search every Questionnaire for ``link_id`` (nested groups included)."""
        if not link_id:
            return None
        for q in (self.questionnaires or {}).values():
            item = self._find_item_by_link_id(q.get("item", []), link_id)
            if item is not None:
                return item
        return None

    # Operators that only forward another item's value. The operand they read keeps
    # its type (a select stays a select through GetRepeatedValue / inheritance), so
    # type detection has to look through them.
    # See fix/20260902-select-operand-coded-equality.md.
    _VALUE_FORWARDING_OPERATORS = frozenset(
        {
            TriccOperator.PARENTHESIS,
            TriccOperator.COALESCE,
            TriccOperator.GET_REPEATED_VALUE,
            TriccOperator.GET_INHERITED_VALUE,
            TriccOperator.GET_HISTORY_VALUE,
        }
    )

    def _value_source_reference(self, original_ref, depth: int = 0):
        """Item a value-forwarding operand ultimately reads.

        ``GetRepeatedValue('FUP')`` and the multi-version inheritance union carry
        the value of the select they read, so ``question = 'option'`` on them must
        get the choice treatment. Anything else is returned unchanged.

        Args:
            original_ref: Operand as collected by the expression walker.
            depth: Recursion guard for nested forwarding operations.

        Returns:
            The referenced node / TriccReference, or ``original_ref`` when the
            operand does not simply forward one item's value.
        """
        if not isinstance(original_ref, TriccOperation) or depth >= 4:
            return original_ref
        if original_ref.operator not in self._VALUE_FORWARDING_OPERATORS:
            return original_ref
        for ref in original_ref.reference or []:
            # Skip literal arguments (the repeat slot of GetRepeatedValue, …).
            if isinstance(ref, TriccStatic):
                continue
            resolved = self._value_source_reference(ref, depth + 1)
            if resolved is not None and not isinstance(resolved, TriccOperation):
                return resolved
        return original_ref

    def _code_literal_operand(self, expr, original_ref) -> Optional[str]:
        """The quoted option code ``expr`` stands for, or None when it is not one."""
        # A reference is never a literal.
        if isinstance(original_ref, TriccReference):
            return None
        if not isinstance(original_ref, (TriccStatic, str, TriccNodeSelectOption)):
            return None
        if not isinstance(expr, str) or not _CODE_LITERAL.fullmatch(expr.strip()):
            return None
        return expr.strip()

    @classmethod
    def _yesno_boolean_literal(cls, code_expr: str) -> Optional[str]:
        """Boolean literal for a yes/no option code (``'yes'`` → ``true``).

        A yes/no select is exported as a native boolean item, so the code the
        author compares it to has to become ``true`` / ``false``: comparing the
        boolean answer with the string ``'yes'`` is never true.

        Args:
            code_expr: Quoted code literal (``"'yes'"``).

        Returns:
            ``"true"``, ``"false"``, or None when the code is not a yes/no marker.
        """
        match = _CODE_LITERAL.fullmatch((code_expr or "").strip())
        if not match:
            return None
        marker = match.group("code").lower()
        if marker in cls._YESNO_TRUE_MARKERS:
            return "true"
        if marker in cls._YESNO_FALSE_MARKERS:
            return "false"
        return None

    def _boolean_item_operands(self, ref_expressions, original_references=None):
        """Operands with a yes/no code literal turned into a boolean literal.

        Returns ``ref_expressions`` unchanged unless one operand is a native
        boolean item and the other an authored yes/no code.
        """
        refs = list(original_references or [])
        if len(ref_expressions) != 2 or len(refs) != 2:
            return ref_expressions
        for item_idx, code_idx in ((0, 1), (1, 0)):
            code_expr = self._code_literal_operand(ref_expressions[code_idx], refs[code_idx])
            if code_expr is None or not self._is_boolean_item_reference(refs[item_idx]):
                continue
            literal = self._yesno_boolean_literal(code_expr)
            if literal is None:
                continue
            operands = list(ref_expressions)
            operands[code_idx] = literal
            return operands
        return ref_expressions

    def _coded_operand_pair(self, ref_expressions, original_references=None):
        """``(answer collection, code literal)`` of a coded equality, or None.

        Both orders are accepted (``question = 'code'`` and ``'code' = question``).
        The choice operand must still be an ``…answer`` collection: an operand
        already reduced to a code — ``COALESCE`` unions ``.value.code`` members
        and takes ``.first()`` — compares with a plain ``=`` and would be always
        false as ``.first().where($this.value.code = …)``.
        """
        refs = list(original_references or [])
        if len(ref_expressions) != 2 or len(refs) != 2:
            return None
        for item_idx, code_idx in ((0, 1), (1, 0)):
            code_expr = self._code_literal_operand(ref_expressions[code_idx], refs[code_idx])
            if code_expr is None:
                continue
            if not self._is_choice_reference(refs[item_idx]):
                continue
            item_expr = ref_expressions[item_idx]
            if not isinstance(item_expr, str) or not _ANSWER_COLLECTION.search(item_expr.strip()):
                continue
            return item_expr, code_expr
        return None

    def _is_boolean_item_reference(self, original_ref) -> bool:
        """True when ``original_ref`` is a native boolean Questionnaire item."""
        original_ref = self._value_source_reference(original_ref)
        if original_ref is None:
            return False
        if isinstance(original_ref, TriccNodeSelectYesNo):
            return True
        if isinstance(original_ref, TriccNodeSelect) and self._is_yesno_boolean_select(original_ref):
            return True
        link_id = None
        if isinstance(original_ref, TriccReference):
            try:
                link_id = get_export_name(original_ref.value)
            except Exception:
                link_id = str(original_ref.value)
        elif issubclass(getattr(original_ref, "__class__", object), TriccNodeBaseModel):
            try:
                link_id = get_export_name(original_ref)
            except Exception:
                link_id = getattr(original_ref, "name", None)
        item = self._find_item_anywhere(link_id) if link_id else None
        return bool(item and item.get("type") == "boolean")

    def _is_choice_reference(self, original_ref) -> bool:
        """True when ``original_ref`` is a choice / open-choice item (not yes/no boolean)."""
        original_ref = self._value_source_reference(original_ref)
        if original_ref is None or self._is_boolean_item_reference(original_ref):
            return False
        if isinstance(original_ref, TriccNodeSelect):
            return True
        link_id = None
        if isinstance(original_ref, TriccReference):
            try:
                link_id = get_export_name(original_ref.value)
            except Exception:
                link_id = str(original_ref.value)
        elif issubclass(getattr(original_ref, "__class__", object), TriccNodeBaseModel):
            try:
                link_id = get_export_name(original_ref)
            except Exception:
                link_id = getattr(original_ref, "name", None)
        item = self._find_item_anywhere(link_id) if link_id else None
        if item is not None:
            return item.get("type") in ("choice", "open-choice")
        # Unknown references stay on .value for scalar wrap; SELECTED/CONTAINS
        # still treat unresolved operands as coded membership (see those emitters).
        return False

    def _is_string_item_reference(self, original_ref) -> bool:
        """True when CONTAINS should stay a substring test rather than code membership."""
        if original_ref is None:
            return False
        tricc_type = getattr(original_ref, "tricc_type", None)
        if tricc_type == TriccNodeType.text:
            return True
        link_id = None
        if isinstance(original_ref, TriccReference):
            try:
                link_id = get_export_name(original_ref.value)
            except Exception:
                link_id = str(original_ref.value)
        elif issubclass(getattr(original_ref, "__class__", object), TriccNodeBaseModel):
            try:
                link_id = get_export_name(original_ref)
            except Exception:
                link_id = getattr(original_ref, "name", None)
        item = self._find_item_anywhere(link_id) if link_id else None
        return bool(item and item.get("type") in ("string", "text"))

    def _answer_value_suffix(self, original_ref) -> str:
        """FHIRPath suffix that reads the scalar answer value for ``original_ref``."""
        if self._is_choice_reference(original_ref):
            # Display text shows the option label; logic compares the code.
            # ``_answer_option_coding`` always fills ``display``.
            return ".value.display" if self._in_display_text else ".value.code"
        return ".value"

    def _choice_answer_collection(self, answer_expr: str) -> str:
        """Strip any ``.value[.Coding].code`` suffix so we have the ``…answer`` collection."""
        base = answer_expr or ""
        for suffix in (".valueCoding.code", ".value.code"):
            if base.endswith(suffix):
                return base[: -len(suffix)]
        return base

    def _choice_membership_expr(self, answer_expr: str, code_expr: str) -> str:
        """True when a choice answer includes ``code_expr``.

        HAPI FHIRPath on ``QuestionnaireResponse.item.answer`` exposes polymorphic
        ``value``, not ``valueCoding``. ``'code' in …answer.valueCoding.code`` is
        always empty/false. ``answer.where($this.value.code = 'x').exists()``
        matches a selected option on both singleton (``select_one``) and
        multi-answer (``select_multiple``) collections — unqualified ``value``
        inside ``.where()`` can be resolved against the whole answer list, and
        ``('a' | 'b') = 'a'`` is empty. See
        fix/20260824-fhirpath-select-multiple-membership.md.
        """
        answers = self._choice_answer_collection(answer_expr)
        return f"{answers}.where($this.value.code = {code_expr}).exists()"

    def _rewrite_choice_code_equality(self, expr: str) -> Optional[str]:
        """Turn ``…value.code = 'x'`` into membership (HAPI-safe).

        ``EQUAL`` on a choice item wraps to
        ``…answer.where($this.exists()).value.code = 'CHE.B3.DE04'``, which is
        never true on openSRP. Same for inherited-value unions that already end
        in ``.value.code``. See fix/20260824-fhirpath-choice-equality.md and
        fix/20260824-fhirpath-select-multiple-membership.md.
        """
        s = (expr or "").strip()
        match = _CHOICE_CODE_EQUALITY.match(s)
        if not match:
            return None
        base = match.group("base")
        exists_suffix = ".where($this.exists())"
        if base.endswith(exists_suffix):
            base = base[: -len(exists_suffix)]
        membership = f"{base}.where($this.value.code = {match.group('code')}).exists()"
        if match.group("op") == "!=":
            return f"{membership}.not()"
        return membership

    def _native_return_type(self, expr) -> Optional[str]:
        """FHIR type a ``native`` call returns (a project ``external`` declaration), else None."""
        if isinstance(expr, TriccOperation) and expr.operator == TriccOperator.NATIVE and expr.reference:
            return native_function_type(self.project, expr.reference[0])
        return None

    def _operation_returns_boolean(self, expr) -> bool:
        """True when ``expr`` is a boolean TriccOperation (walks parenthesis)."""
        if isinstance(expr, TriccOperation):
            if expr.operator == TriccOperator.PARENTHESIS and expr.reference:
                return self._operation_returns_boolean(expr.reference[0])
            if self._native_return_type(expr) == "boolean":
                return True
            return expr.operator in RETURNS_BOOLEAN or expr.operator in (
                TriccOperator.ISNULL,
                TriccOperator.CAST_BOOLEAN,
            )
        return False

    # ============================================================
    # BOOLEAN / LOGICAL OPERATORS
    # ============================================================
    def _cql_boolean_operand(self, ref_expressions, original_references=None) -> str:
        """Operand of ``is [not] true/false`` as a CQL Boolean.

        A node read as text (a hidden string calculate holding 'true' / 'yes' / '1') is
        converted with ``ToBoolean(String)`` — ``String is true`` does not translate.
        CQL has no ``ToBoolean(Boolean)``, so anything else is passed through — including
        the node's own ``Calc_`` define when it computes a Boolean, whatever type its item
        has (a ToBoolean there failed the whole library).
        """
        operand = (original_references or [None])[0]
        expr = ref_expressions[0]
        if (
            isinstance(operand, TriccNodeBaseModel)
            and not _read_populate(operand)
            and self._cql_reference_item_type(operand) == "string"
        ):
            # The operand is read through its own define (see _cql_node_reference)
            if self._calc_define_name(operand) and self._expression_returns_boolean(operand):
                return expr
            return f"ToBoolean({expr})"
        return expr

    # CQL and FHIRPath: ``and`` binds tighter than ``or`` / ``xor`` / ``implies``
    def logic_or_operators(self):
        return (" or ", " xor ", " implies ")

    # a number never equals true / false in CQL or FHIRPath: read it as XLSForm does
    # (fix/20261209-fhir-is-true-on-number.md)
    def number_truth(self, value: bool) -> str:
        return ">= 1" if value else "= 0"

    def _is_number_operand(self, original_references) -> bool:
        """True when the operand of ``is [not] true/false`` is an integer or decimal item."""
        operand = (original_references or [None])[0]
        if isinstance(operand, TriccReference):
            operand = operand.value
        return (
            isinstance(operand, TriccNodeBaseModel)
            and not _read_populate(operand)
            and self._cql_reference_item_type(operand) in ("integer", "decimal")
        )

    def _cql_truth(self, ref_expressions, original_references, value: str, negated: bool) -> str:
        if self._is_number_operand(original_references):
            test = f"({ref_expressions[0]} {self.number_truth(value == 'true')})"
            return f"({test} is {'not ' if negated else ''}true)"
        operand = self._cql_boolean_operand(ref_expressions, original_references)
        return f"({operand} is {'not ' if negated else ''}{value})"

    @implements(TriccOperator.ISTRUE)
    def tricc_operation_istrue(self, ref_expressions, original_references=None):
        return self._cql_truth(ref_expressions, original_references, "true", False)

    @implements(TriccOperator.ISNOTTRUE)
    def tricc_operation_isnottrue(self, ref_expressions, original_references=None):
        return self._cql_truth(ref_expressions, original_references, "true", True)

    @implements(TriccOperator.ISFALSE)
    def tricc_operation_isfalse(self, ref_expressions, original_references=None):
        return self._cql_truth(ref_expressions, original_references, "false", False)

    @implements(TriccOperator.ISNOTFALSE)
    def tricc_operation_isnotfalse(self, ref_expressions, original_references=None):
        return self._cql_truth(ref_expressions, original_references, "false", True)

    @implements(TriccOperator.ISNULL)
    def tricc_operation_isnull(self, ref_expressions, original_references=None):
        return f"({ref_expressions[0]} is null)"

    @implements(TriccOperator.ISNOTNULL)
    def tricc_operation_isnotnull(self, ref_expressions, original_references=None):
        return f"({ref_expressions[0]} is not null)"

    @implements(TriccOperator.SELECTED)
    def tricc_operation_selected(self, ref_expressions, original_references=None):
        # ref[0] is the select field, remaining refs are the option values
        operands = self._boolean_item_operands(ref_expressions, original_references)
        if operands is not ref_expressions:
            # Native boolean item: 'yes' became a boolean literal, so compare.
            return f"({operands[0]} = {operands[1]})"
        reads = self._selected_reads_codes((original_references or [None])[0])
        if reads is None:
            # a select_one is read as its option code: one String
            return f"({ref_expressions[0]} = {ref_expressions[1]})"
        if reads == "text":
            return f"({ref_expressions[1]} in Split({ref_expressions[0]}, ' '))"
        return f"({ref_expressions[1]} in {ref_expressions[0]})"

    @implements(TriccOperator.BETWEEN)
    def tricc_operation_between(self, ref_expressions, original_references=None):
        # ref[0] between low and high
        if len(ref_expressions) >= 3:
            return f"({ref_expressions[0]} between {ref_expressions[1]} and {ref_expressions[2]})"
        return ref_expressions[0]

    @implements(TriccOperator.CONTAINS)
    def tricc_operation_contains(self, ref_expressions, original_references=None):
        return f"({ref_expressions[0]} contains {ref_expressions[1]})"

    @implements(TriccOperator.EXISTS)
    def tricc_operation_exists(self, ref_expressions, original_references=None):
        return f"({ref_expressions[0]} is not null)"

    @implements(TriccOperator.NOTEXISTS)
    def tricc_operation_notexists(self, ref_expressions, original_references=None):
        return f"({ref_expressions[0]} is null)"

    @not_implemented(TriccOperator.HAS_QUALIFIER)
    def tricc_operation_has_qualifier(self, ref_expressions, original_references=None):
        # Not implemented for now (CDSS specific)
        raise NotImplementedError("HAS_QUALIFIER is not supported yet")

    # ============================================================
    # ARITHMETIC OPERATORS
    # ============================================================
    @implements(TriccOperator.DIVIDED)
    def tricc_operation_divided(self, ref_expressions, original_references=None):
        a, b = bracket_arithmetic(ref_expressions, original_references)[:2]
        return f"({a} / {b})"

    @implements(TriccOperator.MULTIPLIED)
    def tricc_operation_multiplied(self, ref_expressions, original_references=None):
        return f"({' * '.join(bracket_arithmetic(ref_expressions, original_references))})"

    @implements(TriccOperator.MODULO)
    def tricc_operation_modulo(self, ref_expressions, original_references=None):
        a, b = bracket_arithmetic(ref_expressions, original_references)[:2]
        return f"({a} mod {b})"

    @implements(TriccOperator.POWER)
    def tricc_operation_power(self, ref_expressions, original_references=None):
        return f"Power({ref_expressions[0]}, {ref_expressions[1]})"

    @implements(TriccOperator.ROUND)
    def tricc_operation_round(self, ref_expressions, original_references=None):
        if len(ref_expressions) < 2:
            return f"Round({ref_expressions[0]})"
        # CQL's precision is an Integer: a literal is written without a fraction
        precision = round_precision(original_references)
        return f"Round({ref_expressions[0]}, {ref_expressions[1] if precision is None else precision})"

    @implements(TriccOperator.ABS)
    def tricc_operation_abs(self, ref_expressions, original_references=None):
        return f"Abs({ref_expressions[0]})"

    @implements(TriccOperator.MIN)
    def tricc_operation_min(self, ref_expressions, original_references=None):
        # MIN of a list -> use Min() aggregate
        items = ", ".join(ref_expressions)
        return f"Min({{{items}}})"

    @implements(TriccOperator.MAX)
    def tricc_operation_max(self, ref_expressions, original_references=None):
        items = ", ".join(ref_expressions)
        return f"Max({{{items}}})"

    @implements(TriccOperator.SUM)
    def tricc_operation_sum(self, ref_expressions, original_references=None):
        items = ", ".join(ref_expressions)
        return f"Sum({{{items}}})"

    @implements(TriccOperator.COUNT)
    def tricc_operation_count(self, ref_expressions, original_references=None):
        items = ", ".join(ref_expressions)
        return f"Count({{{items}}})"

    # ============================================================
    # CASTING & CONVERSION
    # ============================================================
    @implements(TriccOperator.CAST_NUMBER)
    def tricc_operation_cast_number(self, ref_expressions, original_references=None):
        return f"ToDecimal({ref_expressions[0]})"

    @implements(TriccOperator.CAST_INTEGER)
    def tricc_operation_cast_integer(self, ref_expressions, original_references=None):
        return f"ToInteger({ref_expressions[0]})"

    @implements(TriccOperator.CAST_DATE)
    def tricc_operation_cast_date(self, ref_expressions, original_references=None):
        # A number here is the XLSForm "days since 1970-01-01" date (decimal-date-time);
        # CQL has no ToDate(Decimal), so it is added to the epoch as a day quantity.
        operand = (original_references or [None])[0]
        if self._operand_fhir_number_type(operand) is not None:
            return (
                "@1970-01-01 + System.Quantity { value: "
                f"ToDecimal(Truncate({ref_expressions[0]})), unit: 'day' }}"
            )
        return f"ToDate({ref_expressions[0]})"

    @implements(TriccOperator.CAST_STRING)
    def tricc_operation_cast_string(self, ref_expressions, original_references=None):
        return f"ToString({ref_expressions[0]})"

    @implements(TriccOperator.CAST_BOOLEAN)
    def tricc_operation_cast_boolean(self, ref_expressions, original_references=None):
        return f"ToBoolean({ref_expressions[0]})"

    @implements(TriccOperator.DATETIME_TO_DECIMAL, doc=DATETIME_TO_DECIMAL_DOC)
    def tricc_operation_datetime_to_decimal(self, ref_expressions, original_references=None):
        # XLSForm decimal-date-time: days since 1970-01-01 (ToDecimal(Date) is not CQL).
        return f"ToDecimal(difference in days between @1970-01-01 and ToDate({ref_expressions[0]}))"

    # ============================================================
    # STRING OPERATORS
    # ============================================================
    @implements(TriccOperator.CONCATENATE)
    def tricc_operation_concatenate(self, ref_expressions, original_references=None):
        return " + ".join(ref_expressions)

    @implements(TriccOperator.LENGTH)
    def tricc_operation_length(self, ref_expressions, original_references=None):
        return f"Length({ref_expressions[0]})"

    @implements(TriccOperator.DIAGNOSIS_LIST)
    def tricc_operation_diagnosis_list(self, ref_expressions, original_references=None):
        """The labels of the diagnoses that hold, joined with ', ' (empty when none).

        ``Combine({ if <dx> then '<label>' else null, … }, ', ')``: Combine skips the nulls
        (fix/20261210-fhir-diagnosis-list.md).
        """
        parts = [
            f"if {self.tricc_operation_istrue([expr], [ref])} then {self._cql_string(label)} else null"
            for (expr, ref), (_, label) in zip(zip(ref_expressions, original_references or []),
                                               self._diagnosis_labels(original_references))
        ]
        if not parts:
            return "''"
        return f"Combine(List<String>{{ {', '.join(parts)} }}, ', ')"

    @implements(TriccOperator.DIAGNOSIS_LIST, context="inline")
    def tricc_operation_fhirpath_diagnosis_list(self, ref_expressions, original_references=None):
        """The labels of the diagnoses that hold, read from a ``Parameters`` contained in the
        Questionnaire (one row per diagnosis: name = code, part ``display``), joined with ', '.

        Like the decision tables, the labels are not repeated in each expression
        (fix/20261210-fhir-diagnosis-list.md).
        """
        labels = self._diagnosis_labels(original_references)
        if not labels:
            return "''"
        segment = getattr(self, "_current_segment", None) or "main"
        table = self._diagnosis_label_rows.setdefault(segment, {})
        tests = []
        for (expr, ref), (code, label) in zip(zip(ref_expressions, original_references or []), labels):
            table.setdefault(code, label)
            truth = self.tricc_operation_fhirpath_istrue([expr], [ref])
            tests.append(f"iif({truth}, {self._fhirpath_string(code)}, {{}})")
        reached = " | ".join(tests)
        return (
            f"%questionnaire.contained.where(id='{DIAGNOSIS_LABELS_ID}').parameter"
            f".where(name in ({reached})).part.where(name='display').value.join(', ')"
        )

    def _diagnosis_labels(self, original_references) -> List[Tuple[str, str]]:
        """(code, label) of each DiagnosisList operand: the CodeSystem display, else the code."""
        from tricc_oo.converters.datadictionnary import lookup_codesystems_code

        labels = []
        for ref in original_references or []:
            if isinstance(ref, TriccReference):
                code = ref.value
            elif issubclass(type(ref), TriccNodeBaseModel):
                code = ref.name
            else:
                code = str(ref)
            concept = lookup_codesystems_code(getattr(self.project, "code_systems", None), code)
            label = getattr(concept, "display", None) or code
            labels.append((str(code), str(label)))
        return labels

    @staticmethod
    def _cql_string(value: str) -> str:
        return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"

    @staticmethod
    def _fhirpath_string(value: str) -> str:
        return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"

    def _attach_diagnosis_label_resources(self) -> None:
        """Contain the diagnosis labels table in each Questionnaire whose expressions read it."""
        for segment, rows in self._diagnosis_label_rows.items():
            q = (self.questionnaires or {}).get(segment)
            if not q or not rows:
                continue
            if f"contained.where(id='{DIAGNOSIS_LABELS_ID}')" not in json.dumps(q.get("item") or []):
                continue
            contained = [c for c in q.get("contained", []) if c.get("id") != DIAGNOSIS_LABELS_ID]
            contained.append(
                {
                    "resourceType": "Parameters",
                    "id": DIAGNOSIS_LABELS_ID,
                    "parameter": [
                        {"name": code, "part": [{"name": "display", "valueString": label}]}
                        for code, label in rows.items()
                    ],
                }
            )
            q["contained"] = contained

    # ============================================================
    # DATE / TIME OPERATORS
    # ============================================================
    @implements(TriccOperator.TODAY)
    def tricc_operation_today(self, ref_expressions, original_references=None):
        return "Today()"

    @implements(TriccOperator.NOW)
    def tricc_operation_now(self, ref_expressions, original_references=None):
        return "Now()"

    @implements(TriccOperator.CONTENT_VERSION)
    def tricc_operation_content_version(self, ref_expressions, original_references=None):
        return "Helper.GetContentVersion()"

    # No argument: the patient's age, the Helper define of the same name
    # (fix/20261209-fhir-patient-age-calculate.md).
    @implements(TriccOperator.AGE_DAY, doc=AGE_DOC)
    def tricc_operation_age_day(self, ref_expressions, original_references=None):
        return f"AgeInDays({ref_expressions[0]})" if ref_expressions else "Helper.AgeInDays"

    @implements(TriccOperator.AGE_MONTH, doc=AGE_DOC)
    def tricc_operation_age_month(self, ref_expressions, original_references=None):
        return f"AgeInMonths({ref_expressions[0]})" if ref_expressions else "Helper.AgeInMonths"

    @implements(TriccOperator.AGE_YEAR, doc=AGE_DOC)
    def tricc_operation_age_year(self, ref_expressions, original_references=None):
        return f"AgeInYears({ref_expressions[0]})" if ref_expressions else "Helper.AgeInYears"

    @implements(TriccOperator.FORMAT_DATE, doc=FORMAT_DATE_DOC)
    def tricc_operation_format_date(self, ref_expressions, original_references=None):
        # ref[0] = date, ref[1] = XLSForm format string (optional). CQL has no
        # ToString(Date, format); ToString(Date) is already ISO yyyy-MM-dd, the only
        # format TRICC flows use, so the format argument is dropped.
        return f"ToString({ref_expressions[0]})"

    # ============================================================
    # CONDITIONAL / FLOW CONTROL
    # ============================================================
    @implements(TriccOperator.IF)
    def tricc_operation_if(self, ref_expressions, original_references=None):
        # if cond then true_val else false_val
        if len(ref_expressions) >= 3:
            return f"if {ref_expressions[0]} then {ref_expressions[1]} else {ref_expressions[2]}"
        return ref_expressions[0]

    @implements(TriccOperator.IFS)
    def tricc_operation_ifs(self, ref_expressions, original_references=None):
        # ``[[cond, res], …, default?]`` (as the XLSForm and FHIRPath serialisers read it) →
        # ``if c1 then r1 else if … else default`` (null when no default).
        if ref_expressions and isinstance(ref_expressions[0], list):
            return self._cql_searched_case(ref_expressions)
        # Legacy flat layout: [cond1, res1, cond2, res2, ..., default]
        if len(ref_expressions) < 2:
            return ref_expressions[0] if ref_expressions else "null"
        parts = []
        i = 0
        while i < len(ref_expressions) - 1:
            cond = ref_expressions[i]
            res = ref_expressions[i + 1]
            parts.append(f"if {cond} then {res}")
            i += 2
        if i < len(ref_expressions):
            parts.append(f"else {ref_expressions[-1]}")
        return " ".join(parts)

    @implements(TriccOperator.CASE)
    def tricc_operation_case(self, ref_expressions, original_references=None):
        # Parser emits list-pair when-items ``[test, result]``. Searched CASE
        # (first ref is a pair) is CQL if/then/else, same idea as XLSForm ``if()``.
        if ref_expressions and isinstance(ref_expressions[0], list):
            return self._cql_searched_case(ref_expressions)
        if not ref_expressions:
            return "null"
        value = ref_expressions[0]
        parts = []
        default = None
        for item in ref_expressions[1:]:
            if isinstance(item, list) and len(item) >= 2:
                parts.append(f"when {item[0]} then {item[1]}")
            else:
                default = item
        if not parts:
            return str(value) if default is None else str(default)
        body = " ".join(parts)
        if default is None:
            return f"case {value} {body} end"
        return f"case {value} {body} else {default} end"

    def _cql_searched_case(self, ref_expressions) -> str:
        parts = []
        default = "null"
        for item in ref_expressions:
            if isinstance(item, list) and len(item) >= 2:
                parts.append(f"if {item[0]} then {item[1]}")
            else:
                default = item
                break
        if not parts:
            return str(default)
        return " else ".join(parts) + f" else {default}"

    @implements(TriccOperator.COALESCE)
    def tricc_operation_coalesce(self, ref_expressions, original_references=None):
        """``Coalesce(a, b…)``, each operand once; CQL's Coalesce takes 2 to 5 arguments, so
        more go in a list (``Coalesce({a, b…})``)."""
        items = list(dict.fromkeys(ref_expressions))
        if len(items) == 1:
            return items[0]
        if len(items) > 5:
            return f"Coalesce({{{', '.join(items)}}})"
        return f"Coalesce({', '.join(items)})"

    @implements(TriccOperator.GET_INHERITED_VALUE)
    def tricc_operation_get_inherited_value(self, ref_expressions, original_references=None):
        """Multi-version value merge, CQL flavour (see fix/20260820-opensrp-inherited-value.md).

        Helper access is keyed by *concept*, so every version of the same node
        serialises to the same accessor string: deduplicate instead of emitting
        ``Coalesce(x, x)``. What is left after dedup is the value the dedup
        ``initialExpression`` already pulls from the current encounter.
        """
        unique = []
        for expr in ref_expressions:
            if expr not in unique:
                unique.append(expr)
        if not unique:
            raise NotImplementedError("GET_INHERITED_VALUE without operand")
        if len(unique) == 1:
            return unique[0]
        return self.tricc_operation_coalesce(unique)

    @implements(TriccOperator.PARENTHESIS)
    def tricc_operation_parenthesis(self, ref_expressions, original_references=None):
        # Simple wrapper
        return f"({ref_expressions[0]})" if ref_expressions else "()"

    # the same text in FHIRPath
    # Known mismatch, kept as the published statement says (feature/20261226-function-registry.md, Decisions):
    # @tricc/capabilities-fhir lists NATIVE in "inline", but a native call has no FHIRPath form (the writer
    # raises, tests/test_fhir_diagnosis_list.py). Dropping "inline" would change the statement and make the
    # capability check reject native calls in relevances: a separate fix.
    @implements(TriccOperator.NATIVE, context="inline")
    def tricc_operation_fhirpath_native(self, ref_expressions, original_references=None):
        raise NotImplementedError("'native' has no FHIRPath form")

    @implements(TriccOperator.PARENTHESIS, context="inline")
    def tricc_operation_fhirpath_parenthesis(self, ref_expressions, original_references=None):
        return self.tricc_operation_parenthesis(ref_expressions, original_references)

    # ============================================================
    # CDSS-SPECIFIC (NOT IMPLEMENTED)
    # ============================================================
    @not_implemented(TriccOperator.ZSCORE)
    def tricc_operation_zscore(self, ref_expressions, original_references=None):
        raise NotImplementedError("ZSCORE is not supported yet")

    @not_implemented(TriccOperator.IZSCORE)
    def tricc_operation_izscore(self, ref_expressions, original_references=None):
        raise NotImplementedError("IZSCORE is not supported yet")

    @implements(TriccOperator.LIST_IF)
    def tricc_operation_list_if(self, ref_expressions, original_references=None):
        """Decision table ``rule_order`` result: ``flatten { if c1 then {v1} else {}, … }``."""
        items = []
        for item in ref_expressions:
            if isinstance(item, list):
                items.append(f"if {item[0]} then {{ {item[1]} }} else {{ }}")
            else:
                items.append(f"{{ {item} }}")
        if not items:
            return "{ }"
        return f"flatten {{ {', '.join(items)} }}"

    @implements(TriccOperator.FLOOR)
    def tricc_operation_floor(self, ref_expressions, original_references=None):
        return f"Floor({ref_expressions[0]})"

    @implements(TriccOperator.NATIVE)
    def tricc_operation_native(self, ref_expressions, original_references=None):
        name = (original_references or [None])[0]
        if isinstance(name, str) and name.lower() in _NATIVE_UNSUPPORTED_FUNCTIONS:
            # Passed through, this was the text 'Zscore' as the item's value.
            raise NotImplementedError(f"{name} is not supported yet")
        # Raw expression passthrough
        return ref_expressions[0] if ref_expressions else ""

    @implements(TriccOperator.GET_REPEATED_VALUE)
    def tricc_operation_get_repeated_value(self, ref_expressions, original_references=None):
        """``GetRepeatedValue(<concept>, <slot>)`` — render the value operand.

        The slot was consumed at reference-resolution time, so the operand already points
        at that slot's item (``linkId``/export name carries ``_Rr_<n>``). Routing an
        out-of-form slot through ``Helper.GetRepeatedValue(code, n)`` is a follow-up
        (``feature/20260821-get-repeated-value-operation.md`` §14).
        """
        return ref_expressions[0] if ref_expressions else ""

    @implements(TriccOperator.GET_REPEATED_VALUE, context="inline")
    def tricc_operation_fhirpath_get_repeated_value(self, ref_expressions, original_references=None):
        return self.tricc_operation_get_repeated_value(ref_expressions, original_references)

    def tricc_operation_add_or(self, ref_expressions, original_references=None):
        # left AND (right1 OR right2 OR ...)
        if len(ref_expressions) <= 1:
            return ref_expressions[0] if ref_expressions else ""
        left = ref_expressions[0]
        rights = " or ".join(ref_expressions[1:])
        return f"({left} and ({rights}))"

    # the same text in FHIRPath
    tricc_operation_fhirpath_add_or = tricc_operation_add_or

    # ============================================================
    # FHIRPath variants – delegate to CQL handlers.
    # ============================================================
    @implements(TriccOperator.EQUAL, context="inline")
    def tricc_operation_fhirpath_equal(self, ref_expressions, original_references=None):
        return self._fhirpath_equality("=", ref_expressions, original_references)

    @implements(TriccOperator.NOTEQUAL, context="inline")
    def tricc_operation_fhirpath_not_equal(self, ref_expressions, original_references=None):
        return self._fhirpath_equality("!=", ref_expressions, original_references)

    def _fhirpath_equality(self, operator: str, ref_expressions, original_references=None) -> str:
        """FHIRPath ``=`` / ``!=``, choice- and yes/no-aware.

        A choice operand compared to a code becomes coded membership — including
        when the operand only forwards a select's value (``GetRepeatedValue``,
        inheritance union). A yes/no code literal compared to the boolean item it
        belongs to becomes a boolean literal. Everything else keeps the scalar
        ``.where($this.exists()).value`` comparison.
        See fix/20260902-select-operand-coded-equality.md.
        """
        pair = self._coded_operand_pair(ref_expressions, original_references)
        if pair is not None:
            membership = self._choice_membership_expr(*pair)
            return f"{membership}.not()" if operator == "!=" else membership
        operands = self._boolean_item_operands(ref_expressions, original_references)
        r_expr = f"{operands[0]} {operator} {operands[1]}"
        wrapped = self._wrap_operand_if_needed(r_expr, original_references)
        return self._rewrite_choice_code_equality(wrapped) or wrapped

    @implements(TriccOperator.LESS_OR_EQUAL, context="inline")
    def tricc_operation_fhirpath_less_or_equal(self, ref_expressions, original_references=None):
        return self._fhirpath_numeric_compare("<=", ref_expressions, original_references)

    @implements(TriccOperator.MORE_OR_EQUAL, context="inline")
    def tricc_operation_fhirpath_more_or_equal(self, ref_expressions, original_references=None):
        return self._fhirpath_numeric_compare(">=", ref_expressions, original_references)

    def _fhirpath_as_decimal(self, expr: str, original_ref=None) -> str:
        """Force a FHIRPath operand to decimal so HAPI can compare it to a number.

        HAPI ``opGreaterOrEqual`` rejects string vs integer. Numeric calculates
        used to be Questionnaire ``string`` items (age_in_months), and even an
        integer item compared to ``2`` is safer as decimal vs decimal.
        See fix/20260821-fhirpath-numeric-compare.md.
        """
        s = (expr or "").strip()
        if not s:
            return expr
        if s.endswith(".toDecimal()") or s.endswith(".toInteger()"):
            return expr
        if original_ref is not None and (
            self._is_boolean_item_reference(original_ref)
            or self._is_choice_reference(original_ref)
            or self._operation_returns_boolean(original_ref)
        ):
            return expr
        if _NUMERIC_LITERAL.fullmatch(s):
            return format_fhirpath_decimal(s)
        return f"({s}).toDecimal()"

    def _fhirpath_numeric_operand(self, expr: str, original_ref=None) -> str:
        wrapped = self._wrap_operand_if_needed(expr, original_ref)
        return self._fhirpath_as_decimal(wrapped, original_ref)

    def _fhirpath_numeric_parts(self, ref_expressions, original_references=None):
        """Wrap each arithmetic operand as a FHIRPath decimal scalar (nested arithmetic bracketed)."""
        refs = list(original_references or [])
        parts = [
            self._fhirpath_numeric_operand(expr, refs[i] if i < len(refs) else None)
            for i, expr in enumerate(ref_expressions)
        ]
        return bracket_arithmetic(parts, refs)

    def _fhirpath_numeric_compare(self, operator: str, ref_expressions, original_references=None) -> str:
        parts = self._fhirpath_numeric_parts(ref_expressions, original_references)
        return f"{parts[0]} {operator} {parts[1]}"

    @implements(TriccOperator.MULTIPLIED, context="inline")
    def tricc_operation_fhirpath_multiplied(self, ref_expressions, original_references=None):
        parts = self._fhirpath_numeric_parts(ref_expressions, original_references)
        if len(parts) >= 2:
            return f"({parts[0]} * {parts[1]})"
        return parts[0] if parts else ""

    @implements(TriccOperator.DIVIDED, context="inline")
    def tricc_operation_fhirpath_divided(self, ref_expressions, original_references=None):
        parts = self._fhirpath_numeric_parts(ref_expressions, original_references)
        if len(parts) >= 2:
            return f"({parts[0]} / {parts[1]})"
        return parts[0] if parts else ""

    @implements(TriccOperator.MODULO, context="inline")
    def tricc_operation_fhirpath_modulo(self, ref_expressions, original_references=None):
        parts = self._fhirpath_numeric_parts(ref_expressions, original_references)
        if len(parts) >= 2:
            return f"({parts[0]} mod {parts[1]})"
        return parts[0] if parts else ""

    # FHIRPath has no "is true"; `X = true` / `X != false` are empty when X has no answer,
    # and one empty operand blanks a whole `and` (a calculatedExpression then sets no
    # value). These follow CQL instead: `is true` / `is false` are false for null,
    # `is not true` / `is not false` are true for null.
    def _fhirpath_truth(self, ref_expressions, original_references, value: str, negated: bool) -> str:
        test = (
            f"$this {self.number_truth(value == 'true')}"
            if self._is_number_operand(original_references)
            else f"$this = {value}"
        )
        r_expr = f"({self._fhirpath_atom(ref_expressions[0])}.where({test}).{'empty' if negated else 'exists'}())"
        return self._wrap_operand_if_needed(r_expr, original_references)

    @implements(TriccOperator.ISTRUE, context="inline")
    def tricc_operation_fhirpath_istrue(self, ref_expressions, original_references=None):
        return self._fhirpath_truth(ref_expressions, original_references, "true", False)

    @implements(TriccOperator.ISNOTTRUE, context="inline")
    def tricc_operation_fhirpath_isnottrue(self, ref_expressions, original_references=None):
        return self._fhirpath_truth(ref_expressions, original_references, "true", True)

    @implements(TriccOperator.ISFALSE, context="inline")
    def tricc_operation_fhirpath_isfalse(self, ref_expressions, original_references=None):
        return self._fhirpath_truth(ref_expressions, original_references, "false", False)

    @implements(TriccOperator.ISNOTFALSE, context="inline")
    def tricc_operation_fhirpath_isnotfalse(self, ref_expressions, original_references=None):
        return self._fhirpath_truth(ref_expressions, original_references, "false", True)

    @implements(TriccOperator.ISNULL, context="inline")
    def tricc_operation_fhirpath_isnull(self, ref_expressions, original_references=None):
        # FHIRPath has no "is null"; test the answer collection directly —
        # do not scalar-wrap to .value, we want existence of the collection itself.
        return f"{self._fhirpath_atom(ref_expressions[0])}.empty()"

    @implements(TriccOperator.ISNOTNULL, context="inline")
    def tricc_operation_fhirpath_isnotnull(self, ref_expressions, original_references=None):
        return f"{self._fhirpath_atom(ref_expressions[0])}.exists()"

    @implements(TriccOperator.SELECTED, context="inline")
    def tricc_operation_fhirpath_selected(self, ref_expressions, original_references=None):
        select_ref = original_references[0] if original_references else None
        if self._is_boolean_item_reference(select_ref):
            # Native boolean item: scalar comparison, with the authored 'yes' /
            # 'no' code mapped to a boolean literal.
            operands = self._boolean_item_operands(ref_expressions, original_references)
            return f"({operands[0]}.where($this.exists()).value = {operands[1]})"
        return self._choice_membership_expr(ref_expressions[0], ref_expressions[1])

    @implements(TriccOperator.BETWEEN, context="inline")
    def tricc_operation_fhirpath_between(self, ref_expressions, original_references=None):
        # FHIRPath has no "between ... and ..."; expand to a range comparison.
        refs = list(original_references or [])
        value = self._fhirpath_numeric_operand(
            ref_expressions[0], refs[0] if refs else None
        )
        low = self._fhirpath_numeric_operand(
            ref_expressions[1], refs[1] if len(refs) > 1 else None
        )
        high = self._fhirpath_numeric_operand(
            ref_expressions[2], refs[2] if len(refs) > 2 else None
        )
        return f"({value} >= {low} and {value} <= {high})"

    @implements(TriccOperator.CONTAINS, context="inline")
    def tricc_operation_fhirpath_contains(self, ref_expressions, original_references=None):
        left_ref = original_references[0] if original_references else None
        if self._is_string_item_reference(left_ref):
            return f"({ref_expressions[0]}.where($this.exists()).value contains {ref_expressions[1]})"
        return self._choice_membership_expr(ref_expressions[0], ref_expressions[1])

    @implements(TriccOperator.EXISTS, context="inline")
    def tricc_operation_fhirpath_exists(self, ref_expressions, original_references=None):
        return f"{self._fhirpath_atom(ref_expressions[0])}.exists()"

    @implements(TriccOperator.NOTEXISTS, context="inline")
    def tricc_operation_fhirpath_notexists(self, ref_expressions, original_references=None):
        return f"{self._fhirpath_atom(ref_expressions[0])}.empty()"

    def _fhirpath_is_numeric_operand(self, original_ref, expr: str) -> bool:
        """True when a COALESCE / iif value should be a FHIRPath decimal scalar."""
        if self._operand_fhir_number_type(original_ref) is not None:
            return True
        return bool(_NUMERIC_LITERAL.fullmatch((expr or "").strip()))

    def _fhirpath_typed_scalar(self, expr: str, original_ref=None) -> str:
        """Item/literal scalar: decimal when numeric (``0`` → ``0.0``), else wrap only.

        HAPI ``|`` / ``iif`` are type-strict: ``(x).toDecimal() * 12.0 | 0`` fails
        because ``0`` is integer. See fix/20260824-fhirpath-numeric-arithmetic.md.
        """
        if self._fhirpath_is_numeric_operand(original_ref, expr):
            return self._fhirpath_numeric_operand(expr, original_ref)
        return self._wrap_operand_if_needed(expr, original_ref)

    @implements(TriccOperator.COALESCE, context="inline")
    def tricc_operation_fhirpath_coalesce(self, ref_expressions, original_references=None):
        # Union of raw ``.answer`` collections makes ``.first()`` an Answer
        # resource; HAPI then rejects ``answer * 30``. Wrap each item operand to
        # a scalar first (fix/20260824-fhirpath-numeric-arithmetic.md).
        refs = list(original_references or [])
        wrapped = [
            self._fhirpath_typed_scalar(expr, refs[i] if i < len(refs) else None)
            for i, expr in enumerate(ref_expressions)
        ]
        joined = "|".join(wrapped) if wrapped else ""
        return f"({joined}).where($this.exists()).first()"

    def _inherited_operand_link_id(self, original_ref) -> Optional[str]:
        """linkId an inherited-value operand reads, or None (nested operation / literal)."""
        if isinstance(original_ref, TriccReference):
            try:
                return get_export_name(original_ref.value)
            except Exception:
                return str(original_ref.value)
        if isinstance(original_ref, (TriccOperation, TriccStatic, str, bool, int, float, list)):
            return None
        if issubclass(original_ref.__class__, TriccNodeBaseModel):
            try:
                return get_export_name(original_ref)
            except Exception:
                return None
        return None

    def _inherited_operand_rank(self, original_ref, link_id=None) -> Tuple[float, float]:
        """Recency key, newest first.

        Operand list position is never a reliable order: ``process_reference``
        sorts versions newest-first while ``get_version_inheritance`` appends
        bucket members in discovery order. A nested operation is the node's own
        local formula, and the item carrying the expression is the version being
        answered now - both rank as the newest contribution.
        """
        if isinstance(original_ref, TriccOperation) or (
            link_id is not None and link_id == self._current_node_link_id
        ):
            return (float("inf"), float("inf"))
        return (
            float(getattr(original_ref, "path_len", 0) or 0),
            float(getattr(original_ref, "version", 0) or 0),
        )

    def _inherited_value_union(self, kept) -> str:
        """Union the kept operands, newest first, and read the winning answer.

        ``(v2.answer | v1.answer).where($this.exists()).first()`` keeps the
        newest *answered* version; the trailing value suffix makes the result a
        scalar, which is what lets parent operators compose it — comparisons use
        it directly, and SELECTED / CONTAINS strip the suffix again to test
        coded membership (``_choice_answer_collection``).
        """
        members = []
        for expr, original_ref, link_id in kept:
            if link_id is not None and link_id == self._current_node_link_id:
                # The item carrying the expression: its own value is the context
                # node, the FHIR analogue of ODK's coalesce(., …).
                members.append("$this")
            else:
                members.append(self._choice_answer_collection(expr))
        joined = " | ".join(members)
        if len(members) > 1:
            joined = f"({joined})"
        suffix = self._answer_value_suffix(kept[0][1])
        return f"{joined}.where($this.exists()).first(){suffix}"

    @implements(TriccOperator.GET_INHERITED_VALUE, context="inline")
    def tricc_operation_fhirpath_get_inherited_value(self, ref_expressions, original_references=None):
        """Multi-version value merge, FHIRPath flavour.

        The versions captured in the *current* Questionnaire, and those of an earlier form read
        through their carry item (``%session``), are unioned newest-first. When no version is
        reachable this raises and lets the caller fall back to the CQL ``initialExpression``
        dedup. See fix/20260820-opensrp-inherited-value.md, feature/20261209-fhir-session-values.md.
        """
        originals = list(original_references or [])
        if originals and len(originals) == len(ref_expressions):
            pairs = list(zip(ref_expressions, originals))
        else:
            pairs = [(expr, None) for expr in ref_expressions]
        if not pairs:
            raise NotImplementedError("GET_INHERITED_VALUE without operand")

        q = (self.questionnaires or {}).get(self._current_segment)
        items = q.get("item", []) if q else []

        kept, dropped = [], []
        for expr, original_ref in pairs:
            link_id = self._inherited_operand_link_id(original_ref)
            if link_id is None:
                # Nested operation / literal: no item of its own to look up.
                kept.append((expr, original_ref, None))
            elif q is not None and self._find_item_by_link_id(items, link_id) is not None:
                kept.append((expr, original_ref, link_id))
            elif f"linkId='enc_{link_id}')" in str(expr):
                # a version of an earlier form, read from the visit's responses by its carry
                # item (feature/20261209-fhir-session-values.md): without it the whole
                # relevance was dropped and the item always shown
                kept.append((expr, original_ref, link_id))
            else:
                dropped.append(link_id)

        if not kept:
            raise NotImplementedError(
                "GET_INHERITED_VALUE has no version in the current process "
                f"'{self._current_segment}' ({', '.join(dropped)}) - the value comes from the "
                "encounter, use the CQL initialExpression dedup instead"
            )
        if dropped:
            logger.debug(
                "FHIRStrategy: inherited value for %s drops out-of-process version(s) %s",
                self._current_node_link_id,
                ", ".join(dropped),
            )

        kept.sort(key=lambda k: self._inherited_operand_rank(k[1], k[2]), reverse=True)
        nested = [k for k in kept if k[2] is None]

        if len(kept) == 1:
            # Single contribution: a nested operation is already a scalar, a lone
            # version still needs the answer read.
            return kept[0][0] if nested else self._inherited_value_union(kept)
        if nested and len(nested) < len(kept):
            # A local formula (scalar) cannot be unioned with answer collections.
            raise NotImplementedError(
                "GET_INHERITED_VALUE mixing a local formula with version references is not "
                "representable in FHIRPath"
            )
        if nested:
            return self.tricc_operation_fhirpath_coalesce([k[0] for k in kept])
        return self._inherited_value_union(kept)

    @implements(TriccOperator.IF, context="inline")
    def tricc_operation_fhirpath_if(self, ref_expressions, original_references=None):
        # FHIRPath has no "if ... then ... else ..."; use the iif() function.
        if len(ref_expressions) >= 3:
            r_expr = f"iif({ref_expressions[0]}, {ref_expressions[1]}, {ref_expressions[2]})"
        else:
            r_expr = ref_expressions[0]
        return self._wrap_operand_if_needed(r_expr, original_references)

    @implements(TriccOperator.IFS, context="inline")
    def tricc_operation_fhirpath_ifs(self, ref_expressions, original_references=None):
        # XLSForm nested if(cond, then, else); FHIRPath is nested iif().
        return self._fhirpath_searched_iif(ref_expressions, original_references)

    @implements(TriccOperator.CASE, context="inline")
    def tricc_operation_fhirpath_case(self, ref_expressions, original_references=None):
        if ref_expressions and isinstance(ref_expressions[0], list):
            return self._fhirpath_searched_iif(ref_expressions, original_references)
        return self._fhirpath_value_case_iif(ref_expressions, original_references)

    def _fhirpath_pair_wrap(self, expr, original_ref):
        if isinstance(expr, list):
            orig = original_ref if isinstance(original_ref, list) else []
            return [
                self._fhirpath_typed_scalar(part, orig[i] if i < len(orig) else None)
                for i, part in enumerate(expr)
            ]
        return self._fhirpath_typed_scalar(expr, original_ref)

    def _fhirpath_searched_iif(self, ref_expressions, original_references=None) -> str:
        """``[[cond, val], …, default]`` → ``iif(cond, val, iif(…, default))``."""
        refs = list(original_references or [])
        pairs = []
        default = "{}"
        for i, item in enumerate(ref_expressions):
            orig = refs[i] if i < len(refs) else None
            if isinstance(item, list) and len(item) >= 2:
                wrapped = self._fhirpath_pair_wrap(item, orig)
                pairs.append((wrapped[0], wrapped[1]))
            else:
                default = self._fhirpath_typed_scalar(item, orig)
                break
        return self._fhirpath_nested_iif(pairs, default)

    def _fhirpath_value_case_iif(self, ref_expressions, original_references=None) -> str:
        """``[x, [a, va], …, default]`` → ``iif(x = a, va, iif(…, default))``."""
        if not ref_expressions:
            return "{}"
        refs = list(original_references or [])
        value = self._fhirpath_typed_scalar(ref_expressions[0], refs[0] if refs else None)
        pairs = []
        default = "{}"
        for i, item in enumerate(ref_expressions[1:], start=1):
            orig = refs[i] if i < len(refs) else None
            if isinstance(item, list) and len(item) >= 2:
                wrapped = self._fhirpath_pair_wrap(item, orig)
                pairs.append((f"{value} = {wrapped[0]}", wrapped[1]))
            else:
                default = self._fhirpath_typed_scalar(item, orig)
        return self._fhirpath_nested_iif(pairs, default)

    @staticmethod
    def _fhirpath_nested_iif(pairs, default: str) -> str:
        expr = default if default not in (None, "") else "{}"
        for cond, result in reversed(pairs):
            expr = f"iif({cond}, {result}, {expr})"
        return expr

    @not_implemented(TriccOperator.ZSCORE, context="inline")
    def tricc_operation_fhirpath_zscore(self, ref_expressions, original_references=None):
        raise NotImplementedError("ZSCORE is not supported by FHIRPath 2.0")

    @not_implemented(TriccOperator.IZSCORE, context="inline")
    def tricc_operation_fhirpath_izscore(self, ref_expressions, original_references=None):
        raise NotImplementedError("IZSCORE is not supported by FHIRPath 2.0")

    @implements(TriccOperator.LIST_IF, context="inline")
    def tricc_operation_fhirpath_list_if(self, ref_expressions, original_references=None):
        """Decision table ``rule_order`` result: ``iif(c1, v1, {}).combine(iif(c2, v2, {}))…``.

        ``combine``, not ``|``, keeps duplicates (feature/20261123-decision-tables.md).
        """
        refs = list(original_references or [])
        items = []
        for i, item in enumerate(ref_expressions):
            orig = refs[i] if i < len(refs) else None
            if isinstance(item, list) and len(item) >= 2:
                cond, value = self._fhirpath_pair_wrap(item, orig)
                items.append(f"iif({cond}, {value}, {{}})")
            else:
                items.append(self._fhirpath_typed_scalar(item, orig))
        if not items:
            return "{}"
        head, rest = items[0], items[1:]
        if rest and not head.startswith("iif("):
            head = f"({head})"
        return head + "".join(f".combine({item})" for item in rest)

    @implements(TriccOperator.FLOOR, context="inline")
    def tricc_operation_fhirpath_floor(self, ref_expressions, original_references=None):
        src = original_references[0] if original_references else None
        return f"({self._fhirpath_numeric_operand(ref_expressions[0], src)}).floor()"

    @implements(TriccOperator.POWER, context="inline")
    def tricc_operation_fhirpath_power(self, ref_expressions, original_references=None):
        base, exponent = self._fhirpath_numeric_parts(ref_expressions, original_references)[:2]
        # HAPI's power() throws on an empty operand (a zscore before the weight or height is
        # entered), which crashes the form: empty in, empty out
        # (fix/20261209-fhir-decision-table-contained-lookup.md)
        return f"iif(({base}).empty() or ({exponent}).empty(), {{}}, ({base}).power({exponent}))"

    @not_implemented(TriccOperator.HAS_QUALIFIER, context="inline")
    def tricc_operation_fhirpath_has_qualifier(self, ref_expressions, original_references=None):
        raise NotImplementedError("HAS_QUALIFIER is not supported by FHIRPath 2.0")

    @implements(TriccOperator.COUNT, context="inline")
    def tricc_operation_fhirpath_count(self, ref_expressions, original_references=None):
        if len(ref_expressions) > 1:
            items = ", ".join(ref_expressions)
            return f"{{{items}}}.count()"
        else:
            return f"{ref_expressions[0]}.count()"

    # ============================================================
    # ARITHMETIC / STRING / DATE — FHIRPath uses suffix functions
    # (X.round(), X.length()) rather than CQL's prefix Round(X)/Length(X),
    # and lowercase no-arg today()/now() rather than CQL's Today()/Now().
    # ============================================================
    @classmethod
    def _fhirpath_has_top_level_operator(cls, expr: str) -> bool:
        """True when ``expr`` has a binary operator outside any quotes/parens."""
        depth = 0
        in_str = False
        for i, ch in enumerate(expr):
            if ch == "'":
                in_str = not in_str
            elif in_str:
                continue
            elif ch in "([":
                depth += 1
            elif ch in ")]":
                depth -= 1
            elif ch == " " and depth == 0 and _FHIRPATH_BINARY_OP.match(expr, i):
                return True
        return False

    @classmethod
    def _fhirpath_atom(cls, expr: str) -> str:
        """``expr``, parenthesised when a suffix call would otherwise mis-bind.

        ``Length(a & b)`` must emit ``(a & b).length()``: appending to the bare
        concatenation gives ``a & b.length()``, i.e. a string concatenated with
        an integer, which HAPI refuses ("right operand to & has the wrong type
        integer") and which takes the whole Questionnaire down at render time.
        """
        stripped = (expr or "").strip()
        if not stripped or not cls._fhirpath_has_top_level_operator(stripped):
            return stripped
        return f"({stripped})"

    @classmethod
    def _fhirpath_single_value_call(cls, expr: str, call: str) -> str:
        """Emit ``X.<call>`` empty-safely as ``X.select($this.<call>)``.

        HAPI's math functions (round, abs, sqrt, power, …) open with a
        ``focus.size() != 1`` guard and raise instead of returning empty as
        FHIRPath requires, so a bare ``X.round()`` crashes
        ``initializeCalculatedExpressions`` at render time — every answer is
        still empty then, so the whole Questionnaire fails to render.
        ``select()`` skips an empty collection and gives the body a single-item
        focus, without duplicating ``X`` the way ``iif(X.exists(), X.round(), {})``
        would (``X`` is a long nested-item path).
        See fix/20260831-fhirpath-empty-safe-math.md.
        """
        return f"{cls._fhirpath_atom(expr)}.select($this.{call})"

    @implements(TriccOperator.ROUND, context="inline")
    def tricc_operation_fhirpath_round(self, ref_expressions, original_references=None):
        refs = list(original_references or [])
        operand = self._fhirpath_numeric_operand(ref_expressions[0], refs[0] if refs else None)
        if len(ref_expressions) < 2:
            return self._fhirpath_single_value_call(operand, "round()")
        # FHIRPath round(precision) takes an Integer (fix/20261227-round-precision.md)
        precision = round_precision(refs)
        if precision is None:
            precision = f"({ref_expressions[1]}).toInteger()"
        return self._fhirpath_single_value_call(operand, f"round({precision})")

    @implements(TriccOperator.ABS, context="inline")
    def tricc_operation_fhirpath_abs(self, ref_expressions, original_references=None):
        refs = list(original_references or [])
        operand = self._fhirpath_numeric_operand(ref_expressions[0], refs[0] if refs else None)
        return self._fhirpath_single_value_call(operand, "abs()")

    @implements(TriccOperator.LENGTH, context="inline")
    def tricc_operation_fhirpath_length(self, ref_expressions, original_references=None):
        # String operand — no numeric cast, but the same empty-focus guard.
        operand = self._wrap_operand_if_needed(ref_expressions[0], original_references)
        return self._fhirpath_single_value_call(operand, "length()")

    @implements(TriccOperator.CONCATENATE, context="inline")
    def tricc_operation_fhirpath_concatenate(self, ref_expressions, original_references=None):
        # FHIRPath string concatenation uses "&" ("+" is arithmetic-only, and "&"
        # yields '' for an empty operand so an unanswered question renders blank
        # instead of collapsing the whole expression).
        parts = self._fhirpath_string_parts(ref_expressions, original_references)
        r_expr = " & ".join(parts)
        return self._wrap_operand_if_needed(r_expr, original_references)

    def _fhirpath_string_parts(self, ref_expressions, original_references=None) -> List[str]:
        """Coerce every concatenation operand to a FHIRPath string."""
        refs = list(original_references or [])
        return [
            self._fhirpath_as_string(expr, refs[i] if i < len(refs) else None)
            for i, expr in enumerate(ref_expressions)
        ]

    def _fhirpath_as_string(self, expr, original_ref=None) -> str:
        """Wrap ``expr`` in ``.toString()`` unless it is already a string.

        ``&`` only concatenates strings, so integer / decimal / date / boolean
        answers have to be converted. Operands are parenthesised first: bare
        ``21.toString()`` or ``a + b.toString()`` would parse wrong.
        """
        text = expr if isinstance(expr, str) else str(expr)
        stripped = text.strip()
        if not stripped:
            return text
        if stripped.startswith("'") and stripped.endswith("'"):
            return text
        if stripped.endswith(".toString()"):
            return text
        if self._in_display_text and self._is_choice_reference(original_ref):
            # Choice answers read `.value.display` here, already a string.
            return text
        return f"({stripped}).toString()"

    @implements(TriccOperator.TODAY, context="inline")
    def tricc_operation_fhirpath_today(self, ref_expressions, original_references=None):
        return "today()"

    @implements(TriccOperator.NOW, context="inline")
    def tricc_operation_fhirpath_now(self, ref_expressions, original_references=None):
        return "now()"

    @implements(TriccOperator.CONTENT_VERSION, context="inline")
    def tricc_operation_fhirpath_content_version(self, ref_expressions, original_references=None):
        # FHIRPath has no content-version accessor: the build version as a literal.
        return f"'{self.content_version}'"

    # ============================================================
    # No clean FHIRPath equivalent — fail loudly rather than emit
    # CQL syntax (Min({...}), AgeInYears(x), ToString(x, fmt)) into an
    # extension declared as text/fhirpath.
    # ============================================================
    @not_implemented(TriccOperator.MIN, context="inline")
    def tricc_operation_fhirpath_min(self, ref_expressions, original_references=None):
        raise NotImplementedError("MIN is not supported by FHIRPath 2.0 — use CQL instead")

    @not_implemented(TriccOperator.MAX, context="inline")
    def tricc_operation_fhirpath_max(self, ref_expressions, original_references=None):
        raise NotImplementedError("MAX is not supported by FHIRPath 2.0 — use CQL instead")

    @not_implemented(TriccOperator.SUM, context="inline")
    def tricc_operation_fhirpath_sum(self, ref_expressions, original_references=None):
        raise NotImplementedError("SUM is not supported by FHIRPath 2.0 — use CQL instead")

    @not_implemented(TriccOperator.AGE_DAY, context="inline")
    def tricc_operation_fhirpath_age_day(self, ref_expressions, original_references=None):
        raise NotImplementedError("AGE_DAY is not supported by FHIRPath 2.0 — use CQL instead")

    @not_implemented(TriccOperator.AGE_MONTH, context="inline")
    def tricc_operation_fhirpath_age_month(self, ref_expressions, original_references=None):
        raise NotImplementedError("AGE_MONTH is not supported by FHIRPath 2.0 — use CQL instead")

    @not_implemented(TriccOperator.AGE_YEAR, context="inline")
    def tricc_operation_fhirpath_age_year(self, ref_expressions, original_references=None):
        raise NotImplementedError("AGE_YEAR is not supported by FHIRPath 2.0 — use CQL instead")

    @not_implemented(TriccOperator.FORMAT_DATE, context="inline")
    def tricc_operation_fhirpath_format_date(self, ref_expressions, original_references=None):
        raise NotImplementedError("FORMAT_DATE is not supported by FHIRPath 2.0 — use CQL instead")

    # ============================================================
    # CASTING & CONVERSION
    # ============================================================
    @implements(TriccOperator.CAST_NUMBER, context="inline")
    def tricc_operation_fhirpath_cast_number(self, ref_expressions, original_references=None):
        src = original_references[0] if original_references else None
        if self._operation_returns_boolean(src):
            return f"iif({ref_expressions[0]}, 1, 0)"
        return f"{ref_expressions[0]}.toDecimal()"

    @implements(TriccOperator.CAST_INTEGER, context="inline")
    def tricc_operation_fhirpath_cast_integer(self, ref_expressions, original_references=None):
        src = original_references[0] if original_references else None
        if self._operation_returns_boolean(src):
            return f"iif({ref_expressions[0]}, 1, 0)"
        return f"{ref_expressions[0]}.toInteger()"

    @implements(TriccOperator.CAST_DATE, context="inline")
    def tricc_operation_fhirpath_cast_date(self, ref_expressions, original_references=None):
        return f"({ref_expressions[0]}.toDate())"

    @implements(TriccOperator.CAST_STRING, context="inline")
    def tricc_operation_fhirpath_cast_string(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]}.toString()"

    @implements(TriccOperator.CAST_BOOLEAN, context="inline")
    def tricc_operation_fhirpath_cast_boolean(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]}.toBoolean()"

    @implements(TriccOperator.DATETIME_TO_DECIMAL, context="inline")
    def tricc_operation_fhirpath_datetime_to_decimal(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]}.toDecimal()"
    # For any other fhirpath_* not explicitly defined above, the fallback in
    # get_tricc_operation_expression_fhirpath will call the CQL handler directly.
    # Per-operand .first() wrapping has already been applied before reaching here.

    # ---------------------------------------------------------------------------
    # Validation (implements the abstract method from BaseOutPutStrategy)
    # ---------------------------------------------------------------------------

    def validate(self):
        """Basic structural validation of the generated FHIR resources.

        Logs counts and emits warnings when the export is obviously incomplete
        (the current state of the FHIRStrategy implementation).
        """
        q_count = len(self.questionnaires)
        cql_count = len(self.cql_libraries)
        fml_count = len(self.fml_mappings)
        lib_count = len(getattr(self, "cql_defines", {}))

        logger.info(
            f"FHIRStrategy validate: questionnaires={q_count}, "
            f"cql_libraries={cql_count}, fml_mappings={fml_count}, "
            f"cql_defines={lib_count}"
        )

        if q_count == 0:
            logger.warning("FHIRStrategy: No questionnaires were generated")
        if cql_count == 0 and not self.cql_defines:
            logger.warning(
                "FHIRStrategy: No CQL libraries generated (calculate / complex "
                "relevance logic not yet implemented in this strategy)"
            )
        if fml_count == 0:
            logger.warning("FHIRStrategy: No FML/StructureMap mappings generated")

        leftover = 0
        for q in (self.questionnaires or {}).values():
            leftover += strip_illegal_initials(q.get("item"))
        if leftover:
            logger.error(
                "FHIRStrategy: %s group/display item(s) still had illegal "
                "initial/initialExpression after sanitizer (SDC + openSRP $populate)",
                leftover,
            )

        self._validate_answer_references()

        # Future: add deeper checks (linkId uniqueness, expression syntax, etc.)
        logger.info("FHIRStrategy: basic validation complete")

    @staticmethod
    def _index_item_types(items, bucket: Dict[str, str]) -> None:
        """Collect ``linkId`` -> FHIR item type for every item, nested ones included."""
        for item in items or []:
            link_id = item.get("linkId")
            if link_id:
                bucket[link_id] = item.get("type")
            FHIRStrategy._index_item_types(item.get("item"), bucket)

    @staticmethod
    def _questionnaire_expressions(items, found=None) -> List[Tuple[str, str]]:
        """Every ``(carrier linkId, expression)`` pair on a Questionnaire item tree."""
        found = [] if found is None else found
        for item in items or []:
            link_id = item.get("linkId") or "?"
            for extension in item.get("extension") or []:
                expression = (extension.get("valueExpression") or {}).get("expression")
                if isinstance(expression, str):
                    found.append((link_id, expression))
            FHIRStrategy._questionnaire_expressions(item.get("item"), found)
        return found

    def _validate_answer_references(self) -> int:
        """Warn when an expression reads ``.answer`` of an item that has none.

        Standing guard for ``fix/20260828-answer-reference-on-non-answerable-node.md``:
        ``group`` and ``display`` items carry no ``answer``, so such a path yields an
        empty collection and the expression evaluates false for the life of the form -
        silently, since the FHIRPath itself stays valid. A linkId absent from this
        Questionnaire is *not* flagged: ``%resource.repeat(item)`` paths deliberately
        reach items that live elsewhere.

        Returns:
            Number of offending ``.answer`` references found.
        """
        offenders = 0
        for segment, questionnaire in (self.questionnaires or {}).items():
            item_types: Dict[str, str] = {}
            self._index_item_types(questionnaire.get("item"), item_types)
            for carrier, expression in self._questionnaire_expressions(questionnaire.get("item")):
                for target in dict.fromkeys(_ANSWER_LINK_ID_IN_EXPRESSION.findall(expression)):
                    if item_types.get(target) in self._NON_ANSWERABLE_FHIR_TYPES:
                        offenders += 1
                        logger.error(
                            "FHIRStrategy: '%s' (%s) reads .answer of '%s', which is a %s item "
                            "and has none - the expression can never be true",
                            carrier,
                            segment,
                            target,
                            item_types.get(target),
                        )
        return offenders


_CQL_SYSTEM_TYPES = {
    "boolean": "Boolean",
    "integer": "Integer",
    "decimal": "Decimal",
    "quantity": "Decimal",
    "string": "String",
    "text": "String",
    "coded": "String",
    "code": "String",
    "date": "Date",
    "datetime": "DateTime",
}


def _cql_type(type_text) -> str:
    """A parameter or return type as a CQL type (``integer`` -> ``Integer``; CQL kept as written)."""
    if not type_text:
        return "Any"
    return _CQL_SYSTEM_TYPES.get(str(type_text).lower(), str(type_text))
