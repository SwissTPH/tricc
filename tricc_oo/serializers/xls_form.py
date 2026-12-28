import logging
import hashlib

# from bs4 import BeautifulSoup
from tricc_oo.converters.tricc_to_xls_form import (
    get_export_name, BOOLEAN_MAP,
)
from tricc_oo.visitors.text_injection import serialize_injection_for_js_text
from tricc_oo.models.lang import SingletonLangClass
from tricc_oo.serializers.xls_form_translations import MORE_INFO_TEXT_USES, remember_row
from tricc_oo.converters.utils import clean_name, remove_html, remove_html_full, generate_id
from tricc_oo.converters.fhir.populate_helper import is_derived_populate
from tricc_oo.models.base import (
    TriccOperator,
    TriccOperation, TriccNull, TriccStatic, TriccReference, and_join, TriccNodeType, TriccGroup, branch_values,
    expression_structural_key,
)
from tricc_oo.text.model import TriccText
from tricc_oo.models.calculate import (
    TriccNodeDisplayCalculateBase,
    TriccNodeCalculate
)
from tricc_oo.models.tricc import (
    TriccNodeBaseModel, TriccNodeSelectMultiple, TriccNodeSelectOption,
    TriccNodeSelectOne,
    TriccNodeSelectNotAvailable,
    TriccNodeSelect,
    TriccNodeMoreInfo,
    TriccNodeDisplayModel,
    TriccNodeAcceptDiagnostic,
    TriccNodeNote,
)

from typing import Dict
from tricc_oo.visitors.tricc import (
    is_ready_to_process,
    process_reference,
    add_calculate,
    get_applicability_expression,
    get_prev_instance_skip_expression,
    get_process_skip_expression,
    process_operation_reference,
    serialize_display_relevance,
    is_display_skip_widget,
)

logger = logging.getLogger("default")

langs = SingletonLangClass()
TRICC_CALC_EXPRESSION = "${{{0}}}>0"


def _printed_relevance_string(strategy, node, processed_nodes, process=None, **kwargs):
    """Survey relevant for a capture/note: arrival NAND already-captured."""
    if process is not None and "process" not in kwargs:
        kwargs = {**kwargs, "process": process}
    if not is_display_skip_widget(node):
        return get_xfrom_trad(strategy, node, "relevance", SURVEY_MAP)
    expression = serialize_display_relevance(node, processed_nodes)
    if expression is None or expression is True or expression == TriccStatic(True):
        return get_xfrom_trad(strategy, node, "relevance", SURVEY_MAP)
    resolved = process_operation_reference(
        expression,
        node,
        processed_nodes=processed_nodes,
        calculates=kwargs.get("calculates", None),
        used_calculates=kwargs.get("used_calculates", None),
        replace_reference=True,
        warn=False,
        codesystems=kwargs.get("codesystems", None),
    ) or expression
    if isinstance(resolved, (TriccOperation, TriccStatic, TriccReference, TriccNull)):
        return strategy.get_tricc_operation_expression(resolved)
    return get_xfrom_trad(strategy, node, "relevance", SURVEY_MAP)


def display_colour(strategy) -> bool:
    """Whether ``strategy`` keeps text colours in its display columns (``<span style="color: …">``,
    CHT); ODK drops them (feature/20261218-cht-label-colour.md)."""
    return bool(getattr(strategy, "display_text_colour", False))


def extract_help_title(help_message, colour=False):
    """
    Extract title from help message if it starts with [title].
    Returns (title, stripped_help_message) or (None, help_message)

    ``colour`` (CHT): a help without a title keeps its colours as inline
    ``<span style="color: …">`` (feature/20261218-cht-label-colour.md).
    """
    if help_message is None:
        return None, None
    if not isinstance(help_message, str):
        if colour:
            coloured = serialize_injection_for_js_text(help_message, colour=True)
            if not remove_html_full(coloured).lstrip("*").startswith("["):
                return None, coloured
        help_message = serialize_injection_for_js_text(help_message)
    if help_message and isinstance(help_message, str) and remove_html_full(help_message).startswith('**[') or remove_html_full(help_message).startswith('['):
        if remove_html_full(help_message).startswith('**['):
            end = remove_html_full(help_message).find(']**')
            bold = True
        else:
            bold = False
            end = remove_html_full(help_message).find(']')
        if end != -1:
            if bold: 
                title = remove_html_full(help_message)[3:end]
            else:
                title = remove_html_full(help_message)[1:end]
            stripped_help = remove_html_full(help_message)[end+1:].strip()
            return title, remove_html(stripped_help)
    return None, remove_html(help_message)


