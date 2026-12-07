import logging
from tricc_oo.converters.utils import clean_name, xpath_literal
from tricc_oo.models.tricc import TriccNodeSelectOption, TRICC_TRUE_VALUE, TRICC_FALSE_VALUE, TriccNodeActivity
from tricc_oo.converters.fhir.populate_helper import populate_uses_inputs_group
from tricc_oo.models.calculate import TriccNodePopulate
from tricc_oo.models.base import TriccNodeBaseModel, TriccStatic, TriccReference, get_repeat

# from babel import _

# TRICC_SELECT_MULTIPLE_CALC_EXPRESSION = "count-selected(${{{0}}}) - number(selected(${{{0}}},'opt_none'))"
# TRICC_SELECT_MULTIPLE_CALC_NONE_EXPRESSION = "selected(${{{0}}},'opt_none')"
# TRICC_CALC_EXPRESSION = "${{{0}}}>0"
# TRICC_CALC_NOT_EXPRESSION = "${{{0}}}=0"
# TRICC_EMPTY_EXPRESSION = "coalesce(${{{0}}},'') != ''"
# TRICC_SELECTED_EXPRESSION = 'selected(${{{0}}}, "{1}")'
# TRICC_SELECTED_NEGATE_EXPRESSION = 'count-selected(${{{0}}})>0 and not(selected(${{{0}}}, "{1}"))'
# TRICC_REF_EXPRESSION = "${{{0}}}"
TRICC_NEGATE = "not({})"
# TRICC_NUMBER = "number({})"
# TRICC_AND_EXPRESSION = '{0} and {1}'
VERSION_SEPARATOR = "_Vv_"
INSTANCE_SEPARATOR = "_Ii_"
REPEAT_SEPARATOR = "_Rr_"
BOOLEAN_MAP = {
    str(TRICC_TRUE_VALUE): 1,
    str(TRICC_FALSE_VALUE): 0,
}


logger = logging.getLogger("default")

# gettext language dict {'code':gettext}


def _concept_export_base_name(node, replace_dots=True):
    """Build the concept base name, including repeat suffix when repeat > 1.

    repeat < 1 (history / non-repeated slots) and the default repeat=1 are not
    serialised into the export name.
    """
    name = node.name
    repeat = get_repeat(node)
    if repeat is not None and repeat > 1:
        name = name + REPEAT_SEPARATOR + str(repeat)
    return clean_name(name, replace_dots=replace_dots)


def get_export_name(node, replace_dots=True):
    if hasattr(node, 'export_name') and node.export_name is not None:
        return node.export_name
    elif isinstance(node, bool):
        return BOOLEAN_MAP[str(TRICC_TRUE_VALUE)] if node else BOOLEAN_MAP[str(TRICC_FALSE_VALUE)]
    elif isinstance(node, TriccReference):
        logger.warning(f"Reference {node.value} use in export, bad serialization probable")
        return str(node.value)
    elif isinstance(node, (str, TriccStatic, TriccNodeSelectOption)):
        if isinstance(node, TriccNodeSelectOption):
            value = node.name
        elif isinstance(node, TriccStatic):
            value = node.value
            if isinstance(value, TriccNodeSelectOption):
                value = value.name
        else:
            value = node
        if isinstance(value, bool):  # or r.value in ('true', 'false')
            export_name = BOOLEAN_MAP[str(TRICC_TRUE_VALUE)] if value else BOOLEAN_MAP[str(TRICC_FALSE_VALUE)]
        elif value == TRICC_TRUE_VALUE:
            export_name = BOOLEAN_MAP[str(TRICC_TRUE_VALUE)]
        elif value == TRICC_FALSE_VALUE:
            export_name = BOOLEAN_MAP[str(TRICC_FALSE_VALUE)]
        elif value == '$this':
            export_name = '.'
        elif isinstance(value, str) and not isinstance(node, str):
            export_name = xpath_literal(value)
        else:
            export_name = value
        if hasattr(node, 'export_name'):
            node.export_name = export_name
        return export_name
    elif not hasattr(node, 'export_name'):
        return node
    else:
        node.gen_name()
        if isinstance(node, TriccNodeActivity) and getattr(node, 'instance', 1) > 1:
            node.export_name = clean_name(
                node.name + INSTANCE_SEPARATOR + str(node.instance),
                replace_dots=replace_dots,
            )
        elif isinstance(node, TriccNodeSelectOption):
            node.export_name = node.name
        elif node.last is False:
            node.export_name = _concept_export_base_name(node, replace_dots) + VERSION_SEPARATOR + str(node.version)
            node.export_name = clean_name(node.export_name, replace_dots=replace_dots)
        elif isinstance(node, TriccNodePopulate) and (
            populate_uses_inputs_group(node) or getattr(node, "context", None) == "encounter"
        ):
            # The inputs-group field is named after the source document field, so the
            # value needs a second, distinct name to be referenced from the survey
            # (fix/20260821-merge-input-into-populate.md). An encounter read keeps that name
            # when it is read from the contact summary (a form not opened from a task), so it
            # never meets a built-in field such as ``data_load``
            # (feature/20261207-cht-populate-by-start.md).
            node.export_name = clean_name("load." + node.name, replace_dots=replace_dots)
        else:
            node.export_name = _concept_export_base_name(node, replace_dots)
        return node.export_name


def get_list_names(list):
    names = []
    for elm in list:
        if issubclass(elm.__class__, TriccNodeBaseModel):
            names.append(get_export_name(elm))
        elif isinstance(elm, str):
            names.append(elm)
    return names
