import csv
import logging
import os
import json
import uuid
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
    TriccNodeSelect,
    TriccNodeSelectOne,
    TriccNodeDisplayModel,
)

from tricc_oo.models.calculate import TriccNodeDisplayCalculateBase, TriccNodeDiagnosis
from tricc_oo.models.ordered_set import OrderedSet

logger = logging.getLogger("default")

# uuid5 namespace of the form, encounter-type and concept UUIDs: keep it, or the UUIDs of
# forms built earlier change
UUID_NAMESPACE = uuid.UUID('12345678-1234-5678-9abc-def012345678')
# CIEL answer concepts for yes / no
CIEL_YES = "1065AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
CIEL_NO = "1066AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
# OpenMRS concept datatype of an obs question, by its form-engine rendering
DATATYPE_BY_RENDERING = {
    "number": "Numeric",
    "text": "Text",
    "textarea": "Text",
    "date": "Date",
    "datetime": "Datetime",
    "radio": "Coded",
    "checkbox": "Coded",
    "select": "Coded",
    "multiCheckbox": "Coded",
}
# columns of the Initializer concepts CSV (openmrs-module-initializer, domain "concepts")
CONCEPT_COLUMNS = [
    "Uuid", "Void/Retire", "Fully specified name:en", "Short name:en", "Description:en",
    "Data class", "Data type", "Answers", "Allow decimals",
]