def get_export_group_name(in_node): return f"gcalc_{get_export_name(in_node)}"

def get_export_group_required(in_node): return in_node.relevance  and in_node.relevance != TriccStatic(True)

def start_group(
    strategy,
    cur_group,
    groups,
    df_survey,
    df_calculate,
    processed_nodes,
    process,
    relevance=False,
    **kwargs,
):
    name = get_export_name(cur_group)

    if name in groups:
        groups[name] += 1
        name = name + "_" + str(groups[name])

    else:
        groups[name] = 0
    relevance_requested = relevance
    relevance = relevance and cur_group.relevance is not None and cur_group.relevance != ""
    past_instances = len(getattr(cur_group.base_instance, "instances", []))
    group_calc_required = get_export_group_required(cur_group)
    calc = None
    if group_calc_required and len(df_calculate[df_calculate["name"] == get_export_group_name(cur_group)]) == 0:

        calc = TriccNodeCalculate(
            id=generate_id(get_export_group_name(name)),
            group=cur_group.group,
            activity=cur_group.activity,
            name=get_export_group_name(name),
            expression=cur_group.relevance
        )

        if calc not in cur_group.activity.calculates:
            process_reference(
                calc,
                processed_nodes,
                calculates=kwargs.get('calculates', None),
                used_calculates=kwargs.get('used_calculates', None),
                replace_reference=True,
                warn=False,
                codesystems=kwargs.get('codesystems', None)
            )
            cur_group.activity.calculates.append(calc)
            cur_group.activity.nodes[calc.id] = calc
            processed_nodes.add(calc)

        cur_group.relevance = TriccOperation(
                TriccOperator.ISTRUE,
                [calc]
            )

    relevance_expression = cur_group.relevance
    if isinstance(cur_group, TriccGroup):
        # a group of questions inside an activity: shown only with its activity, whose group
        # relevance was computed when the activity's own group started
        activity_relevance = getattr(strategy, "_activity_group_relevance", {}).get(id(cur_group.activity))
        if isinstance(activity_relevance, (TriccOperation, TriccReference)):
            relevance_expression = (
                and_join([activity_relevance, relevance_expression]) if relevance_expression else activity_relevance
            )
            relevance = relevance_requested
    else:
        relevance_expression = get_applicability_expression(cur_group, processed_nodes, process, relevance_expression)
        relevance_expression = get_prev_instance_skip_expression(
            cur_group, processed_nodes, process, relevance_expression
        )
        if relevance and relevance_expression is not None:
            if not hasattr(strategy, "_activity_group_relevance"):
                strategy._activity_group_relevance = {}
            strategy._activity_group_relevance.setdefault(id(cur_group), relevance_expression)
    relevance_expression = get_process_skip_expression(cur_group, processed_nodes, process, relevance_expression)

    if not relevance:
        relevance_expression_str = ""
    elif isinstance(relevance_expression, (TriccOperation, TriccReference, TriccStatic, TriccNull)):
        relevance_expression = process_operation_reference(
            relevance_expression,
            cur_group,
            processed_nodes=processed_nodes,
            calculates=kwargs.get('calculates', None),
            used_calculates=kwargs.get('used_calculates', None),
            replace_reference=True,
            warn=False,
            codesystems=kwargs.get('codesystems', None),
        ) or relevance_expression
        if relevance_expression:
            relevance_expression_str = strategy.get_tricc_operation_expression(relevance_expression)

    # group
    values = []
    for column in SURVEY_MAP:
        if column == "type":
            values.append("begin group")
        elif column == "name":
            values.append(name)
        elif column == "appearance":
            values.append("field-list")
        elif column == "relevance":
            if relevance_expression is True:
                values.append("")
            else:
                values.append(relevance_expression_str)

        else:
            values.append(get_xfrom_trad(strategy, cur_group, column, SURVEY_MAP))
    df_survey.loc[len(df_survey)] = values

    # calc
    if calc and len(df_calculate[df_calculate["name"] == get_export_group_name(name)]) == 0:
        calc_values = []
        for column in SURVEY_MAP:
            if column == "type":
                calc_values.append("calculate")
            elif column == "name":
                value = get_export_name(calc)
                calc_values.append(value)
            elif column == "calculation":
                calc_values.append(f"number({strategy.get_tricc_operation_expression(calc.expression)})")
            elif column == "relevance":
                calc_values.append("")
            else:
                calc_values.append(get_xfrom_trad(strategy, cur_group, column, SURVEY_MAP))

        df_calculate.loc[len(df_calculate)] = calc_values


