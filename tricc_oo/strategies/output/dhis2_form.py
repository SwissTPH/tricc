import logging
import os
import json
import uuid
import string
from tricc_oo.visitors.calls import inline_function_call
from tricc_oo.visitors.tricc import (
    is_ready_to_process,
    process_reference,
    generate_base,
    generate_calculate,
    walktrhough_tricc_node_processed_stached,
    check_stashed_loop,
)
from tricc_oo.converters.tricc_to_xls_form import get_export_name
import datetime
from tricc_oo.strategies.output.base_output_strategy import (
    BaseOutPutStrategy,
    InlineDecisionTables,
    bracket_precedence,
    scaled_round,
)
from tricc_oo.strategies.registry import register_output_strategy
from tricc_oo.strategies.output.capabilities import Capabilities
from tricc_oo.strategies.output.registry import implements
from tricc_oo.models.base import (
    TriccOperator,
    not_clean, TriccOperation,
    TriccNull, TriccStatic, TriccReference
)
from tricc_oo.models.tricc import (
    TriccNodeSelectOption,
    TriccNodeInputModel,
    TriccNodeBaseModel,
    TriccNodeDisplayModel,
    TriccNodeCalculateBase,
    TriccNodeActivity,
    TriccNodeSelect,
    TriccNodeSelectMultiple,
    TriccNodeNote,
)
from tricc_oo.models.calculate import TriccNodeDisplayCalculateBase
from tricc_oo.models.ordered_set import OrderedSet

logger = logging.getLogger("default")

# Namespace for deterministic UUIDs
UUID_NAMESPACE = uuid.UUID('87654321-4321-8765-cba9-fed098765432')

# option names of a yes / no question, exported as a BOOLEAN data element
YESNO_TRUE_NAMES = {"true", "yes", "1", "y"}
YESNO_FALSE_NAMES = {"false", "no", "0", "n"}