@register_output_strategy("OpenMRSStrategy")
class OpenMRSStrategy(InlineDecisionTables, BaseOutPutStrategy):
    capabilities = Capabilities(
        key="openmrs",
        description="OpenMRS forms.",
        retrieval_contexts=(),
        populate_contexts=(),
        data_types=("note", "select_one", "select_multiple", "select_yesno", "integer", "decimal", "text", "date"),
        features=(),
    )
    processes = ["main"]
    project = None
    output_path = None

    def __init__(self, project, output_path):
        super().__init__(project, output_path)
        form_id = self.project.intervention_name() or "openmrs_form"
        self.form_data = {
            "$schema": "http://json.openmrs.org/form.schema.json",
            "name": form_id,
            "uuid": str(uuid.uuid5(UUID_NAMESPACE, form_id)),
            "encounterType": str(uuid.uuid5(UUID_NAMESPACE, f"{form_id}_encounter_type")),
            "processor": "EncounterFormProcessor",
            # the O3 patient chart lists published forms only (fix/20261204-openmrs-metadata.md)
            "published": True,
            "retired": False,
            "version": "1.0",
            "availableIntents": [
                {
                    "intent": "*",
                    "display": form_id
                }
            ],
            "referencedForms": [],
            "encounter": form_id,
            "pages": []
        }
        self.field_counter = 1
        self.questions_temp = []  # Temporary storage for questions with ordering info
        self.processing_order = 0  # Counter to track processing order
        self.current_segment = None
        self.current_activity = None
        self.concept_map = {}
        # concepts the form uses, written for the Initializer (fix/20261204-openmrs-metadata.md)
        self.answer_concepts = {}  # uuid -> row, answers first so the questions can list them
        self.question_concepts = {}  # uuid -> row
        self.calculated_fields = []  # Store calculated fields to add to first section of each page
        self.calculated_fields_added = set()  # Track which pages have had calculated fields added

    def get_export_name(self, r):
        if isinstance(r, TriccNodeSelectOption):
            return self.get_option_value(r.name)
        elif isinstance(r, str):
            return self.get_option_value(r)
        elif isinstance(r, (TriccStatic, TriccReference, TriccNull)):
            if isinstance(r.value, str):
                return self.get_option_value(r.value)
            elif isinstance(r.value, bool):
                return str(r.value).lower()
            else:
                return r.value
        else:
            return get_export_name(r)  # Assuming r is a node

    def generate_id(self, name):
        return str(uuid.uuid5(UUID_NAMESPACE, name))

    def get_option_value(self, option_name):
        if option_name == 'true':
            return TriccStatic(True)
        elif option_name == 'false':
            return TriccStatic(False)
        return self.concept_map.get(option_name, option_name)

    def answer_concept(self, option_name):
        """Concept UUID of an answer: the value the O3 form engine stores when it is chosen.

        ``true`` / ``false`` (yes/no) are the CIEL answers; other options have their uuid5 concept.
        """
        concept_val = self.get_option_value(option_name)
        if concept_val == TriccStatic(False):
            return CIEL_NO
        if concept_val == TriccStatic(True):
            return CIEL_YES
        return concept_val

    def select_answer_literal(self, select, value, value_expr):
        """Quoted answer concept for ``value`` compared with the select ``select``.

        Conditions refer to an option by its name (``TriccStatic('no')`` or the option node); the
        field's value is the answer concept UUID, so that is what the expression must compare with.
        Anything that is not an option name is returned as written (``value_expr``).
        """
        if isinstance(value, TriccNodeSelectOption):
            name = value.name
        elif isinstance(value, TriccStatic) and isinstance(value.value, str):
            name = value.value
        else:
            return value_expr
        options = getattr(select, 'options', None) or {}
        option = next((o for o in options.values() if o.name == name), None)
        if option is None and options:
            logger.warning(f"OpenMRS: {name!r} is not an option of {get_export_name(select)}")
        return f"'{self.answer_concept(option.name if option else name)}'"

    @staticmethod
    def _select_of(original_references):
        select = original_references[0] if original_references else None
        return select if isinstance(select, TriccNodeSelect) else None

    def get_tricc_operation_expression(self, operation):
        # Similar to HTML, but for JSON, perhaps convert to string expressions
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

        # build lower level
        writer = self.operator_method(operation.operator)  # @implements (feature/20261226-function-registry.md)
        if writer is not None:
            return writer(ref_expressions, original_references)
        else:
            raise NotImplementedError(
                f"This type of operation '{operation.operator}' is not supported in this strategy"
            )

    def execute(self):
        version = datetime.datetime.now().strftime("%Y%m%d%H%M")
        logger.info(f"build version: {version}")
        self.inject_version(version)
        if "main" in self.project.start_pages:
            self.process_base(self.project.start_pages, pages=self.project.pages, version=version)
        else:
            logger.critical("Main process required")

        logger.info("generate the relevance based on edges")
        # self.process_relevance(self.project.start_pages, pages=self.project.pages)

        logger.info("generate the calculate based on edges")
        self.process_calculate(self.project.start_pages, pages=self.project.pages)

        logger.info("generate the export format")
        self.process_export(self.project.start_pages, pages=self.project.pages)

        logger.info("create calculation page")
        self.create_calculation_page()

        logger.info("print the export")
        self.export(self.project.start_pages, version=version)

    def map_tricc_type_to_rendering(self, node):
        """O3 form-engine rendering of a question.

        Selects are ``radio`` / ``checkbox``, not ``select`` (dropdown) / ``multiCheckbox``:
        the O3 form engine (3.8.0) freezes when a calculated field reads a dropdown
        (fix/20261204-openmrs-dropdown-freeze.md).
        """
        mapping = {
            'text': 'text',
            'integer': 'number',
            'decimal': 'number',
            'date': 'date',
            'datetime': 'datetime',
            'select_one': 'radio',
            'select_multiple': 'checkbox',
            'select_yesno': 'radio',
            'not_available': 'checkbox',
            'note': 'markdown'
        }

        # if issubclass(node.__class__, TriccNodeSelectYesNo):
        #     return 'select'
        return mapping.get(node.tricc_type, 'text')

    def generate_base(self, node, processed_nodes, **kwargs):
        if generate_base(node, processed_nodes, **kwargs):
            if getattr(node, 'name', '') not in ('true', 'false'):
                self.concept_map[node.name] = self.generate_id(self.get_export_name(node))
            return True
        return False

    def generate_relevance(self, node, processed_nodes=None, **kwargs):
        """No relevance pass: ``generate_question`` writes it as ``hide.hideWhenExpression``."""
        return None

    def validate(self):
        """Check that the written form is JSON with a ``pages`` list (no OpenMRS server call)."""
        form_id = self.project.intervention_name() or "openmrs_form"
        path = os.path.join(self.output_path, f"{form_id}.json")
        try:
            with open(path, encoding="utf-8") as file:
                form = json.load(file)
        except (OSError, ValueError) as error:
            logger.error(f"OpenMRS form {path} cannot be read: {error}")
            return False
        if not isinstance(form.get("pages"), list):
            logger.error(f"OpenMRS form {path} has no pages")
            return False
        return True

    @staticmethod
    def clean_label(node):
        """Label of a form field: no-break spaces replaced, trimmed; ``""`` when the node has none.

        Calculate-like nodes (end, activity end, exclusive) have no label and become hidden
        calculated fields, so nothing is shown for them.
        """
        return (getattr(node, 'label', None) or '').replace('\u00a0', ' ').strip()

    def generate_question(self, node):
        if issubclass(node.__class__, TriccNodeDisplayModel) and not isinstance(node, TriccNodeSelectOption):
            question = {
                "label": self.clean_label(node),
                "type": "obs" if issubclass(node.__class__, TriccNodeInputModel) else 'control',
                "questionOptions": {
                    "rendering": self.map_tricc_type_to_rendering(node),
                    "concept": self.generate_id(self.get_export_name(node))
                },
                "required": bool(getattr(node, 'required', False)),
                "unspecified": False,
                "id": self.get_export_name(node),
                "uuid": self.generate_id(self.get_export_name(node))
            }
            if node.tricc_type == 'integer':
                # the concept does not allow decimals: refuse them when entered, not on save
                question['questionOptions']["disallowDecimals"] = True
            if node.image:
                question['questionOptions']["imageUrl"] = node.image
            if node.hint:
                question["questionInfo"] = node.hint
            if node.tricc_type in ['select_one', 'select_multiple']:
                # labelTrue = None
                # labelFalse = None
                # Add answers if options
                if hasattr(node, 'options'):
                    answers = []
                    for opt in node.options.values():
                        display = getattr(opt, 'label', opt.name)
                        # All options use UUIDs: the same value the conditions compare with
                        answers.append({
                            "label": display,
                            "concept": self.answer_concept(opt.name),
                            })
                    question["questionOptions"]["answers"] = answers
                else:
                    question["questionOptions"]["answers"] = []
                # Set concept for the question itself if it's a coded question
                # if issubclass(node.__class__, TriccNodeSelectYesNo):
                #     question["questionOptions"]["toggleOptions"] = {
                #         "labelTrue": labelTrue,
                #         "labelFalse": labelFalse
                #     }

            relevance = None
            if hasattr(node, 'relevance') and node.relevance:
                relevance = node.relevance
            if hasattr(node, 'expression') and node.expression:
                relevance = node.expression
            if relevance:
                relevance_str = self.convert_expression_to_string(not_clean(relevance))
                if relevance_str and relevance_str != 'false':
                    question["hide"] = {
                        "hideWhenExpression": f"{relevance_str}"
                    }
            if question["type"] == "obs":
                self.add_concepts(node, question)
            return question
        elif issubclass(node.__class__, TriccNodeDisplayCalculateBase):
            expression = getattr(node, 'expression', None)
            if expression:
                question = {
                    "id": self.get_export_name(node),
                    "type": "obs" if isinstance(node, TriccNodeDiagnosis) else "control",
                    "label": self.clean_label(node),
                    "hide": {
                        "hideWhenExpression": "true"
                    },
                    "questionOptions": {
                        "calculate": {
                            "calculateExpression": self.convert_expression_to_string(expression)
                        }
                    }
                }
                # Collect calculated fields to add to first section of each page
                self.calculated_fields.append(question)
                return None  # Don't return the question, it will be added to first section
        return None

    def add_concepts(self, node, question):
        """Record the concepts an obs question needs: its own and its generated answers."""
        options = question["questionOptions"]
        datatype = DATATYPE_BY_RENDERING.get(options["rendering"])
        if datatype is None:
            return
        answer_uuids = []
        for opt in getattr(node, 'options', {}).values() if datatype == "Coded" else []:
            concept = self.answer_concept(opt.name)
            answer_uuids.append(concept)
            if concept in (CIEL_YES, CIEL_NO) or concept in self.answer_concepts:
                continue
            self.answer_concepts[concept] = {
                "Uuid": concept,
                "Fully specified name:en": f"TRICC answer {opt.name}",
                "Short name:en": self.clean_label(opt),
                "Data class": "Misc",
                "Data type": "N/A",
            }
        concept = options["concept"]
        if concept in self.answer_concepts or concept in self.question_concepts:
            logger.warning(f"OpenMRS: concept {concept} of {question['id']} is already used, not redefined")
            return
        self.question_concepts[concept] = {
            "Uuid": concept,
            "Fully specified name:en": f"TRICC {question['id']}",
            "Short name:en": question["label"],
            "Description:en": question["label"],
            "Data class": "Question",
            "Data type": datatype,
            "Answers": ";".join(answer_uuids),
            "Allow decimals": ("Yes" if node.tricc_type == 'decimal' else "No") if datatype == "Numeric" else "",
        }

    def export_metadata(self, form_id):
        """Write ``configuration/`` for the OpenMRS Initializer module next to the form.

        - ``ampathforms/<form_id>.json``: the form (Initializer creates the form and its
          ``JSON schema`` resource);
        - ``encountertypes/<form_id>.csv``: the encounter type, named as the form's ``encounter``;
        - ``concepts/<form_id>.csv``: one concept per obs question (datatype from the rendering,
          answers, ``Allow decimals`` for decimals) and the generated answer concepts; CIEL yes/no
          are expected on the server.

        Copy the folder into the server's ``configuration`` directory and restart OpenMRS.
        """
        config = os.path.join(self.output_path, "configuration")
        for domain in ("ampathforms", "encountertypes", "concepts"):
            os.makedirs(os.path.join(config, domain), exist_ok=True)
        with open(os.path.join(config, "ampathforms", f"{form_id}.json"), 'w', encoding="utf-8") as f:
            json.dump(self.form_data, f, indent=2)
        with open(os.path.join(config, "encountertypes", f"{form_id}.csv"), 'w', encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["Uuid", "Void/Retire", "Name", "Description"])
            writer.writerow([
                self.form_data["encounterType"], "", self.form_data["encounter"], f"TRICC form {self.form_data['name']}"
            ])
        with open(os.path.join(config, "concepts", f"{form_id}.csv"), 'w', encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=CONCEPT_COLUMNS, restval="")
            writer.writeheader()
            writer.writerows(list(self.answer_concepts.values()) + list(self.question_concepts.values()))
        logger.info(f"Exported OpenMRS Initializer metadata to {config}")

    def generate_calculate(self, node, processed_nodes, **kwargs):
        return generate_calculate(node, processed_nodes, **kwargs)

    def process_export(self, start_pages, **kwargs):
        self.activity_export(start_pages["main"], **kwargs)

    def activity_export(self, activity, processed_nodes=None, **kwargs):
        if processed_nodes is None:
            processed_nodes = OrderedSet()
        stashed_nodes = OrderedSet()
        # The stashed node are all the node that have all their prevnode processed but not from the same group
        # This logic works only because the prev node are ordered by group/parent ..
        groups = {}
        cur_group = activity
        groups[activity.id] = 0
        path_len = 0
        process = ["main"]
        # keep the versions on the group id, max version
        self.start_page(cur_group)
        self.start_section(cur_group)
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
        # we save the survey data frame
        # MANAGE STASHED NODES
        prev_stashed_nodes = stashed_nodes.copy()
        loop_count = 0
        len_prev_processed_nodes = 0
        while len(stashed_nodes) > 0:
            self.questions_temp = []  # Reset for new section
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
                # while len(stashed_nodes)>0 and isinstance(s_node,TriccGroup):
                #    s_node = stashed_nodes.pop()
                if s_node.group is None:
                    logger.critical("ERROR group is none for node {}".format(s_node.get_name()))
                # arrange empty group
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
                # add end group if new node where added OR if the previous end group was removed
                # if two line then empty group
                if len(self.questions_temp) > 0:
                    # Add questions to current section
                    for q_item in sorted(self.questions_temp, key=lambda x: x['processing_order']):
                        if self.current_section:
                            self.current_section["questions"].append(q_item['question'])
                    cur_group = s_node.group

        return processed_nodes

    def generate_export(self, node, processed_nodes, **kwargs):
        if not is_ready_to_process(node, processed_nodes, strict=False):
            return False

        # Process references to ensure dependencies are handled
        if not process_reference(
            node, processed_nodes, {}, replace_reference=False, codesystems=kwargs.get("codesystems", None)
        ):
            return False

        if node not in processed_nodes:
            if self.current_segment != getattr(node.activity.root, 'process', self.current_segment):
                self.start_page(node.activity)
            if self.current_activity != node.group:
                self.start_section(node.activity)
            question = self.generate_question(node)
            if question:
                # Store question with processing order
                # self.questions_temp.append({
                #     'question': question,
                #     'processing_order': self.processing_order,
                #     'node_id': getattr(node, 'id', '')
                # })
                self.processing_order += 1
                self.field_counter += 1
                self.form_data['pages'][-1]['sections'][-1]['questions'].append(question)

        # Set form name from the start page label if available
        if hasattr(self.project.start_pages["main"], 'label') and self.project.start_pages["main"].label:
            self.form_data["name"] = self.project.start_pages["main"].label.strip()
        elif hasattr(node, 'label') and node.label:
            name = node.label if isinstance(node.label, str) else str(node.label)
            self.form_data["name"] = name.strip()
        return True

    def export(self, start_pages, version):
        form_id = self.project.intervention_name() or "openmrs_form"
        file_name = f"{form_id}.json"
        newpath = os.path.join(self.output_path, file_name)
        if not os.path.exists(self.output_path):
            os.makedirs(self.output_path)

        with open(newpath, 'w') as f:
            json.dump(self.form_data, f, indent=2)
        logger.info(f"Exported OpenMRS form to {newpath}")
        self.export_metadata(form_id)

    def get_tricc_operation_operand(self, r):
        if isinstance(r, TriccOperation):
            return self.get_tricc_operation_expression(r)
        elif isinstance(r, TriccNull):
            return "null"
        elif isinstance(r, TriccReference):
            return self.get_export_name(r.value)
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
            return str(r).lower()
        elif isinstance(r, TriccNodeSelectOption):
            option = self.get_option_value(r.name)
            if r.name in ('true', 'false'):
                return option
            return f"'{option}'"
        elif issubclass(r.__class__, TriccNodeInputModel):
            return self.get_export_name(r)
        elif issubclass(r.__class__, TriccNodeSelect):
            return "(" + self.get_export_name(r) + " ?? [])"
        elif issubclass(r.__class__, TriccNodeBaseModel):
            return self.get_export_name(r)
        else:
            raise NotImplementedError(f"This type of node {r.__class__} is not supported within an operation")

    def convert_expression_to_string(self, expression):
        # Convert to string expression for JSON
        if isinstance(expression, TriccOperation):
            return self.get_tricc_operation_expression(expression)
        else:
            return self.get_tricc_operation_operand(expression)

    # Operation methods similar, but for string expressions
    @implements(TriccOperator.EQUAL)
    def tricc_operation_equal(self, ref_expressions, original_references=None):
        if ref_expressions[1] == TriccStatic(True) or ref_expressions[1] is True or ref_expressions[1] == 'true':
            return f"{self._boolean(ref_expressions, '===', CIEL_YES, 'true')}"
        elif ref_expressions[1] == TriccStatic(False) or ref_expressions[1] is False or ref_expressions[1] == 'false':
            return f"{self._boolean(ref_expressions, '===', CIEL_NO, 'false')}"
        select = self._select_of(original_references)
        if select is not None:
            return f"{ref_expressions[0]} === " + self.select_answer_literal(
                select, original_references[1], ref_expressions[1])
        return f"{ref_expressions[0]} === {ref_expressions[1]}"

    @implements(TriccOperator.NOTEQUAL)
    def tricc_operation_not_equal(self, ref_expressions, original_references=None):
        if ref_expressions[1] == TriccStatic(True) or ref_expressions[1] is True or ref_expressions[1] == 'true':
            return f"!{self._boolean(ref_expressions, '===', CIEL_YES, 'true')}"
        elif ref_expressions[1] == TriccStatic(False) or ref_expressions[1] is False or ref_expressions[1] == 'false':
            return f"!{self._boolean(ref_expressions, '===', CIEL_NO, 'false')}"
        select = self._select_of(original_references)
        if select is not None:
            return f"{ref_expressions[0]} !== " + self.select_answer_literal(
                select, original_references[1], ref_expressions[1])
        return f"{ref_expressions[0]} !== {ref_expressions[1]}"

    # JavaScript: ``&&`` binds tighter than ``||``
    def logic_or_operators(self):
        return ("||",)

    # a number is true from 1 (TRICC reads 1 / 0 as true / false)
    def number_truth(self, value: bool) -> str:
        return ">= 1" if value else "=== 0"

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
        return "(" + " + ".join(ref_expressions) + ")"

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
        """True when the answer (second reference) is chosen in the select (first reference).

        The engine stores the answer concept UUID: a string for select_one, a list for
        select_multiple, ``undefined`` / ``null`` while nothing is chosen. ``===`` and
        ``(x ?? []).includes`` do not throw on an empty field.
        """
        select = self._select_of(original_references)
        field = ref_expressions[0]
        value = ref_expressions[1]
        if select is not None:
            value = self.select_answer_literal(select, original_references[1], value)
            if isinstance(select, TriccNodeSelectOne):
                return f"({field} === {value})"
        return f"(({field} ?? []).includes({value}))"

    @implements(TriccOperator.COUNT)
    def tricc_operation_count(self, ref_expressions, original_references=None):
        return f"({ref_expressions[0]} ?? []).length"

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
        return f"coalesce({','.join(ref_expressions)})"

    def tricc_operation_module(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]} % {ref_expressions[1]}"

    @implements(TriccOperator.NATIVE)
    def tricc_operation_native(self, ref_expressions, original_references=None):
        if len(ref_expressions) > 0:
            return f"{ref_expressions[0]}({','.join(ref_expressions[1:])})"

    @implements(TriccOperator.ISTRUE)
    def tricc_operation_istrue(self, ref_expressions, original_references=None):
        # return f"{ref_expressions[0]} === true"
        return f"{self._boolean(ref_expressions, '===', CIEL_YES, 'true')}"

    @implements(TriccOperator.ISFALSE)
    def tricc_operation_isfalse(self, ref_expressions, original_references=None):
        # return f"{ref_expressions[0]} === false"
        return f"{self._boolean(ref_expressions, '===', CIEL_NO, 'false')}"

    @implements(TriccOperator.PARENTHESIS)
    def tricc_operation_parenthesis(self, ref_expressions, original_references=None):
        return f"({ref_expressions[0]})"

    @implements(TriccOperator.BETWEEN)
    def tricc_operation_between(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]} >= {ref_expressions[1]} && {ref_expressions[0]} < {ref_expressions[2]}"

    @implements(TriccOperator.ISNULL)
    def tricc_operation_isnull(self, ref_expressions, original_references=None):
        return f"isEmpty({ref_expressions[0]})"

    @implements(TriccOperator.ISNOTNULL)
    def tricc_operation_isnotnull(self, ref_expressions, original_references=None):
        return f"!isEmpty{ref_expressions[0]})"

    @implements(TriccOperator.ISNOTTRUE)
    def tricc_operation_isnottrue(self, ref_expressions, original_references=None):
        # return f"{ref_expressions[0]} !== true"
        return f"!{self._boolean(ref_expressions, '===', CIEL_YES, 'true')}"

    @implements(TriccOperator.ISNOTFALSE)
    def tricc_operation_isnotfalse(self, ref_expressions, original_references=None):
        # return f"{ref_expressions[0]} !== false"
        return f"!{self._boolean(ref_expressions, '===', CIEL_NO, 'false')}"

    def _boolean(self, ref_expressions, operator, answer_uuid, bool_val='false'):
        return f"({ref_expressions[0]} {operator} {bool_val} || {ref_expressions[0]} {operator} '{answer_uuid}')"

    def tricc_operation_notexist(self, ref_expressions, original_references=None):
        return f"typeof {ref_expressions[0]} === 'undefined'"

    @implements(TriccOperator.CASE)
    def tricc_operation_case(self, ref_expressions, original_references=None):
        # Simplified, assuming list of conditions
        parts = []
        for i in range(0, len(ref_expressions), 2):
            if i + 1 < len(ref_expressions):
                parts.append(f"if({ref_expressions[i]}, {ref_expressions[i+1]})")
        return " || ".join(parts)  # Simplified

    @implements(TriccOperator.IFS)
    def tricc_operation_ifs(self, ref_expressions, original_references=None):
        # [[cond, value], …, default?] → (c1) ? v1 : (c2) ? v2 : default (null when none)
        if ref_expressions and isinstance(ref_expressions[0], list):
            expr = "null"
            items = list(ref_expressions)
            if not isinstance(items[-1], list):
                expr = str(items.pop())
            for cond, value in reversed(items):
                expr = f"(({cond}) ? {value} : {expr})"
            return expr
        # Similar to case
        return self.tricc_operation_case(ref_expressions[1:])

    @implements(TriccOperator.LIST_IF)
    def tricc_operation_list_if(self, ref_expressions, original_references=None):
        """Decision table ``rule_order`` result, space-separated as in XLSForm."""
        items = [f"(({i[0]}) ? {i[1]} : null)" if isinstance(i, list) else str(i) for i in ref_expressions]
        return f"[{', '.join(items)}].filter(v => v !== null).join(' ')"

    @implements(TriccOperator.FLOOR)
    def tricc_operation_floor(self, ref_expressions, original_references=None):
        return f"Math.floor({ref_expressions[0]})"

    @implements(TriccOperator.POWER)
    def tricc_operation_power(self, ref_expressions, original_references=None):
        return f"Math.pow({ref_expressions[0]}, {ref_expressions[1]})"

    @implements(TriccOperator.IF)
    def tricc_operation_if(self, ref_expressions, original_references=None):
        return f"if({ref_expressions[0]}, {ref_expressions[1]}, {ref_expressions[2]})"

    @implements(TriccOperator.CONTAINS)
    def tricc_operation_contains(self, ref_expressions, original_references=None):
        return f"contains({ref_expressions[0]}, {ref_expressions[1]})"

    @implements(TriccOperator.EXISTS)
    def tricc_operation_exists(self, ref_expressions, original_references=None):
        parts = []
        for ref in ref_expressions:
            parts.append(f"!isEmpty{ref})")
        return " && ".join(parts)

    @implements(TriccOperator.CAST_NUMBER)
    def tricc_operation_cast_number(self, ref_expressions, original_references=None):
        return f"Number({ref_expressions[0]})"

    @implements(TriccOperator.CAST_INTEGER)
    def tricc_operation_cast_integer(self, ref_expressions, original_references=None):
        return f"Number({ref_expressions[0]})"

    @implements(TriccOperator.ZSCORE)
    def tricc_operation_zscore(self, ref_expressions, original_references=None):
        # Simplified, assuming params
        return f"zscore({','.join(ref_expressions)})"

    @implements(TriccOperator.DATETIME_TO_DECIMAL)
    def tricc_operation_datetime_to_decimal(self, ref_expressions, original_references=None):
        return f"decimal-date-time({ref_expressions[0]})"

    @implements(TriccOperator.ROUND)
    def tricc_operation_round(self, ref_expressions, original_references=None):
        return scaled_round(ref_expressions, original_references, "Math.round({})", " / ", "Math.pow(10, {})")

    @implements(TriccOperator.IZSCORE)
    def tricc_operation_izscore(self, ref_expressions, original_references=None):
        return f"izscore({','.join(ref_expressions)})"

    @implements(TriccOperator.CONCATENATE)
    def tricc_operation_concatenate(self, ref_expressions, original_references=None):
        return f"concat({','.join(ref_expressions)})"

    def clean_sections(self):
        if (
            self.form_data['pages']
            and self.form_data['pages'][-1]
            and self.form_data['pages'][-1]['sections']
            and self.form_data['pages'][-1]['sections'][-1]
        ):
            if len(self.form_data['pages'][-1]['sections'][-1]['questions']) == 0:
                self.form_data['pages'][-1]['sections'].pop()

    def clean_pages(self):
        if self.form_data['pages'] and self.form_data['pages'][-1]:
            if len(self.form_data['pages'][-1]['sections']) == 0:
                self.form_data['pages'].pop()

    def start_page(self, activity_node):
        # Add more operations as needed...
        """Start a new page for an activity"""
        self.clean_sections()
        self.clean_pages()
        page_label = getattr(activity_node.root, 'process', None)
        self.current_segment = page_label
        # Set process from id if not set
        default_label = f"Page {len(self.form_data['pages']) + 1}"

        if page_label is None:
            label = getattr(activity_node, 'label', None)
            if label is None:
                page_label = default_label
            else:
                page_label = label
        page_label = page_label.replace('\u00a0', ' ').strip()
        self.form_data["pages"].append({
            "label": page_label,
            "sections": []
        })
        if activity_node.relevance:
            relevance_str = self.convert_expression_to_string(not_clean(activity_node.relevance))
            if relevance_str and relevance_str != 'false':
                self.form_data["pages"][-1]["hide"] = {
                    "hideWhenExpression": f"{relevance_str}"
                }
        logger.debug(f"Started page: {page_label}")

    def start_section(self, group_node):
        """Start a new section for a group"""
        self.clean_sections()
        self.current_activity = group_node
        # Set process from id if not set
        default_label = f"Section {len(self.form_data['pages'][-1]['sections']) + 1}"
        if hasattr(group_node, 'root'):
            section_label = getattr(group_node.root, 'label', None)
        else:
            section_label = getattr(group_node, 'label', None)
        if section_label is None:
            label = getattr(group_node, 'label', None)
            if label is None:
                section_label = default_label
            else:
                section_label = label
        section_label = section_label.replace('\u00a0', ' ').strip()
        self.form_data['pages'][-1]['sections'].append({
            "label": section_label,
            "questions": []
        })

        if group_node.relevance:
            relevance_str = self.convert_expression_to_string(not_clean(group_node.relevance))
            if relevance_str and relevance_str != 'false':
                self.form_data["pages"][-1]['sections'][-1]["hide"] = {
                    "hideWhenExpression": f"{relevance_str}"
                }
        logger.debug(f"Started section: {section_label}")

    def create_calculation_page(self):
        """Create a dedicated page for all calculated fields"""
        if self.calculated_fields:
            self.clean_sections()
            self.clean_pages()
            page = {
                "label": "Calculations",
                "sections": [
                    {
                        "label": "Calculations",
                        "questions": self.calculated_fields
                    }
                ]
            }
            self.form_data["pages"].append(page)
            logger.debug("Created calculation page")

    def inject_version(self, version):
        """Store the build version on the form and in a hidden ``version`` field.

        The O3 form engine has no ``version()`` function, so the version is written as a
        string literal at build time (as XLSForm writes it in ``settings``).
        """
        self.form_data["version"] = version
        question = {
            "id": "version",
            "type": "control",
            "label": "",
            "hide": {
                "hideWhenExpression": "true"
            },
            "questionOptions": {
                "calculate": {
                    "calculateExpression": f"'{version}'"
                }
            }
        }
        # Collect calculated fields to add to first section of each page
        self.calculated_fields.insert(0, question)