# def add_background_color(input_string, color):
#     """
#     Adds a background color to an HTML string or wraps a plain string in a <p> tag with the background color.

#     Args:
#         input_string (str): The input string, either plain text or HTML.
#         color (str): The background color to apply (e.g., 'yellow', '#ffcc00').

#     Returns:
#         str: The resulting HTML string with the background color applied.
#     """
#     if not input_string:
#         return input_string
#     # Parse the input string using BeautifulSoup
#     soup = BeautifulSoup(input_string, 'html.parser')

#     # Check if the input is already an HTML structure
#     if soup.find():  # If there are any tags in the input
#         # Add the background color to the root element's style attribute
#         root = soup.find()  # Get the first (root) element
#         existing_style = root.get('style', '')
#         root['style'] = f"{existing_style} background-color: {color};".strip()
#     else:
#         # Wrap the plain text in a <p> tag with the background color
#         soup = BeautifulSoup(f'<p style="background-color: {color};">{input_string}</p>', 'html.parser')

#     return str(soup)


def end_group(strategy, cur_group, groups, df_survey, **kwargs):
    values = []
    for column in SURVEY_MAP:
        if column == "type":
            values.append("end group")
        elif column == "relevance":
            values.append("")
        elif column in ("name"):
            value = get_attr_if_exists(strategy, cur_group, column, SURVEY_MAP)

            if get_export_name(cur_group) in groups:
                value = value + "_" + str(groups[get_export_name(cur_group)]) + "_end"
            values.append(value)
        else:
            values.append(get_xfrom_trad(strategy, cur_group, column, SURVEY_MAP))
    df_survey.loc[len(df_survey)] = values

    # waltk thought the node,
    # if node has group, open the group (and parent group)
    # check process the next_node with the same group first, then process the other

    # if node has another group (not current) close the group
    # if node is an activity close  the group

    # during tricc object building/ or par of the stategy
    # static calculte node with same name:
    # follow same approach as the dynamic
    # if reference not in used_saves
    #   , then create calculate node reference_1 # and save is used_saves 'reference' : 1
    # else create calculate node reference_(used_saves['reference']+1) # and update used_saves['reference'] += 1
    # once done, walkthrough again and remame
    # reference_(used_saves['reference']) to reference and create the other save


ODK_TRICC_TYPE_MAP = {
    "note": "note",
    "calculate": "calculate",
    "select_multiple": "select_multiple",
    "select_one": "select_one",
    "decimal": "decimal",
    "quantity": "decimal",  #: the number; its unit is in the label
    "integer": "integer",
    "text": "text",
    "rhombus": "calculate",
    "factor": "calculate",
    "goto": "",  #: start the linked activity within the target activity
    "start": "",
    "activity_start": "calculate",
    "link_in": "",
    "link_out": "",
    "count": "calculate",
    "trigger": "trigger",
    "add": "calculate",
    "container_hint_media": "",
    "activity": "",
    "select_option": "",
    "hint": "",
    "help": "",
    "exclusive": "calculate",
    "end": "calculate",
    "activity_end": "calculate",
    "edge": "",
    "page": "",
    "bridge": "calculate",
    "date": "date",
    "diagnosis": "calculate",
    "proposed_diagnosis": "calculate",
    "input": "",
    "populate": "calculate",
}

GROUP_TRICC_TYPE = [TriccNodeType.page, TriccNodeType.activity, TriccNodeType.segment]

SURVEY_MAP = {
    "type": ODK_TRICC_TYPE_MAP,
    "name": "name",
    **langs.get_trads_map("label"),
    **langs.get_trads_map("hint"),
    **langs.get_trads_map("help"),
    "default": "default",
    "appearance": "appearance",
    "constraint": "constraint",
    **langs.get_trads_map("constraint_message"),
    "relevance": "relevance",
    "disabled": "disabled",
    "required": "required",
    **langs.get_trads_map("required_message"),
    "read only": "read only",
    "calculation": "expression",
    "trigger": "trigger",
    "repeat_count": "repeat_count",
    "media::image": "image",
    "choice_filter": "",
}
CHOICE_MAP = {
    "list_name": "list_name",
    "value": "name",
    **langs.get_trads_map("label"),
    "media::image": "image",
    "choice_filter": "",
}