@register_output_strategy("DHIS2Strategy")
class DHIS2Strategy(InlineDecisionTables, BaseOutPutStrategy):
    capabilities = Capabilities(
        key="dhis2",
        description="DHIS2 programs.",
        retrieval_contexts=(),
        populate_contexts=(),
        data_types=("note", "select_one", "select_multiple", "select_yesno", "integer", "decimal", "text", "date"),
        features=(),
    )
    processes = ["main"]
    # program rule expressions have no null literal: null is written false
    null_values = False
    project = None
    output_path = None

    def __init__(self, project, output_path):
        super().__init__(project, output_path)
        form_id = self.project.intervention_name() or "dhis2_program"
        self.program_metadata = {
            "id": self.generate_id(form_id),
            "name": form_id,
            "shortName": form_id[:50],  # DHIS2 shortName limit
            "programType": "WITHOUT_REGISTRATION",
            "programStages": [],
            "programRules": []
        }
        self.option_sets = {}
        self.options = {}
        self.data_elements = {}
        self.program_rules = []
        self.program_rule_actions = []
        self.program_rule_variables = []
        self.field_counter = 1
        self.current_section = None
        self.concept_map = {}
        # Track programRuleActions per stage
        self.stage_rule_actions = {}
        self.sections = {}

    def get_export_name(self, r):
        if isinstance(r, TriccNodeSelectOption):
            ret = self.get_option_value(r.name)
        elif isinstance(r, str):
            ret = self.get_option_value(r)
        elif isinstance(r, (TriccStatic, TriccReference, TriccNull)):
            if isinstance(r.value, str):
                ret = self.get_option_value(r.value)
            elif isinstance(r.value, bool):
                ret = str(r.value).lower()
            else:
                ret = r.value
        else:
            ret = get_export_name(r)
        if isinstance(ret, str):
            return ret[:50]
        else:
            return ret

    def program_id(self, name):
        """UID of an object owned by the program (stage, section, stage data element, rule,
        rule action, rule variable): two programs with the same questions share none of them.
        Data elements, option sets and options are keyed by name only and shared."""
        return self.generate_id(f"{self.program_metadata['id']}:{name}")

    def generate_id(self, name):
        """Generate DHIS2-compliant UID: 1 letter + 10 alphanumeric characters"""
        # Convert UUID to base62-like string and take first 11 chars, ensuring starts with letter
        # Create DHIS2 UID: start with letter, followed by 10 alphanum chars
        letters = string.ascii_letters
        alphanum = string.ascii_letters + string.digits

        # Use hash of the name to get deterministic but varied results
        import hashlib
        hash_obj = hashlib.md5(name.encode('utf-8')).digest()
        hash_int = int.from_bytes(hash_obj, byteorder='big')

        # First character: letter
        first_char = letters[hash_int % len(letters)]

        # Remaining 10 characters: alphanumeric
        remaining_chars = ''
        for i in range(10):
            remaining_chars += alphanum[(hash_int >> (i * 6)) % len(alphanum)]

        return first_char + remaining_chars

    def get_option_value(self, option_name):
        """The value stored for an answer: the option name is the option code."""
        if option_name == 'true':
            return TriccStatic(True)
        elif option_name == 'false':
            return TriccStatic(False)
        return option_name

    @staticmethod
    def is_boolean_select(node):
        """A select whose options are a yes / no pair: a BOOLEAN data element, no option set."""
        if not issubclass(node.__class__, TriccNodeSelect):
            return False
        options = [o for o in (getattr(node, 'options', None) or {}).values() if isinstance(o, TriccNodeSelectOption)]
        if not options:
            return False
        names = {str(o.name).strip().lower() for o in options}
        return names <= (YESNO_TRUE_NAMES | YESNO_FALSE_NAMES)

    @staticmethod
    def boolean_literal(answer):
        """``'true'`` / ``'false'`` for a yes / no answer (option or code), else None."""
        if isinstance(answer, TriccNodeSelectOption):
            answer = answer.name
        elif isinstance(answer, (TriccStatic, TriccReference)):
            answer = answer.value
        if isinstance(answer, bool):
            return str(answer).lower()
        if not isinstance(answer, str):
            return None
        answer = answer.strip().strip("'").lower()
        if answer in YESNO_TRUE_NAMES:
            return "true"
        if answer in YESNO_FALSE_NAMES:
            return "false"
        return None

    @staticmethod
    def referenced_node(ref):
        """The node behind an operand (a node or a reference to one), else None."""
        if isinstance(ref, TriccReference):
            ref = ref.value
        return ref if isinstance(ref, TriccNodeBaseModel) else None

    def org_units(self):
        """tricc.yaml ``parameters.dhis2_org_units``: org unit UIDs the program is assigned to."""
        value = (getattr(self.project, 'parameters', None) or {}).get('dhis2_org_units')
        if isinstance(value, str):
            value = [value]
        return [str(v).strip() for v in (value or []) if str(v).strip()]

    def is_compulsory(self, node):
        """Whether ``required`` is a static true; a condition is a SETMANDATORYFIELD rule."""
        from tricc_oo.converters.xml_to_tricc import _required_token_bool

        required = getattr(node, 'required', None)
        if isinstance(required, TriccStatic):
            required = required.value
        if required is None or isinstance(required, (bool, int, float, str)):
            return bool(_required_token_bool(required))
        return False

    def show_condition(self, node):
        """The relevance as a rule condition, None when the node is always shown."""
        relevance = getattr(node, 'relevance', None)
        if not relevance:
            return None
        condition = self.convert_expression_to_string(relevance)
        return None if condition in (None, "", "true") else condition

    def generate_required_rule(self, node, de_id):
        """SETMANDATORYFIELD for a field required under a condition.

        A conditional ``required``, or a required field with a relevance: Capture does not
        hide a compulsory field, so such a field is not compulsory and is required by a rule
        while it is shown.
        """
        required = getattr(node, 'required', None)
        conditions = []
        shown = self.show_condition(node)
        if shown:
            conditions.append(shown)
        if isinstance(required, (TriccOperation, TriccReference)):
            condition = self.convert_expression_to_string(required)
            if not condition or condition == "false":
                return
            if condition != "true":
                conditions.append(condition)
        elif not (shown and self.is_compulsory(node)):
            return
        if not conditions:
            return
        rule_id = self.program_id(f"rule_{node.get_name()}_required")
        action_id = self.generate_id(f"action_{rule_id}")
        self.program_rule_actions.append({
            "id": action_id,
            "programRuleActionType": "SETMANDATORYFIELD",
            "dataElement": {"id": de_id},
            "programRule": {"id": rule_id},
        })
        self.program_rules.append({
            "id": rule_id,
            "name": f"Require `{self.get_export_name(node)}` when condition met",
            "description": f"Require `{self.get_display(node)}` while it is shown and required",
            "condition": " && ".join(f"({c})" if "||" in c else c for c in conditions),
            "programRuleActions": [{"id": action_id}],
        })

    def get_tricc_operation_expression(self, operation):
        return self.serialize_simplified(operation, self._tricc_operation_expression)

    def _tricc_operation_expression(self, operation):
        ref_expressions = []
        original_references = []
        if not hasattr(operation, "reference"):
            return self.get_tricc_operation_operand(operation)
        if operation.operator == TriccOperator.FUNCTION_CALL:
            # a calculate function's hidden calculate: its body (feature/20261227-function-bodies.md)
            return inline_function_call(operation, self.get_tricc_operation_expression, type(self).__name__)
        for r in operation.reference:
            original_references.append(r)
            if isinstance(r, list):
                r_expr = [
                    (
                        self.get_tricc_operation_expression(sr)
                        if isinstance(sr, TriccOperation)
                        else self.get_tricc_operation_operand(sr)
                    )
                    for sr in r
                ]
            elif isinstance(r, TriccOperation):
                r_expr = self.get_tricc_operation_expression(r)
            else:
                r_expr = self.get_tricc_operation_operand(r)
            if isinstance(r_expr, TriccReference):
                r_expr = self.get_tricc_operation_operand(r_expr)
            elif isinstance(r_expr, TriccStatic) and isinstance(r_expr.value, bool):
                r_expr = str(r_expr.value).lower()
            ref_expressions.append(r_expr)

        writer = self.operator_method(operation.operator)  # @implements (feature/20261226-function-registry.md)
        if writer is not None:
            return writer(ref_expressions, original_references)
        else:
            raise NotImplementedError(
                f"This type of operation '{operation.operator}' is not supported in this strategy"
            )

    def get_display(self, node):
        if hasattr(node, 'label') and node.label:
            ret = node.label
        elif hasattr(node, 'name') and node.name:
            ret = node.name
        else:
            ret = str(node.id)
        return self.display_text(ret)

    def display_text(self, value):
        """Plain text of a display value (label, hint, help); a node gives its own label."""
        from tricc_oo.visitors.text_injection import serialize_injection_for_js_text

        if value is None:
            return ""
        if isinstance(value, TriccNodeBaseModel):
            return self.get_display(value)
        if not isinstance(value, str):
            value = serialize_injection_for_js_text(value)
        return (value or "").replace('\u00a0', ' ').strip()

    def get_description(self, node):
        """``hint`` then ``help``: the data element description, shown by the (i) icon.

        Joined by a dash: the Capture tooltip shows a line break as a space."""
        texts = [self.display_text(getattr(node, attr, None)) for attr in ('hint', 'help')]
        return " \u2014 ".join(t for t in texts if t)

    def execute(self):
        version = datetime.datetime.now().strftime("%Y%m%d%H%M")
        logger.info(f"build version: {version}")
        if "main" in self.project.start_pages:
            self.process_base(self.project.start_pages, pages=self.project.pages, version=version)
        else:
            logger.critical("Main process required")

        logger.info("generate the relevance based on edges")
        self.process_relevance(self.project.start_pages, pages=self.project.pages)

        logger.info("generate the calculate based on edges")
        self.process_calculate(self.project.start_pages, pages=self.project.pages)

        logger.info("generate the export format")
        self.process_export(self.project.start_pages, pages=self.project.pages)

        logger.info("print the export")
        self.export(self.project.start_pages, version=version)

        logger.info("validate the output")
        self.validate()

    def map_tricc_type_to_dhis2_value_type(self, node):
        mapping = {
            'text': 'TEXT',
            'integer': 'INTEGER',
            'decimal': 'NUMBER',
            'date': 'DATE',
            'datetime': 'DATETIME',
            'select_one': 'TEXT',  # DHIS2 handles options via optionSets
            'select_multiple': 'TEXT',  # Multiple selections as comma-separated
            'select_yesno': 'BOOLEAN',
            'yesno': 'BOOLEAN',
            'boolean': 'BOOLEAN',
            'not_available': 'BOOLEAN',
        }
        return mapping.get(node.tricc_type, 'TEXT')

    def generate_base(self, node, processed_nodes, **kwargs):
        if generate_base(node, processed_nodes, **kwargs):
            # an option is a code, not a variable
            if getattr(node, 'name', '') not in ('true', 'false') and not isinstance(node, TriccNodeSelectOption):
                self.concept_map[node.name] = self.generate_id(self.get_export_name(node))
            return True
        return False

    def has_data_element(self, node):
        """Whether ``node`` is exported as a data element (``generate_export``); a note is text."""
        return (
            issubclass(node.__class__, TriccNodeDisplayModel)
            and not isinstance(node, (TriccNodeSelectOption, TriccNodeNote))
            and not issubclass(node.__class__, TriccNodeCalculateBase)
        )

    def generate_relevance(self, node, processed_nodes, **kwargs):
        if not is_ready_to_process(node, processed_nodes, strict=True):
            return False

        if node not in processed_nodes:
            is_activity = isinstance(node, TriccNodeActivity)
            # a HIDEFIELD action needs a data element: calculates are rule variables only
            if not is_activity and not self.has_data_element(node):
                return True
            relevance = getattr(node, 'relevance', None)
            if relevance:
                # DHIS2 hides the field while the rule condition is true: the negated relevance
                hide_condition = self.convert_expression_to_string(not_clean(relevance))
                if hide_condition and hide_condition != 'false':
                    rule_id = self.program_id(f"rule_{node.get_name()}_relevance")
                    action_id = self.generate_id(f"action_{rule_id}")

                    if is_activity:
                        # For activities, use HIDESECTION action instead of HIDEFIELD
                        # Store activity reference for later section ID assignment
                        program_rule_action = {
                            "id": action_id,
                            "programRuleActionType": "HIDESECTION",
                            "activity_ref": node,  # Temporary reference to be replaced with section ID
                            "programRule": {"id": rule_id},
                        }
                    else:
                        program_rule_action = {
                            "id": action_id,
                            "programRuleActionType": "HIDEFIELD",
                            "dataElement": {
                                "id": self.generate_id(self.get_export_name(node))
                            },
                            "programRule": {"id": rule_id}
                        }
                    self.program_rule_actions.append(program_rule_action)

                    self.program_rules.append({
                        "id": rule_id,
                        "name": f"Hide `{self.get_export_name(node)}` when condition met",
                        "description": f"Hide `{self.get_display(node)}` based on relevance",
                        "condition": hide_condition,
                        "programRuleActions": [{"id": action_id}]
                    })
        return True

    def generate_note(self, node):
        """A note is text, not a data element.

        Shown under a condition: a ``DISPLAYTEXT`` program rule (feedback panel) with the
        relevance as condition. Always shown: the description of the current section.
        """
        text = self.get_display(node)
        if not text:
            return
        relevance = getattr(node, 'relevance', None)
        show_condition = self.convert_expression_to_string(relevance) if relevance else "true"
        if show_condition == "false":
            return
        if show_condition == "true":
            section = self.sections.get(self.current_section)
            if section is not None:
                section["description"] = "\n".join(filter(None, [section.get("description"), text]))
            return
        rule_id = self.program_id(f"rule_{node.get_name()}_display")
        action_id = self.generate_id(f"action_{rule_id}")
        self.program_rule_actions.append({
            "id": action_id,
            "programRuleActionType": "DISPLAYTEXT",
            "location": "feedback",
            "content": text,
            "programRule": {"id": rule_id},
        })
        self.program_rules.append({
            "id": rule_id,
            "name": f"Show `{self.get_export_name(node)}`",
            "description": f"Show the note `{text[:200]}` based on relevance",
            "condition": show_condition,
            "programRuleActions": [{"id": action_id}],
        })

    def generate_data_element(self, node):
        if self.has_data_element(node):
            de_id = self.generate_id(self.get_export_name(node))

            # a yes / no question is a BOOLEAN data element (stored true / false)
            is_boolean_question = self.is_boolean_select(node)

            # Override valueType for boolean questions
            value_type = self.map_tricc_type_to_dhis2_value_type(node)
            if is_boolean_question:
                value_type = "BOOLEAN"

            data_element = {
                "id": de_id,
                "name": self.get_export_name(node),
                "shortName": node.name[:50],
                "displayFormName": self.get_display(node),
                "formName": self.get_display(node),
                "valueType": value_type,
                "domainType": "TRACKER",
                "aggregationType": "NONE"
            }
            description = self.get_description(node)
            if description:
                data_element["description"] = description
            # Only create optionSet for non-boolean select questions
            if node.tricc_type in ['select_one', 'select_multiple'] and not is_boolean_question:
                # Create optionSet for choices
                if hasattr(node, 'options') and node.options:
                    option_set_id = self.generate_id(f"optionset_{node.name}")
                    data_element["optionSet"] = {"id": option_set_id}
                    data_element["optionSetValue"] = True

                    # Create the actual optionSet definition
                    option_set = {
                        "id": option_set_id,
                        "name": f"{self.get_export_name(node)} Options",
                        "shortName": f"{node.name}_opts"[:50],
                        "valueType": "TEXT",
                        "options": []
                    }

                    # Add options (node.options is a dict, not a list)
                    for key, option in node.options.items():
                        if isinstance(option, TriccNodeSelectOption):
                            option_id = self.generate_id(f"option_{node.name}_{option.name}")
                            # the code is the stored value: the option name, as in XLSForm
                            option_def = {
                                "id": option_id,
                                "name": self.get_display(option),
                                "shortName": option.name[:50],
                                "code": str(option.name).replace('\u00a0', ' ').strip(),
                                # the option owns the link: without it an update empties the set
                                "optionSet": {"id": option_set_id},
                                "sortOrder": len(option_set["options"]) + 1,
                            }
                            self.options[option_id] = option_def

                            # Add option reference to optionSet (only ID)
                            option_set["options"].append({"id": option_id})

                    self.option_sets[option_set_id] = option_set

            self.data_elements[node.name] = data_element

            # Create program rule variable for this data element
            var_id = self.program_id(f"var_{node.name}")
            var_name = self.get_export_name(node)
            program_rule_variable = {
                "id": var_id,
                "name": var_name,
                "programRuleVariableSourceType": "DATAELEMENT_CURRENT_EVENT",
                "dataElement": {"id": de_id},
                # the variable gives the option code (the stored value), not the option name
                "useCodeForOptionSet": "optionSet" in data_element,
                "program": {"id": self.program_metadata["id"]}
            }
            self.program_rule_variables.append(program_rule_variable)
            self.concept_map[node.name] = var_name  # Store variable name for #{var_name} references

            return data_element
        return None

    def generate_calculate(self, node, processed_nodes, **kwargs):
        if generate_calculate(node, processed_nodes, **kwargs):
            if issubclass(node.__class__, TriccNodeCalculateBase) and node.expression:
                # Create program rule variable for the calculate
                var_id = self.program_id(f"var_{self.get_export_name(node)}")
                expression_str = self.convert_expression_to_string(node.expression)

                # Determine data type from operation
                data_type = "TEXT"  # default
                if hasattr(node.expression, 'get_datatype'):
                    operation_datatype = node.expression.get_datatype()
                    if operation_datatype:
                        # Create a mock node with the datatype to use the mapping function
                        class MockNode:
                            def __init__(self, tricc_type):
                                self.tricc_type = tricc_type
                        mock_node = MockNode(operation_datatype)
                        data_type = self.map_tricc_type_to_dhis2_value_type(mock_node)

                var_name = self.get_export_name(node)
                program_rule_variable = {
                    "id": var_id,
                    "name": var_name,
                    "programRuleVariableSourceType": "CALCULATED_VALUE",
                    "calculatedValueScript": expression_str,
                    "dataType": data_type,
                    "useCodeForOptionSet": False,
                    "program": {"id": self.program_metadata["id"]}
                }
                self.program_rule_variables.append(program_rule_variable)
                # Add to concept map for potential referencing
                self.concept_map[node.name] = var_name  # Store variable name
            return True
        return False

    def process_export(self, start_pages, **kwargs):
        self.activity_export(start_pages["main"], **kwargs)

    def activity_export(self, activity, processed_nodes=None, **kwargs):
        if processed_nodes is None:
            processed_nodes = OrderedSet()
        stashed_nodes = OrderedSet()
        groups = {}
        groups[activity.id] = 0
        path_len = 0
        process = ["main"]

        # Create program stage
        stage_id = self.program_id(f"stage_{self.get_export_name(activity)}")
        program_stage = {
            "id": stage_id,
            "name": getattr(activity.root, 'label', 'Main Stage').replace('\u00a0', ' ').strip(),
            "programStageDataElements": [],
            "programStageSections": []
        }
        self.program_metadata["programStages"].append(program_stage)

        # Start with the main section for this activity
        self.start_section(activity, groups, processed_nodes, process, **kwargs)

        walktrhough_tricc_node_processed_stached(
            activity.root,
            self.generate_export,
            processed_nodes,
            stashed_nodes,
            path_len,
            cur_group=activity.root.group,
            process=process,
            recursive=False,
            **kwargs
        )

        # End the main section
        self.end_section(activity, groups, **kwargs)

        # Manage stashed nodes similar to other strategies
        prev_stashed_nodes = stashed_nodes.copy()
        loop_count = 0
        len_prev_processed_nodes = 0
        while len(stashed_nodes) > 0:
            loop_count = check_stashed_loop(
                stashed_nodes,
                prev_stashed_nodes,
                processed_nodes,
                len_prev_processed_nodes,
                loop_count,
            )
            prev_stashed_nodes = stashed_nodes.copy()
            len_prev_processed_nodes = len(processed_nodes)
            if len(stashed_nodes) > 0:
                s_node = stashed_nodes.pop()
                if s_node.group is None:
                    logger.critical("ERROR group is none for node {}".format(s_node.get_name()))

                # Start section for stashed node if it's a different group
                self.start_section(s_node.group, groups, processed_nodes, process, relevance=True, **kwargs)

                walktrhough_tricc_node_processed_stached(
                    s_node,
                    self.generate_export,
                    processed_nodes,
                    stashed_nodes,
                    path_len,
                    groups=groups,
                    cur_group=s_node.group,
                    recursive=False,
                    process=process,
                    **kwargs
                )

                # End section for stashed node
                self.end_section(s_node.group, groups, **kwargs)

        return processed_nodes

    def start_section(self, cur_group, groups, processed_nodes, process, relevance=False, **kwargs):
        name = get_export_name(cur_group)

        if name in groups:
            groups[name] += 1
            name = name + "_" + str(groups[name])
        else:
            groups[name] = 0

        relevance_expression = (
            cur_group.relevance if (
                relevance and
                cur_group.relevance is not None and
                cur_group.relevance != ""
            ) else ""
        )

        if not relevance:
            relevance_expression = ""
        elif isinstance(relevance_expression, (TriccOperation, TriccReference, TriccStatic, TriccNull)):
            relevance_expression = self.get_tricc_operation_expression(relevance_expression)

        # Create section
        section_id = self.program_id(f"section_{name}")
        section_name = name
        if cur_group and hasattr(cur_group, 'label') and cur_group.label:
            section_name = cur_group.label.replace('\u00a0', ' ').strip()
        section = {
            "id": section_id,
            "name": section_name,
            "sortOrder": len(self.sections),
            "programStage": {"id": self.program_metadata["programStages"][-1]["id"]},
            "dataElements": [],
            "activity_ref": cur_group
        }
        # Add section to program stage
        if self.program_metadata["programStages"]:
            self.program_metadata["programStages"][-1]["programStageSections"].append({"id": section_id})

        self.sections[section_id] = section
        self.current_section = section_id

    def end_section(self, cur_group, groups, **kwargs):
        # In DHIS2, sections don't have explicit end markers like XLSForm groups
        # The section is already created and added to the program stage
        pass

    def generate_export(self, node, processed_nodes, **kwargs):
        if not is_ready_to_process(node, processed_nodes, strict=True):
            return False

        if not process_reference(
            node, processed_nodes, {}, replace_reference=False, codesystems=kwargs.get("codesystems", None)
        ):
            return False

        if node not in processed_nodes:
            if isinstance(node, TriccNodeNote):
                self.generate_note(node)
            # Skip creating data elements for calculate nodes - they should only be program rule variables
            elif not issubclass(node.__class__, TriccNodeCalculateBase):
                data_element = self.generate_data_element(node)
                if data_element:
                    # Add to program stage
                    if self.program_metadata["programStages"]:
                        psde_id = self.program_id(f"psde_{node.name}")
                        psde = {
                            "id": psde_id,
                            "dataElement": {"id": data_element["id"]},
                            # a field with a relevance is required by a rule (a compulsory one is not hidden)
                            "compulsory": self.is_compulsory(node) and not self.show_condition(node)
                        }
                        self.generate_required_rule(node, data_element["id"])
                        self.program_metadata["programStages"][-1]["programStageDataElements"].append(psde)

                        # Add data element to current section
                        if self.current_section and self.current_section in self.sections:
                            self.sections[self.current_section]["dataElements"].append({"id": data_element["id"]})

        return True

    def clean_section(self, program_stages_payload):
        """Clean sections by removing empty ones and merging sections with same activity_ref"""
        sections_to_remove = set()
        prev_activity_ref = None
        prev_section_id = None

        for section in sorted(self.sections.values(), key=lambda x: x["sortOrder"]):
            section_id = section["id"]
            activity_ref = section.get("activity_ref")
            # Remove empty sections (a section holding only a note text is kept)
            if not section.get("dataElements") and not section.get("description"):
                sections_to_remove.add(section_id)

            # Check for sections with same activity_ref
            elif activity_ref == prev_activity_ref:
                # Merge this section into the existing one
                existing_section = self.sections[prev_section_id]

                # Move data elements and note text to existing section
                existing_section["dataElements"].extend(section["dataElements"])
                if section.get("description"):
                    existing_section["description"] = "\n".join(
                        filter(None, [existing_section.get("description"), section["description"]])
                    )

                # Mark this section for removal
                sections_to_remove.add(section_id)
            else:
                prev_activity_ref = activity_ref
                prev_section_id = section_id

        # Remove sections that should be removed
        for section_id in sections_to_remove:
            if section_id in self.sections:
                del self.sections[section_id]

        # Update stage sections to remove deleted sections
        for stage in program_stages_payload:
            stage["programStageSections"][:] = [
                s for s in stage["programStageSections"]
                if s["id"] not in sections_to_remove
            ]

    def export(self, start_pages, version):
        form_id = self.project.intervention_name() or "dhis2_program"
        base_path = os.path.join(self.output_path, form_id)
        if not os.path.exists(base_path):
            os.makedirs(base_path)

        # Prepare collections for all entities
        program_rules_payload = []
        program_rule_actions_payload = []
        program_stages_payload = []
        program_rule_variables_payload = []

        if self.program_metadata["programStages"]:
            # Extract full stage definitions
            program_stages_payload = [
                {
                    **stage,
                    "program": {"id": self.program_metadata["id"]}
                }
                for stage in self.program_metadata["programStages"]
            ]
            # Clean sections before processing actions to ensure only valid sections are used
            self.clean_section(program_stages_payload)
            # In program, only keep stage ID references
            self.program_metadata["programStages"] = [
                {"id": stage["id"]}
                for stage in program_stages_payload
            ]
        else:
            program_stages_payload = []

        if self.program_rule_actions:
            # Resolve activity references to section IDs for HIDESECTION actions
            program_rule_actions_payload = []
            for action in self.program_rule_actions:
                if action.get("activity_ref"):
                    # Find all sections for this activity (after cleaning)
                    activity = action["activity_ref"]
                    matching_sections = [
                        sec_id for sec_id, section in self.sections.items()
                        if section.get("activity_ref") == activity
                    ]

                    # Create one action per matching section
                    for i, section_id in enumerate(matching_sections):
                        action_copy = dict(action)
                        action_copy["programStageSection"] = {"id": section_id}
                        del action_copy["activity_ref"]

                        if i > 0:
                            # For additional sections, create new IDs for action and corresponding rule
                            original_rule_id = action["programRule"]["id"]
                            new_rule_id = self.generate_id(f"{original_rule_id}_section_{i}")
                            new_action_id = self.generate_id(f"{action['id']}_section_{i}")

                            action_copy["id"] = new_action_id
                            action_copy["programRule"] = {"id": new_rule_id}

                            # Create duplicate rule with new ID
                            original_rule = next(
                                (r for r in self.program_rules if r["id"] == original_rule_id), None
                            )
                            if original_rule:
                                new_rule = dict(original_rule)
                                new_rule["id"] = new_rule_id
                                new_rule["name"] = f"{original_rule['name']} (Section {i})"
                                new_rule["programRuleActions"] = [{"id": new_action_id}]
                                self.program_rules.append(new_rule)

                        program_rule_actions_payload.append(action_copy)
                else:
                    # Non-activity actions (HIDEFIELD) can be added directly
                    program_rule_actions_payload.append(action)

        if self.program_rules:
            program_rules_payload = [
                {
                    **rule,
                    "program": {"id": self.program_metadata["id"]}
                }
                for rule in self.program_rules
            ]

        if self.program_rule_variables:
            program_rule_variables_payload = self.program_rule_variables

        # Build the program with references to other entities
        program_payload = dict(self.program_metadata)
        org_units = self.org_units()
        if org_units:
            program_payload["organisationUnits"] = [{"id": uid} for uid in org_units]
        else:
            logger.warning(
                "DHIS2: no org unit for the program (tricc.yaml parameters.dhis2_org_units): "
                "assign the program to its org units in DHIS2 after the import"
            )
        if program_rule_variables_payload:
            program_payload["programRuleVariables"] = [
                {"id": var["id"]}
                for var in program_rule_variables_payload
            ]
        if program_rules_payload:
            program_payload["programRules"] = [
                {"id": rule["id"]}
                for rule in program_rules_payload
            ]

        # Create single comprehensive payload with all entities at root level
        full_payload = {
            "programs": [program_payload]
        }

        if program_stages_payload:
            full_payload["programStages"] = program_stages_payload
        if program_rules_payload:
            full_payload["programRules"] = program_rules_payload
        if program_rule_actions_payload:
            full_payload["programRuleActions"] = program_rule_actions_payload
        if program_rule_variables_payload:
            full_payload["programRuleVariables"] = program_rule_variables_payload
        if self.data_elements:
            full_payload["dataElements"] = list(self.data_elements.values())
        if self.options:
            full_payload["options"] = list(self.options.values())
        if self.option_sets:
            full_payload["optionSets"] = list(self.option_sets.values())
        if self.sections:
            # Remove activity_ref from sections before serialization
            sections_payload = []
            for section in self.sections.values():
                section_copy = dict(section)
                if "activity_ref" in section_copy:
                    del section_copy["activity_ref"]
                sections_payload.append(section_copy)
            full_payload["programStageSections"] = sections_payload

        # Export everything to a single file
        metadata_file = os.path.join(base_path, f"{form_id}_metadata.json")
        with open(metadata_file, 'w') as f:
            json.dump(full_payload, f, indent=2)
        logger.info(f"Exported complete DHIS2 metadata to {metadata_file}")

    def metadata_path(self) -> str:
        """Path of the metadata file written by :meth:`export`."""
        form_id = self.project.intervention_name() or "dhis2_program"
        return os.path.join(self.output_path, form_id, f"{form_id}_metadata.json")

    def validate(self) -> bool:
        """Check that the metadata file exists and parses as JSON with a ``programs`` list.

        No DHIS2 server is called: the import itself is the server-side check.
        """
        metadata_file = self.metadata_path()
        if not os.path.exists(metadata_file):
            logger.error(f"DHIS2 metadata file not found: {metadata_file}")
            return False
        try:
            with open(metadata_file, encoding="utf-8") as f:
                payload = json.load(f)
        except (OSError, ValueError) as e:
            logger.error(f"DHIS2 metadata validation failed: {e}")
            return False
        if not isinstance(payload.get("programs"), list) or not payload["programs"]:
            logger.error(f"DHIS2 metadata has no programs: {metadata_file}")
            return False
        logger.info("DHIS2 metadata validation successful")
        return True

    def get_tricc_operation_operand(self, r):
        if isinstance(r, TriccOperation):
            return self.get_tricc_operation_expression(r)
        elif isinstance(r, TriccNull):
            # program rule expressions have no null literal: an unknown test is false
            return "false"
        elif isinstance(r, TriccReference):
            # Use variable name from concept_map (a reference left unresolved names the node)
            if isinstance(r.value, str):
                node_id = self.concept_map.get(r.value, r.value)
            else:
                node_id = self.concept_map.get(r.value.name, self.get_export_name(r.value))
            return f"#{{{node_id}}}"
        elif isinstance(r, TriccStatic):
            if isinstance(r.value, bool):
                return str(r.value).lower()
            if isinstance(r.value, str):
                return f"'{r.value}'"
            else:
                return str(r.value)
        elif isinstance(r, bool):
            return str(r).lower()
        elif isinstance(r, str):
            return f"{r}"
        elif isinstance(r, (int, float)):
            return str(r)
        elif isinstance(r, TriccNodeSelectOption):
            option = self.get_option_value(r.name)
            if r.name in ('true', 'false'):
                return option
            return f"'{option}'"
        elif issubclass(r.__class__, TriccNodeDisplayCalculateBase):
            # Use variable name from concept_map
            node_id = self.get_export_name(r)
            return f"#{{{node_id}}}"
        elif issubclass(r.__class__, TriccNodeCalculateBase):
            # Use variable name from concept_map
            node_id = self.get_export_name(r)
            return f"#{{{node_id}}}"
        elif issubclass(r.__class__, TriccNodeInputModel):
            # Use variable name from concept_map
            node_id = self.get_export_name(r)
            return f"#{{{node_id}}}"
        elif issubclass(r.__class__, TriccNodeBaseModel):
            # Use variable name from concept_map
            node_id = self.get_export_name(r)
            return f"#{{{node_id}}}"
        else:
            raise NotImplementedError(f"This type of node {r.__class__.__name__} is not supported within an operation")

    def simplify_expression(self, expr):
        while expr.startswith('!(!(') and expr.endswith('))'):
            expr = expr[4:-2]
        return expr

    def convert_expression_to_string(self, expression):
        if isinstance(expression, TriccOperation):
            expr = self.get_tricc_operation_expression(expression)
        else:
            expr = self.get_tricc_operation_operand(expression)

        # Simplify double negations
        expr = self.simplify_expression(expr)

        return expr

    # Operation methods for DHIS2 expressions
    def boolean_answer_operands(self, ref_expressions, original_references):
        """Operands of a comparison with a yes / no question: its answer written true / false."""
        refs = list(original_references or [])
        out = list(ref_expressions)
        if len(refs) == 2 and len(out) == 2:
            for i in (0, 1):
                node = self.referenced_node(refs[i])
                if node is not None and self.is_boolean_select(node):
                    literal = self.boolean_literal(refs[1 - i])
                    if literal is not None:
                        out[1 - i] = literal
        return out

    @implements(TriccOperator.EQUAL)
    def tricc_operation_equal(self, ref_expressions, original_references=None):
        left, right = self.boolean_answer_operands(ref_expressions, original_references)
        return f"{left} == {right}"

    @implements(TriccOperator.NOTEQUAL)
    def tricc_operation_not_equal(self, ref_expressions, original_references=None):
        left, right = self.boolean_answer_operands(ref_expressions, original_references)
        return f"{left} != {right}"

    # DHIS2 program rule expressions: ``&&`` binds tighter than ``||``
    def logic_or_operators(self):
        return ("||",)

    # a number is true from 1 (TRICC reads 1 / 0 as true / false)
    def number_truth(self, value: bool) -> str:
        return ">= 1" if value else "== 0"

    @implements(TriccOperator.AND)
    def tricc_operation_and(self, ref_expressions, original_references=None):
        if len(ref_expressions) == 1:
            return ref_expressions[0]
        if len(ref_expressions) > 1:
            return " && ".join(ref_expressions)
        else:
            return "true"

    @implements(TriccOperator.OR)
    def tricc_operation_or(self, ref_expressions, original_references=None):
        if len(ref_expressions) == 1:
            return ref_expressions[0]
        if len(ref_expressions) > 1:
            return "(" + " || ".join(ref_expressions) + ")"
        else:
            return "true"

    @implements(TriccOperator.NOT)
    def tricc_operation_not(self, ref_expressions, original_references=None):
        return f"!({ref_expressions[0]})"

    @implements(TriccOperator.PLUS)
    def tricc_operation_plus(self, ref_expressions, original_references=None):
        return " + ".join(bracket_precedence(TriccOperator.PLUS, ref_expressions, original_references))

    @implements(TriccOperator.MINUS)
    def tricc_operation_minus(self, ref_expressions, original_references=None):
        parts = bracket_precedence(TriccOperator.MINUS, ref_expressions, original_references)
        if len(parts) > 1:
            return " - ".join(parts)
        elif len(parts) == 1:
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

    @implements(TriccOperator.SELECTED)
    def tricc_operation_selected(self, ref_expressions, original_references=None):
        refs = list(original_references or [])
        node = self.referenced_node(refs[0]) if refs else None
        if node is not None and self.is_boolean_select(node) and len(refs) > 1:
            literal = self.boolean_literal(refs[1])
            if literal is not None:
                return f"{ref_expressions[0]} == {literal}"
        if node is not None and not isinstance(node, TriccNodeSelectMultiple):
            # one answer: the variable is the option code
            return f"{ref_expressions[0]} == {ref_expressions[1]}"
        # select_multiple (not exported as a multi-value field yet)
        return f"d2:countIfValue({ref_expressions[0]}, {ref_expressions[1]})>0"

    @implements(TriccOperator.COUNT)
    def tricc_operation_count(self, ref_expressions, original_references=None):
        return f"d2:count({ref_expressions[0]})"

    @implements(TriccOperator.MULTIPLIED)
    def tricc_operation_multiplied(self, ref_expressions, original_references=None):
        return "*".join(bracket_precedence(TriccOperator.MULTIPLIED, ref_expressions, original_references))

    @implements(TriccOperator.DIVIDED)
    def tricc_operation_divided(self, ref_expressions, original_references=None):
        a, b = bracket_precedence(TriccOperator.DIVIDED, ref_expressions, original_references)[:2]
        return f"{a} / {b}"

    @implements(TriccOperator.MODULO)
    def tricc_operation_modulo(self, ref_expressions, original_references=None):
        # truncated, as folded: the sign of the dividend (fix/20261228-modulo.md)
        a, b = bracket_precedence(TriccOperator.MODULO, ref_expressions, original_references)[:2]
        return f"({a} % {b})"

    @implements(TriccOperator.COALESCE)
    def tricc_operation_coalesce(self, ref_expressions, original_references=None):
        return f"d2:coalesce({','.join(ref_expressions)})"

    @implements(TriccOperator.NATIVE)
    def tricc_operation_native(self, ref_expressions, original_references=None):
        if len(ref_expressions) > 0:
            return f"{ref_expressions[0]}({','.join(ref_expressions[1:])})"

    @implements(TriccOperator.ISTRUE)
    def tricc_operation_istrue(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]} == true"

    @implements(TriccOperator.ISFALSE)
    def tricc_operation_isfalse(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]} == false"

    @implements(TriccOperator.PARENTHESIS)
    def tricc_operation_parenthesis(self, ref_expressions, original_references=None):
        return f"({ref_expressions[0]})"

    @implements(TriccOperator.BETWEEN)
    def tricc_operation_between(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]} >= {ref_expressions[1]} && {ref_expressions[0]} < {ref_expressions[2]}"

    @implements(TriccOperator.ISNULL)
    def tricc_operation_isnull(self, ref_expressions, original_references=None):
        return f"!d2:hasValue({ref_expressions[0]})"

    @implements(TriccOperator.ISNOTNULL)
    def tricc_operation_isnotnull(self, ref_expressions, original_references=None):
        return f"d2:hasValue({ref_expressions[0]})"

    @implements(TriccOperator.ISNOTTRUE)
    def tricc_operation_isnottrue(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]} != true"

    @implements(TriccOperator.ISNOTFALSE)
    def tricc_operation_isnotfalse(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]} != false"

    def tricc_operation_notexist(self, ref_expressions, original_references=None):
        return f"!d2:hasValue({ref_expressions[0]})"

    @implements(TriccOperator.CASE)
    def tricc_operation_case(self, ref_expressions, original_references=None):
        # Simplified case handling
        parts = []
        for i in range(0, len(ref_expressions), 2):
            if i + 1 < len(ref_expressions):
                parts.append(f"if({ref_expressions[i]}, {ref_expressions[i+1]})")
        return " || ".join(parts)

    @implements(TriccOperator.IFS)
    def tricc_operation_ifs(self, ref_expressions, original_references=None):
        # [[cond, value], …, default?] → nested if(), as tricc_operation_if (empty when none)
        if ref_expressions and isinstance(ref_expressions[0], list):
            expr = "''"
            items = list(ref_expressions)
            if not isinstance(items[-1], list):
                expr = str(items.pop())
            for cond, value in reversed(items):
                expr = self.tricc_operation_if([cond, value, expr])
            return expr
        return self.tricc_operation_case(ref_expressions[1:])

    @implements(TriccOperator.LIST_IF)
    def tricc_operation_list_if(self, ref_expressions, original_references=None):
        """Decision table ``rule_order`` result, space-separated as in XLSForm."""
        items = [
            self.tricc_operation_if([i[0], i[1], "''"]) if isinstance(i, list) else str(i) for i in ref_expressions
        ]
        if not items:
            return "''"
        if len(items) == 1:
            return items[0]
        separator = ", ' ', "
        return f"d2:concatenate({separator.join(items)})"

    @implements(TriccOperator.FLOOR)
    def tricc_operation_floor(self, ref_expressions, original_references=None):
        return f"d2:floor({ref_expressions[0]})"

    @implements(TriccOperator.IF)
    def tricc_operation_if(self, ref_expressions, original_references=None):
        return f"if({ref_expressions[0]}, {ref_expressions[1]}, {ref_expressions[2]})"

    @implements(TriccOperator.CONTAINS)
    def tricc_operation_contains(self, ref_expressions, original_references=None):
        return f"d2:contains({ref_expressions[0]}, {ref_expressions[1]})"

    @implements(TriccOperator.EXISTS)
    def tricc_operation_exists(self, ref_expressions, original_references=None):
        parts = []
        for ref in ref_expressions:
            parts.append(f"d2:hasValue({ref})")
        return " && ".join(parts)

    @implements(TriccOperator.CAST_NUMBER)
    def tricc_operation_cast_number(self, ref_expressions, original_references=None):
        return f"d2:toNumber({ref_expressions[0]})"

    @implements(TriccOperator.CAST_INTEGER)
    def tricc_operation_cast_integer(self, ref_expressions, original_references=None):
        return f"d2:toNumber({ref_expressions[0]})"

    @implements(TriccOperator.ZSCORE)
    def tricc_operation_zscore(self, ref_expressions, original_references=None):
        # Placeholder - would need specific implementation
        return f"zscore({','.join(ref_expressions)})"

    @implements(
        TriccOperator.DATETIME_TO_DECIMAL,
        doc="Written d2:daysBetween(date, '1970-01-01'): whole days, counted by DHIS2 from the date to "
            "1970-01-01; the time of day is dropped.",
    )
    def tricc_operation_datetime_to_decimal(self, ref_expressions, original_references=None):
        return f"d2:daysBetween({ref_expressions[0]}, '1970-01-01')"

    @implements(TriccOperator.ROUND)
    def tricc_operation_round(self, ref_expressions, original_references=None):
        # the DHIS2 expression grammar writes a power with ^
        return scaled_round(ref_expressions, original_references, "d2:round({})", " / ", "(10 ^ {})")

    @implements(TriccOperator.IZSCORE)
    def tricc_operation_izscore(self, ref_expressions, original_references=None):
        return f"izscore({','.join(ref_expressions)})"

    @implements(TriccOperator.CONCATENATE)
    def tricc_operation_concatenate(self, ref_expressions, original_references=None):
        return f"d2:concatenate({','.join(ref_expressions)})"