TRAD_MAP = ["label", "constraint_message", "required_message", "hint", "help"]

#: calls whose result is empty when nothing matches or an argument is empty: a decision table
#: (DMN, kept DMN_CALL, rendered inline, from an instance or as a CHT extension-lib call), a
#: calculate function (kept FUNCTION_CALL) and a function called as written (NATIVE)
EMPTY_RESULT_CALLS = (
    TriccOperator.DMN,
    TriccOperator.DMN_CALL,
    TriccOperator.FUNCTION_CALL,
    TriccOperator.NATIVE,
)


def may_be_empty(expr) -> bool:
    """True when the XPath value of ``expr`` can be empty (fix/20261209-mixed-branch-types.md §6).

    Empty: ``null`` and ``''``; a call (``EMPTY_RESULT_CALLS``); an ``if`` / ``ifs`` / ``case``
    with such a branch, or with no ``else`` (it gives ``''``). ``number('')`` is NaN while ``''``
    stays empty, so a numeric calculate that may be empty is not cast with ``number()``.

    Args:
        expr: an operation, a literal, ``null``, a reference or a node.

    Returns:
        bool: whether the value can be empty.
    """
    if expr is None or isinstance(expr, TriccNull):
        return True
    if isinstance(expr, TriccStatic):
        return expr.value is None or expr.value == ""
    inner = getattr(expr, "expression", None)
    if isinstance(inner, TriccOperation) and inner.operator == TriccOperator.FUNCTION_CALL:
        return True  # the hidden calculate of a function call (feature/20261227-function-bodies.md)
    if not isinstance(expr, TriccOperation):
        return False
    if expr.operator in EMPTY_RESULT_CALLS:
        return True
    if expr.operator == TriccOperator.PARENTHESIS:
        return any(may_be_empty(r) for r in expr.reference or [])
    if expr.operator == TriccOperator.IF:
        return len(expr.reference or []) < 3 or any(may_be_empty(b) for b in branch_values(expr))
    if expr.operator in (TriccOperator.IFS, TriccOperator.CASE):
        refs = list(expr.reference or [])
        if expr.operator == TriccOperator.CASE and refs and not isinstance(refs[0], list):
            refs = refs[1:]
        no_else = all(isinstance(r, list) for r in refs)
        return no_else or any(may_be_empty(b) for b in branch_values(expr))
    return False


def get_xfrom_trad(strategy, node, column, mapping, clean_html=False):
    arr = column.split("::")
    new_column = arr[0] if arr[0] != "media" else "::".join(arr[0:2])
    trad = arr[-1] if new_column != column else None
    value = get_attr_if_exists(strategy, node, new_column, mapping)
    if (
        (issubclass(node.__class__, TriccNodeDisplayCalculateBase) or is_derived_populate(node))
        and column == "calculation"
        and isinstance(value, str)
        and not (value.startswith("number") or value.startswith("round"))
        and getattr(node, "expression", None)
        and node.expression.get_datatype() in ("number", "boolean")
        and not (
            # number('') is NaN, '' stays empty: a number that may be empty is not cast
            # (fix/20261209-mixed-branch-types.md §6); number() of a boolean is never NaN
            node.expression.get_datatype() == "number"
            and may_be_empty(gated_calculation(node, node.expression))
        )
    ):
        value = f"number({value})" if str(value) not in ["0", "1"] else value
    # ODK/CHT display columns: TriccText / leftover CONCATENATE → "text ${export} text"
    _display_types = (TriccOperation, TriccReference, TriccStatic, TriccText)
    if new_column in TRAD_MAP and isinstance(value, _display_types):
        value = serialize_injection_for_js_text(value, get_export_name, display_colour(strategy))
    elif new_column in TRAD_MAP and isinstance(value, dict):
        value = {
            k: (
                serialize_injection_for_js_text(v, get_export_name, display_colour(strategy))
                if isinstance(v, _display_types)
                else v
            )
            for k, v in value.items()
        }
    if clean_html and isinstance(value, str):
        value = remove_html(value)
    if new_column == "hint":
        if isinstance(value, str):
            value = remove_html_full(value)
        elif isinstance(value, dict):
            value = {
                key: remove_html_full(entry) if isinstance(entry, str) else entry
                for key, entry in value.items()
            }
    if new_column == "label" and not value and isinstance(node, TriccNodeSelectNotAvailable):
        # the box text is on its option; the question has none
        value = strategy.get_empty_label()
    if new_column in TRAD_MAP:
        value = langs.get_trads(value, trad=trad)
    elif column == "appearance":
        if (
            isinstance(node, TriccNodeSelect)
            and len(node.options) > 13
            and not any(o.image or o.hint for o in node.options.values())
        ):
            value = "autocomplete"
        elif isinstance(node, TriccNodeNote) and "countdown-timer" in node.name:
            value = "countdown-timer"
    elif column == "appearance" and isinstance(node, TriccNodeAcceptDiagnostic) and node.severity and not value:
        if node.severity == "severe":
            value = "severe"
        elif node.severity == "moderate":
            value = "moderate"
        elif node.severity == "light":
            value == "light"

    return value


def gen_operation_hash(op):
    if op:
        h = hashlib.blake2b(digest_size=6)
        h.update(str(op).encode("utf-8"))
        return h.hexdigest()


def _has_condition(relevance):
    return bool(relevance) and relevance != TriccStatic(True)


def option_filter_fingerprint(option):
    """Fingerprint of a select option's condition, written in the choices ``choice_filter`` column.

    It hashes the name-only structure of the condition (``expression_structural_key`` with
    ``name_only=True``, the key behind ``TriccOperation.origin_signature``): references count by
    node name, not by node, so every instance of a repeated activity gets the same fingerprint for
    the same authored condition. They share one choice list; each question row still pairs the
    fingerprint with its own instance's condition (see ``generate_choice_filter``). Options with the
    same condition share a fingerprint. blake2b, not ``hash()``, so the value is stable across builds.
    """
    if not _has_condition(option.relevance):
        return None
    h = hashlib.blake2b(digest_size=6)
    h.update(repr(expression_structural_key(option.relevance, name_only=True)).encode("utf-8"))
    return h.hexdigest()


def generate_choice_filter(strategy, node):
    if isinstance(node, TriccNodeSelectOption):
        return option_filter_fingerprint(node)
    if not isinstance(node, (TriccNodeSelectMultiple, TriccNodeSelectOne)):
        return
    relevances = {}
    for o in node.options.values():
        if _has_condition(o.relevance):
            key = option_filter_fingerprint(o)
            if key not in relevances:
                relevances[key] = o.relevance
    if relevances:
        basic = "string-length(choice_filter)=0"
        # TODO remove when the bug regarding filter + image will be fixed
        if any(i.image is not None for i in node.options.values()):
            basic = TriccOperation(TriccOperator.AND, ["string-length(choice_filter)=0", node.relevance])

        choice_filter = TriccOperation(TriccOperator.OR, [basic])
        for k, op in relevances.items():
            choice_filter.append(
                and_join(
                    [
                        TriccOperation(
                            TriccOperator.EQUAL,
                            [
                                "choice_filter",
                                TriccStatic(k),
                            ],
                        ),
                        op,
                    ]
                )
            )
        return strategy.get_tricc_operation_expression(choice_filter)


def _empty_calculation_default(node, column):
    """Default for a `calculation` cell the graph could not fill.

    ODK rejects an empty `calculation` on a `calculate` row, and dropping the row
    instead would break every `${name}` reference to it, so an underivable calculate
    serialises as `1` (the visitor no longer injects a constant of its own — see
    fix/20260821-output-pass-calculate-readiness.md).
    """
    if column != "calculation":
        return ""
    tricc_type = getattr(node, "tricc_type", None)
    if ODK_TRICC_TYPE_MAP.get(tricc_type) == "calculate":
        return "1"
    return ""


def gated_calculation(node, value):
    """The calculation of a node without previous node, gated by its applicability.

    Boolean value and applicability: ``applicability and value``; otherwise
    ``if(applicability, value, false() or '')``. Any other node or value: unchanged.
    """
    if (
        len(getattr(node, "prev_nodes", None) or []) == 0
        and value
        and isinstance(
            getattr(node, "applicability", None),
            (TriccOperation, TriccStatic, TriccReference, TriccNull),
        )
    ):
        if value.get_datatype() == "boolean" and node.applicability.get_datatype() == "boolean":
            return and_join([node.applicability, value])
        return TriccOperation(
            TriccOperator.IF,
            [
                node.applicability,
                value,
                (TriccStatic(False) if node.applicability.get_datatype() == "boolean" else TriccStatic("")),
            ],
        )
    return value


def get_attr_if_exists(strategy, node, column, map_array):
    if column in map_array:
        mapping = map_array[column]
        if isinstance(mapping, Dict) and getattr(node, "tricc_type", None) in map_array[column]:
            tricc_type = map_array[column][node.tricc_type]
            if tricc_type[:6] == "select":
                return tricc_type + " " + node.list_name
            else:
                return tricc_type
        elif hasattr(node, map_array[column]):
            value = getattr(node, map_array[column])
            if column == "calculation":
                value = gated_calculation(node, value)
            if column == "name":
                if issubclass(value.__class__, (TriccNodeBaseModel)):
                    return get_export_name(value)
                else:
                    return get_export_name(node)
            # convert value to boolean
            if column == "value" and str(value) in BOOLEAN_MAP:
                return BOOLEAN_MAP[str(value)]

            elif isinstance(value, (TriccOperation, TriccStatic, TriccReference, TriccNull)):
                # Display text (label/hint/help/messages): ODK ${export} form, not concat()
                if column in TRAD_MAP:
                    return serialize_injection_for_js_text(value, get_export_name, display_colour(strategy))
                if column == "calculation" and hasattr(strategy, "value_owner"):
                    # `.` in this cell is `node` itself (fix/20261209-cht-calculate-inherited-value.md)
                    with strategy.value_owner(node):
                        return strategy.get_tricc_operation_expression(value)
                expression = strategy.get_tricc_operation_expression(value)
                return expression
            elif isinstance(value, TriccNodeBaseModel) and column in TRAD_MAP:
                return serialize_injection_for_js_text(value, get_export_name, display_colour(strategy))
            elif isinstance(value, TriccNodeBaseModel):
                # Bare field references (e.g. after coalesce simplification) must become
                # XPath, not get_name() debug strings (breaks pyxform setvalue value=).
                return strategy.get_tricc_operation_operand(value)
            elif isinstance(value, dict) and column in TRAD_MAP:
                return {
                    k: (
                        serialize_injection_for_js_text(v, get_export_name, display_colour(strategy))
                        if isinstance(v, (TriccOperation, TriccStatic, TriccReference, TriccNodeBaseModel))
                        else v
                    )
                    for k, v in value.items()
                }
            elif isinstance(value, TriccText) and column in TRAD_MAP and display_colour(strategy):
                # same text as str(value), with its colours kept (feature/20261218-cht-label-colour.md)
                return serialize_injection_for_js_text(value, colour=True)
            elif value is not None:
                return str(value) if not isinstance(value, dict) else value
            else:
                return _empty_calculation_default(node, column)
        elif column == "choice_filter":
            return generate_choice_filter(strategy, node)

        else:
            return ""
    elif hasattr(node, column) and getattr(node, column) is not None:
        value = getattr(node, column)
        if column in TRAD_MAP and isinstance(
            value, (TriccOperation, TriccStatic, TriccReference, TriccNodeBaseModel)
        ):
            return serialize_injection_for_js_text(value, get_export_name, display_colour(strategy))
        if isinstance(value, TriccText) and column in TRAD_MAP and display_colour(strategy):
            return serialize_injection_for_js_text(value, colour=True)
        if isinstance(value, TriccNodeBaseModel):
            return strategy.get_tricc_operation_operand(value)
        return str(value) if not isinstance(value, dict) else value
    else:
        return ""


def get_more_info_select(strategy, base_name, relevance, counter):
    values = []
    for column in SURVEY_MAP:
        if column == "type":
            values.append("select_one more_info"+"_"+str(counter))
        elif column == "label":
            values.append(strategy.get_empty_label())
        elif column == "name":
            values.append(base_name + "_optin")
        elif column == "relevance":
            values.append(relevance)
        else:
            values.append(get_xfrom_trad(strategy, None, column, SURVEY_MAP))
    return values


def get_more_info_message(strategy, base_name, message):
    values = []
    for column in SURVEY_MAP:
        if column == "type":
            values.append("note")
        elif column == "name":
            values.append(base_name)
        elif column == "relevance":
            values.append(f"${{{base_name}_optin}} = 1")
        elif column.startswith("label"):
            arr = column.split("::")
            column = arr[0]
            trad = arr[1] if len(arr) == 2 else None
            values.append(langs.get_trads(message, trad=trad))
        else:
            values.append(get_xfrom_trad(strategy, None, column, SURVEY_MAP, clean_html=True))
    return values


def get_more_info_choice(strategy, counter,title=None):
    if title is None:
        title = "More information"
    values = []
    for column in CHOICE_MAP:
        if column == "list_name":
            values.append("more_info"+"_"+str(counter))
        elif column == "value":
            values.append("1")
        elif column.startswith("label"):
            arr = column.split("::")
            column = arr[0]
            trad = arr[1] if len(arr) == 2 else None
            values.append(langs.get_trads(title, trad=trad))
        else:
            values.append(get_xfrom_trad(strategy, None, column, CHOICE_MAP, True))
    return values


def inject_more_info(strategy, base_name, relevance, message, df_survey, df_choice, node=None):
    title, stripped_message = extract_help_title(message, display_colour(strategy))
    if node is not None:
        remember_row(strategy, ("survey", base_name), node, MORE_INFO_TEXT_USES)
    counter = len(df_choice[(df_choice["list_name"].str.startswith("more_info"))])
    df_survey.loc[len(df_survey)] = get_more_info_select(strategy, base_name, relevance, counter)
    df_survey.loc[len(df_survey)] = get_more_info_message(strategy, base_name, stripped_message)
    #I think this was here because previously we had only one general message for this type of questions right? like "more info"
    ##if len(df_choice[(df_choice["list_name"] == "more_info")]) == 0:
    df_choice.loc[len(df_choice)] = get_more_info_choice(strategy,counter, title)


def generate_xls_form_export(
    strategy,
    node,
    processed_nodes,
    stashed_nodes,
    df_survey,
    df_choice,
    df_calculate,
    cur_group,
    calculates,
    help_before=False,
    **kwargs,
):
    # check that all prev nodes were processed
    if is_ready_to_process(node, processed_nodes, strict=True) and process_reference(
        node,
        processed_nodes,
        calculates,
        replace_reference=False,
        codesystems=kwargs.get("codesystems", None),
    ):
        if node not in processed_nodes:
            if help_before and getattr(node, 'help', None):
                base_name=f"{get_export_name(node)}_more_info"
                inject_more_info(
                    strategy,
                    base_name,
                    _printed_relevance_string(strategy, node, processed_nodes, **kwargs),
                    node.help,
                    df_survey,
                    df_choice,
                    node=node)
            add_calculate(calculates, node)
            if node.group != cur_group and not isinstance(node, TriccNodeSelectOption):
                return False
            if kwargs.get("warn", True):
                logger.debug("printing node {}".format(node.get_name()))
            # clean stashed node when processed
            if node in stashed_nodes:
                stashed_nodes.remove(node)
                if kwargs.get("warn", True):
                    logger.debug("generate_xls_form_export: unstashing processed node{} ".format(node.get_name()))
            if is_derived_populate(node):
                # computed from the encounter reads: a calculate row, not an input
                # (feature/20261204-requires-derived-calculates.md)
                values = [
                    "calculate" if column == "type" else get_xfrom_trad(strategy, node, column, SURVEY_MAP)
                    for column in SURVEY_MAP
                ]
                if len(df_calculate[df_calculate.name == get_export_name(node)]) == 0:
                    df_calculate.loc[len(df_calculate)] = values
            elif issubclass(node.__class__, (TriccNodeDisplayCalculateBase, TriccNodeDisplayModel)):
                if isinstance(node, TriccNodeSelectOption):
                    values = []
                    for column in CHOICE_MAP:
                        values.append(get_xfrom_trad(strategy, node, column, CHOICE_MAP, True))
                    # add only if not existing
                    if (
                        len(
                            df_choice[
                                (df_choice["list_name"] == node.list_name)
                                & (df_choice["value"] == BOOLEAN_MAP.get(str(node.name), node.name))
                            ]
                        )
                        == 0
                    ):
                        df_choice.loc[len(df_choice)] = values
                        remember_row(
                            strategy,
                            ("choices", node.list_name, BOOLEAN_MAP.get(str(node.name), node.name)),
                            node,
                        )
                elif isinstance(node, TriccNodeMoreInfo):
                    inject_more_info(
                        strategy,
                        get_export_name(node),
                        _printed_relevance_string(
                            strategy, node.parent, processed_nodes, **kwargs
                        ),
                        node.label,
                        df_survey,
                        df_choice
                    )
                elif node.tricc_type in ODK_TRICC_TYPE_MAP and ODK_TRICC_TYPE_MAP[node.tricc_type] is not None:
                    if ODK_TRICC_TYPE_MAP[node.tricc_type] == "calculate":
                        values = []
                        for column in SURVEY_MAP:
                            value = get_xfrom_trad(strategy, node, column, SURVEY_MAP)
                            if (
                                column == "default"
                                and issubclass(node.__class__, TriccNodeDisplayCalculateBase)
                                and value == ""
                            ):
                                value = 0
                            values.append(value)
                        if len(df_calculate[df_calculate.name == get_export_name(node)]) == 0:
                            df_calculate.loc[len(df_calculate)] = values
                        else:
                            df_calculate.loc[len(df_calculate)] = values
                            logger.critical("name {} found twice".format(node.name))
                    elif ODK_TRICC_TYPE_MAP[node.tricc_type] != "":
                        values = []
                        for column in SURVEY_MAP:
                            if column == 'trigger' and isinstance(node.expression, TriccOperation):
                                values.append(strategy._get_trigger(node.expression) or "")
                            elif column == "relevance":
                                values.append(
                                    _printed_relevance_string(
                                        strategy, node, processed_nodes, **kwargs
                                    )
                                )
                            else:
                                values.append(get_xfrom_trad(strategy, node, column, SURVEY_MAP))
                        df_survey.loc[len(df_survey)] = values
                        remember_row(strategy, ("survey", get_export_name(node)), node)
                    else:
                        logger.warning("node {} have an unmapped type {}".format(node.get_name(), node.tricc_type))
                    
                else:
                    logger.warning("node {} have an unsupported type {}".format(node.get_name(), node.tricc_type))
            if not help_before and getattr(node, 'help', None):
                base_name=f"{get_export_name(node)}_more_info"
                inject_more_info(
                    strategy,
                    base_name,
                    _printed_relevance_string(strategy, node, processed_nodes, **kwargs),
                node.help,
                    df_survey,
                    df_choice,
                    node=node,
                )
            # continue walk °
            return True
    return False


def get_input_line(node, replace_dots=True):
    # label = langs.get_trads(node.label, force_dict=True)
    empty = langs.get_trads("", force_dict=True)
    return [
        "hidden",
        clean_name(node.name, replace_dots=True),
        *list(empty.values()),
        *list(empty.values()),  # hint
        *list(empty.values()),  # help
        "",  # default
        "hidden",  # 'appearance', clean_name
        "",  # 'constraint',
        *list(empty.values()),  # 'constraint_message'
        "",  # 'relevance'
        "",  # 'disabled'
        "",  # 'required'
        *list(empty.values()),  # 'required message'
        "",  # 'read only'
        "",
        "",  # 'expression'
        "",  # 'repeat_count'
        "",  # 'image'
        "",
    ]


def get_populate_calc_line(node, replace_dots=True):
    """CHT calculate row for a populate node (contact-summary context binding).

    Built from ``get_input_calc_line`` with only the calculation swapped: hand-written
    literal rows drifted out of sync with ``SURVEY_MAP`` (16 cells against 19), which
    made every CHT export containing a populate node raise
    ``ValueError: cannot set a row with mismatched columns``
    (fix/20260821-merge-input-into-populate.md).
    """
    from tricc_oo.converters.fhir.populate_helper import get_cht_contact_summary_expression

    row = get_input_calc_line(node, replace_dots=replace_dots)
    row[list(SURVEY_MAP).index("calculation")] = get_cht_contact_summary_expression(
        node, replace_dots=replace_dots
    )
    return row


def get_input_calc_line(node, replace_dots=True):
    # label = langs.get_trads(node.label, force_dict=True)
    empty = langs.get_trads("", force_dict=True)
    return [
        "calculate",
        get_export_name(node),
        *list(empty.values()),
        *list(empty.values()),  # hint
        *list(empty.values()),  # help
        "",  # default
        "",  # 'appearance', clean_name
        "",  # 'constraint',
        *list(empty.values()),  # 'constraint_message'
        "",  # 'relevance'
        "",  # 'disabled'
        "",  # 'required'
        *list(empty.values()),  # 'required message'
        "",  # 'read only'
        "../inputs/contact/" + clean_name(node.name, replace_dots=replace_dots),  # 'expression'
        "",
        "",  # 'repeat_count'
        "",  # 'image'
        "",  # choice filter
    ]
