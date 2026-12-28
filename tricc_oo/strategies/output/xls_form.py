"""
Strategy to build the skyp logic following the XLSForm way

"""

import datetime
import logging
import os
import re
from contextlib import contextmanager
from typing import Tuple
import pandas as pd
from pyxform import create_survey_from_xls

from tricc_oo.visitors.calls import inline_function_call
from tricc_oo.converters.utils import xpath_literal
from tricc_oo.models.base import (
    TriccOperator,
    TriccOperation, TriccNull, TriccStatic, TriccReference
)
from tricc_oo.models.ordered_set import OrderedSet
from tricc_oo.models.calculate import (
    TriccNodeDisplayCalculateBase,
    TriccNodeActivityStart,
    TriccNodePopulate,
)
from tricc_oo.models.tricc import (
    TriccNodeActivity,
    TriccNodeBaseModel,
    TriccNodeSelectOption,
    TriccNodeSelect,
    TriccNodeInputModel,
    TriccNodeDisplayModel,
    TriccNodeMainStart,
    TRICC_FALSE_VALUE,
    TRICC_TRUE_VALUE,
)
from tricc_oo.converters.tricc_to_xls_form import get_export_name, BOOLEAN_MAP
from tricc_oo.converters.retrieval import is_retrieval_node
from tricc_oo.converters.fhir.populate_helper import is_derived_populate

from tricc_oo.models.lang import SingletonLangClass

from tricc_oo.visitors.tricc import (
    check_stashed_loop,
    walktrhough_tricc_node_processed_stached,
    generate_calculate,
    generate_base,
)
from tricc_oo.serializers.xls_form_translations import default_language_setting, translate_frames
from tricc_oo.serializers.xls_form import (
    CHOICE_MAP,
    SURVEY_MAP,
    end_group,
    generate_xls_form_export,
    get_export_group_name,
    get_export_group_required,
    start_group,
)
from tricc_oo.strategies.output.base_output_strategy import BaseOutPutStrategy, bracket_arithmetic, scaled_round
from tricc_oo.strategies.registry import register_output_strategy
from tricc_oo.strategies.output.capabilities import Capabilities
from tricc_oo.strategies.output.registry import implements

logger = logging.getLogger("default")


"""
    The XLSForm strategy is a strategy that will generate the XLSForm logic
    The XLSForm logic is a logic that is based on the XLSForm format
    The XLSForm format is a format that is used by the ODK Collect application
    The ODK Collect application is an application that is used to collect data on mobile devices

    document below function

    generate_xls_form_condition
    generate_xls_form_relevance
    generate_xls_form_calculate
    generate_xls_form_export
    start_group
    end_group
    walktrhough_tricc_node_processed_stached
    check_stashed_loop
    generate_xls_form_export
    generate_xls_form_export

"""
langs = SingletonLangClass()

OPERATOR_COALESCE_FALLBACK = {
    TriccOperator.ISTRUE: 0,
    TriccOperator.ISFALSE: 1,
    TriccOperator.ISNOTTRUE: 0,
    TriccOperator.ISNOTFALSE: 1,
    TriccOperator.MORE: -2147483648,
    TriccOperator.MORE_OR_EQUAL: -2147483648,
    TriccOperator.LESS: 2147483647,
    TriccOperator.LESS_OR_EQUAL: 2147483647,
    TriccOperator.CONTAINS: "''",
    TriccOperator.SELECTED: "''",
}


@register_output_strategy("XLSFormStrategy")
class XLSFormStrategy(BaseOutPutStrategy):
    # what this output supports (feature/20261226-statements-from-code.md): @tricc/capabilities-xlsform
    capabilities = Capabilities(
        key="xlsform",
        description="XLSForm (ODK) forms.",
        retrieval_contexts=("custom",),
        populate_contexts=(),
        data_types=("note", "select_one", "select_multiple", "select_yesno", "integer", "decimal", "text", "date"),
        features=("decision_table_calls",),
    )
    # Feature.DECISION_TABLE_CALLS keeps decision table calls (DMN_CALL): large tables are read from an instance
    # XPath has no null: an empty answer makes a test false
    null_values = False
    # the node whose `calculation` cell is being written (see value_owner); None elsewhere
    _value_owner = None
    pd.set_option("display.max_colwidth", None)
    df_survey = pd.DataFrame(columns=SURVEY_MAP.keys())
    df_calculate = pd.DataFrame(columns=SURVEY_MAP.keys())
    df_choice = pd.DataFrame(columns=CHOICE_MAP.keys())
    calculates = {}
    # add save nodes and merge nodes

    def clean_coalesce(self, expression):
        if re.match(r"^coalesce\(\${[^}]+},''\)$", str(expression)):
            return str(expression[9:-4])
        return str(expression)

    def generate_base(
        self, node, processed_nodes=None, stashed_nodes=None, process=None, warn=False, **kwargs
    ):
        return generate_base(
            node,
            processed_nodes=processed_nodes,
            stashed_nodes=stashed_nodes,
            process=process,
            warn=warn,
            **kwargs,
        )

    def generate_relevance(
        self, node, processed_nodes=None, stashed_nodes=None, process=None, warn=False, **kwargs
    ):
        # Relevance is serialised during generate_export from node.relevance
        # (computed in load_calculate). This pass is a no-op so the shared
        # execute() pipeline can call process_relevance for every strategy.
        return True

    def generate_calculate(
        self, node, processed_nodes=None, stashed_nodes=None, process=None, warn=False, **kwargs
    ):
        return generate_calculate(
            node,
            processed_nodes=processed_nodes,
            stashed_nodes=stashed_nodes,
            process=process,
            warn=warn,
            **kwargs,
        )

    def __init__(self, project, output_path):
        super().__init__(project, output_path)
        # per instance: the class-level frames are mutated in place and would carry
        # rows (e.g. choices) from one build into the next in the same process
        self.df_survey = pd.DataFrame(columns=SURVEY_MAP.keys())
        self.df_calculate = pd.DataFrame(columns=SURVEY_MAP.keys())
        self.df_choice = pd.DataFrame(columns=CHOICE_MAP.keys())
        # (sheet, key) -> (node, column uses), to translate rows at export
        self.translation_rows = {}
        # decision tables read from a secondary instance in this form, by id
        self.instance_tables = {}
        self.do_clean()

    def apply_translations(self):
        """One text column per tricc.yaml language (no-op without parameters.languages)."""
        self.df_survey, self.df_choice = translate_frames(self, self.project, self.df_survey, self.df_choice)

    def default_language_setting(self):
        return default_language_setting(self.project)

    def do_clean(self, **kwargs):
        self.calculates = {}
        self.used_calculates = {}

    def get_kwargs(self):
        return {
            "df_survey": self.df_survey,
            "df_choice": self.df_choice,
            "df_calculate": self.df_calculate,
            "calculates": self.calculates,
        }

    def generate_export(
        self, node, processed_nodes=None, stashed_nodes=None, process=None, warn=False, **kwargs
    ):
        return generate_xls_form_export(
            self,
            node,
            processed_nodes=processed_nodes,
            stashed_nodes=stashed_nodes,
            process=process,
            warn=warn,
            **kwargs,
        )

    #: retrieval functions this output asks as questions at the start of the form, having no
    #: record to read them from (feature/20261227-odk-facility-questions.md)
    ASKED_RETRIEVAL_FUNCTIONS: Tuple[str, ...] = ("FacilityValue",)

    def asks_retrieval(self, retrieval) -> bool:
        """Whether ``retrieval`` is a question at the start of the form, not a calculation."""
        return retrieval.effective_function in self.ASKED_RETRIEVAL_FUNCTIONS

    def retrieval_expression(self, retrieval) -> str:
        """XLSForm calculation of a project retrieval (feature/20261109-project-retrievals.md).

        Plain XLSForm has no record to read from: only ``custom`` retrievals, with their
        ``text/x-xlsform`` expression, are exported; strategies with a data source override it.
        A facility value is asked instead (``asks_retrieval``): no calculation.

        Raises:
            TriccRetrievalError: A function without mapping, or no ``text/x-xlsform`` expression.
        """
        from tricc_oo.converters.retrieval import XLSFORM_LANGUAGE, custom_expression, unsupported

        if retrieval.effective_function is None:
            return custom_expression(retrieval, XLSFORM_LANGUAGE, type(self).__name__)
        if self.asks_retrieval(retrieval):
            return ""
        raise unsupported(retrieval, type(self).__name__)

    def get_retrieval_lines(self) -> list:
        """One hidden ``calculate`` row ``r_<name>`` per used retrieval (not the asked ones)."""
        from tricc_oo.serializers.xls_form import get_input_calc_line

        calculation = list(SURVEY_MAP).index("calculation")
        rows = []
        for node in getattr(self.project, "retrieval_nodes", None) or []:
            if self.asks_retrieval(node.retrieval):
                continue
            row = get_input_calc_line(node)
            row[calculation] = self.retrieval_expression(node.retrieval)
            rows.append(row)
        return rows

    def _asked_retrieval_label(self, node) -> str:
        """The display of the concept a retrieval reads, else its own label."""
        from tricc_oo.converters.datadictionnary import find_concept

        code_systems = getattr(self.project, "code_systems", None)
        code = getattr(node.retrieval, "reads_code", None)
        concept = find_concept(code_systems, code, None) if code_systems and code else None
        return getattr(concept, "display", None) or node.label or code or node.name

    def get_asked_retrieval_lines(self) -> tuple:
        """``(rows, choices)``: one question per asked retrieval, in a first page "Facility".

        Named ``r_<name>`` like the calculation it replaces, so references read the answer. A select
        of the project asking the read concept (the facility intervention) gives its answers;
        else the concept's data type (yes / no for a boolean). Not required, no relevance.
        """
        from tricc_oo.serializers.xls_form import get_input_calc_line

        nodes = [
            n for n in getattr(self.project, "retrieval_nodes", None) or [] if self.asks_retrieval(n.retrieval)
        ]
        if not nodes:
            return [], []
        lookup = getattr(self.project, "retrieval_answers", None)
        answers = lookup() if callable(lookup) else {}
        columns = list(SURVEY_MAP)
        rows, choices = [], []
        for node in nodes:
            codes = answers.get(getattr(node.retrieval, "reads_code", None) or "") or {}
            if codes and not node.option_codes:
                node.option_codes = dict(codes)
            elif not codes and (getattr(node.retrieval, "reads_data_type", None) or "").lower() == "coded":
                logger.warning(
                    f"retrieval {node.retrieval.code}: no select of the project asks "
                    f"{node.retrieval.reads_code!r}, the form asks it as text"
                )
            row = dict(zip(columns, get_input_calc_line(node)))
            row["type"], node_choices = self._populate_question_type(node)
            row["calculation"] = ""
            label = langs.get_trads(self._asked_retrieval_label(node), force_dict=True)
            for column, text in zip(langs.get_trads_map("label"), label.values()):
                row[column] = text
            rows.append([row[c] for c in columns])
            choices += node_choices
        group = dict.fromkeys(columns, "")
        group.update({"type": "begin_group", "name": "facility_values", "appearance": "field-list"})
        for column, text in zip(langs.get_trads_map("label"), langs.get_trads("Facility", force_dict=True).values()):
            group[column] = text
        end = dict.fromkeys(columns, "")
        end.update({"type": "end_group", "name": "facility_values_end"})
        return [[group[c] for c in columns]] + rows + [[end[c] for c in columns]], choices

    def inject_retrievals(self) -> None:
        """Put the retrieval rows at the top of the survey (once), the asked ones first."""
        if getattr(self, "_retrievals_injected", False):
            return
        self._retrievals_injected = True
        asked, choices = self.get_asked_retrieval_lines()
        rows = asked + self.get_retrieval_lines()
        if rows:
            df_rows = pd.DataFrame(rows, columns=SURVEY_MAP.keys())
            self.df_survey = pd.concat([df_rows, self.df_survey], ignore_index=True)
        for list_name, value, label in choices:
            choice = dict.fromkeys(CHOICE_MAP, "")
            choice.update({"list_name": list_name, "value": value})
            for column, text in zip(langs.get_trads_map("label"), langs.get_trads(label, force_dict=True).values()):
                choice[column] = text
            self.df_choice.loc[len(self.df_choice)] = [choice[c] for c in CHOICE_MAP]

    def inject_version(self):
        # Add hidden version field using ODK's version()
        empty = langs.get_trads("", force_dict=True)
        self.df_survey.loc[len(self.df_survey)] = [
            "hidden",
            "version",
            *list(empty.values()),  # label
            *list(empty.values()),  # hint
            *list(empty.values()),  # help
            "",  # default
            "hidden",  # appearance
            "",  # constraint
            *list(empty.values()),  # constraint_message
            "",  # relevance
            "",  # disabled
            "",  # required
            *list(empty.values()),  # required_message
            "",  # read only
            "version()",  # calculation
            "",  # trigger
            "",  # repeat_count
            "",  # image
            "",  # choice_filter
        ]

    def inject_table_instances(self) -> None:
        """The choice rows of the tables read from an instance, and a hidden select per table.

        The select (``relevant`` ``false()``) makes every pyxform version write the instance
        (feature/20261123-dmn-instance-lookup.md); a select needs labels, so each item is
        labelled with its name.
        """
        from tricc_oo.serializers.dmn_instance import instance_items, item_columns, list_name

        for table_id, (table, policy) in sorted(self.instance_tables.items()):
            name = list_name(table_id)
            if "list_name" in self.df_choice.columns and (self.df_choice["list_name"] == name).any():
                continue
            for column in item_columns(table):
                if column not in self.df_choice.columns:
                    self.df_choice[column] = ""
            rows = []
            for item in instance_items(table, policy):
                row = {c: "" for c in self.df_choice.columns}
                row.update({k: v for k, v in item.items() if k != "name"})
                row["list_name"], row["value"] = name, item["name"]
                for column in self.df_choice.columns:
                    if str(column).split("::")[0] == "label":
                        row[column] = item["name"]
                rows.append(row)
            self.df_choice = pd.concat([self.df_choice, pd.DataFrame(rows, columns=self.df_choice.columns)],
                                       ignore_index=True)
            select = {c: "" for c in self.df_survey.columns}
            select.update({"type": f"select_one {name}", "name": f"{name}_instance", "relevance": "false()"})
            for column in self.df_survey.columns:
                if str(column).split("::")[0] == "label":
                    select[column] = name
            self.df_survey.loc[len(self.df_survey)] = [select[c] for c in self.df_survey.columns]
            logger.info(f"decision table {table_id!r}: {len(rows)} rows in the instance {name!r}")

    def export(self, start_pages, version):
        form_id = self.project.intervention_name()
        if not form_id:
            logger.critical("form id required: set interventions[].name (or a project title)")
            exit(1)
        title = start_pages["main"].root.label
        if self.project is not None:
            title = self.project.export_form_title(title)
        file_name = form_id + ".xlsx"
        # make a 'settings' tab
        datetime.datetime.now()
        indx = [[1]]

        settings = {
            "form_title": title,
            "form_id": form_id,
            "version": version,
            "default_language": self.default_language_setting(),
            "style": "pages",
        }
        df_settings = pd.DataFrame(settings, index=indx)
        df_settings.head()

        newpath = os.path.join(self.output_path, file_name)
        # create newpath if it not exists
        if not os.path.exists(self.output_path):
            os.makedirs(self.output_path)

        self.inject_retrievals()
        self.inject_version()
        self.inject_table_instances()
        self.apply_translations()

        # create a Pandas Excel writer using XlsxWriter as the engine
        writer = pd.ExcelWriter(newpath, engine="xlsxwriter")
        self.df_survey.to_excel(writer, sheet_name="survey", index=False)
        self.df_choice.to_excel(writer, sheet_name="choices", index=False)
        df_settings.to_excel(writer, sheet_name="settings", index=False)

        # close the Pandas Excel writer and output the Excel file
        # writer.save()

        # run this on a windows python instance because if not then the generated xlsx file remains open
        writer.close()
        # writer.handles = None

    def process_export(self, start_pages, **kwargs):
        self.activity_export(start_pages["main"], **kwargs)
        self.inject_encounter_reads(start_pages["main"], **kwargs)

    def export_inputs(self, activity, inputs=None, _visited=None, **kwargs):
        """The populate nodes of ``activity`` and of the activities it contains, each page once.

        An activity can list itself, or a page already walked, among its nodes (a page reached
        by ``goto``); those are skipped so the walk ends."""
        inputs = [] if inputs is None else inputs
        visited = set() if _visited is None else _visited
        visited.add(id(activity))
        for node in activity.nodes.values():
            if isinstance(node, TriccNodeActivity):
                if id(node) not in visited:
                    inputs = self.export_inputs(node, inputs, visited, **kwargs)
            # retrievals get their own rows (XLSFormStrategy.get_retrieval_lines)
            elif isinstance(node, TriccNodePopulate) and not is_retrieval_node(node) \
                    and not is_derived_populate(node) and all(n is not node for n in inputs):
                inputs.append(node)
        return inputs

    #: populate ``data_type`` (Questionnaire item type) -> XLSForm question type
    POPULATE_QUESTION_TYPES = {
        "integer": "integer",
        "decimal": "decimal",
        "quantity": "decimal",
        "date": "date",
        "datetime": "dateTime",
        "string": "text",
    }

    def _populate_question_type(self, node) -> tuple:
        """``(type, choices)`` of the question asking ``node`` again: a select of its answer codes
        (``option_codes``: label -> code); yes / no for a boolean, a proposed diagnosis
        (``Condition``) or its accept / reject answer; else by ``data_type`` (text when unknown)."""
        option_codes = getattr(node, "option_codes", None) or {}
        list_name = f"{get_export_name(node)}_values"
        if option_codes:
            return f"select_one {list_name}", [(list_name, code, label) for label, code in option_codes.items()]
        # a boolean, a proposed diagnosis (Condition) or its accept / reject answer (true / false)
        if (
            getattr(node, "data_type", None) == "boolean"
            or getattr(node, "concept_type", None) == "Condition"
            or str(node.name).startswith("pre_final.")
        ):
            return f"select_one {list_name}", [
                (list_name, BOOLEAN_MAP[str(TRICC_TRUE_VALUE)], "Yes"),
                (list_name, BOOLEAN_MAP[str(TRICC_FALSE_VALUE)], "No"),
            ]
        return self.POPULATE_QUESTION_TYPES.get(getattr(node, "data_type", None) or "", "text"), []

    def inject_encounter_reads(self, activity, **kwargs) -> None:
        """Ask again each populate node (``requires`` encounter reads ``load_<concept>`` /
        ``<concept>_Vv_1``, patient or location populates): an ODK form reads no record.

        One question each, not required, no relevance, with the concept's label and type, in a
        first page "Values recorded earlier" (fix/20261206-cdss-encounter-read-rows.md). They are
        not walked: CHT writes them in its ``inputs`` group instead. A name already in the survey
        keeps its row.
        """
        from tricc_oo.serializers.xls_form import get_input_calc_line

        names = set(self.df_survey["name"])
        columns = list(SURVEY_MAP)
        rows, choices = [], []
        for node in self.export_inputs(activity, **kwargs):
            row = dict(zip(columns, get_input_calc_line(node)))
            if row["name"] in names:
                continue
            names.add(row["name"])
            row["type"], node_choices = self._populate_question_type(node)
            row["calculation"] = ""
            label = langs.get_trads(node.label or node.name, force_dict=True)
            for column, text in zip(langs.get_trads_map("label"), label.values()):
                row[column] = text
            rows.append([row[c] for c in columns])
            choices += node_choices
        if not rows:
            return
        group = dict.fromkeys(columns, "")
        group.update({"type": "begin_group", "name": "values_recorded_earlier", "appearance": "field-list"})
        for column, text in zip(
            langs.get_trads_map("label"), langs.get_trads("Values recorded earlier", force_dict=True).values()
        ):
            group[column] = text
        end = dict.fromkeys(columns, "")
        end.update({"type": "end_group", "name": "values_recorded_earlier_end"})
        rows = [[group[c] for c in columns]] + rows + [[end[c] for c in columns]]
        self.df_survey = pd.concat([pd.DataFrame(rows, columns=columns), self.df_survey], ignore_index=True)
        for list_name, value, label in choices:
            choice = dict.fromkeys(CHOICE_MAP, "")
            choice.update({"list_name": list_name, "value": value})
            for column, text in zip(langs.get_trads_map("label"), langs.get_trads(label, force_dict=True).values()):
                choice[column] = text
            self.df_choice.loc[len(self.df_choice)] = [choice[c] for c in CHOICE_MAP]

    def activity_export(self, activity, processed_nodes=None, **kwargs):
        if processed_nodes is None:
            processed_nodes = OrderedSet()
        stashed_nodes = OrderedSet()
        priority_map = {}
        # The stashed node are all the node that have all their prevnode processed but not from the same group
        # This logic works only because the prev node are ordered by group/parent ..
        skip_header = 0
        groups = {}
        cur_group = activity
        groups[activity.id] = 0
        path_len = 0
        process = ["main"]
        # keep the vesrions on the group id, max version
        start_group(
            self,
            cur_group=cur_group,
            groups=groups,
            processed_nodes=processed_nodes,
            process=process,
            **self.get_kwargs(),
        )
        walktrhough_tricc_node_processed_stached(
            activity.root,
            self.generate_export,
            processed_nodes,
            stashed_nodes,
            path_len,
            cur_group=activity.root.group,
            process=process,
            recursive=False,
            **self.get_kwargs(),
            priority_map=priority_map
        )
        end_group(self, cur_group=activity, groups=groups, **self.get_kwargs())
        # we save the survey data frame
        df_survey_final = pd.DataFrame(columns=SURVEY_MAP.keys())
        if len(self.df_survey) > (2 + skip_header):
            df_survey_final = self.df_survey
        # MANAGE STASHED NODES
        prev_stashed_nodes = stashed_nodes.copy()
        loop_count = 0
        len_prev_processed_nodes = 0
        while len(stashed_nodes) > 0:
            self.df_survey = pd.DataFrame(columns=SURVEY_MAP.keys())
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
                start_group(
                    self,
                    cur_group=s_node.group,
                    groups=groups,
                    processed_nodes=processed_nodes,
                    process=process,
                    relevance=True,
                    **self.get_kwargs(),
                )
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
                    **self.get_kwargs(),
                    priority_map=priority_map
                )
                # add end group if new node where added OR if the previous end group was removed
                end_group(self, cur_group=s_node.group, groups=groups, **self.get_kwargs())
                # if two line then empty grou
                if len(self.df_survey) > (2 + skip_header):
                    if cur_group == s_node.group:
                        if len(df_survey_final):
                            df_survey_final.drop(index=df_survey_final.index[-1], axis=0, inplace=True)
                            self.df_survey = self.df_survey[(1 + skip_header):]
                        df_survey_final = pd.concat([df_survey_final, self.df_survey], ignore_index=True)

                    else:
                        logger.debug(
                            "printing group {}::{}::{}::{}".format(
                                s_node.group.__class__,
                                s_node.group.get_name(),
                                s_node.id,
                                s_node.group.instance,
                            )
                        )
                        df_survey_final = pd.concat([df_survey_final, self.df_survey], ignore_index=True)
                    cur_group = s_node.group

        # add the calulate
        self.df_calculate = self.df_calculate.dropna(axis=0, subset=["calculation"])
        df_empty_calc = self.df_calculate[self.df_calculate["calculation"] == ""]
        self.df_survey.reset_index(drop=True, inplace=True)
        self.df_calculate.reset_index(drop=True, inplace=True)
        self.df_calculate = self.df_calculate.drop(df_empty_calc.index)
        self.df_survey = pd.concat([df_survey_final, self.df_calculate], ignore_index=True)
        df_duplicate = self.df_calculate[self.df_calculate.duplicated(subset=["calculation"], keep="first")]
        # self.df_survey=self.df_survey.drop_duplicates(subset=['name'])
        for index, drop_calc in df_duplicate.iterrows():
            # remove the duplicate
            replace_name = False
            # find the actual calcualte
            similar_calc = self.df_survey[
                (drop_calc["calculation"] == self.df_survey["calculation"]) & (self.df_survey["type"] == "calculate")
            ]
            same_calc = self.df_survey[self.df_survey["name"] == drop_calc["name"]]
            if len(same_calc) > 1:
                # check if all calc have the same name
                if len(same_calc) == len(similar_calc):
                    # drop all but one
                    self.df_survey.drop(same_calc.index[1:])
                elif len(same_calc) < len(similar_calc):
                    self.df_survey.drop(same_calc.index)
                    replace_name = True
            elif len(same_calc) == 1:
                self.df_survey.drop(similar_calc.index)
                replace_name = True

            if replace_name:
                save_calc = self.df_survey[
                    (drop_calc["calculation"] == self.df_survey["calculation"])
                    & (self.df_survey["type"] == "calculate")
                ]
                if len(save_calc) >= 1:
                    save_calc = save_calc.iloc[0]
                    if save_calc["name"] != drop_calc["name"]:
                        self.df_survey.replace(
                            "${" + drop_calc["name"] + "}",
                            "${" + save_calc["name"] + "}",
                        )
                else:
                    logger.critical(
                        "duplicate reference not found for calculation: {}".format(drop_calc["calculation"])
                    )
        for index, empty_calc in df_empty_calc.iterrows():
            self.df_survey.replace("${" + empty_calc["name"] + "}", "1", regex=True)

        # TODO try to reinject calc to reduce complexity
        for i, c in self.df_calculate[~self.df_calculate["name"].isin(self.df_survey["name"])].iterrows():
            real_calc = re.find(r"^number\((.+)\)$", c["calculation"])
            if real_calc is not None and real_calc != "":
                self.df_survey[~self.df_survey["name"] == c["name"]].replace(real_calc, "${" + c["name"] + "}")

        df_duplicate = self.df_survey[self.df_survey.duplicated(subset=["name"], keep="first")]
        for index, duplicate in df_duplicate.iterrows():
            logger.critical(f"duplicate survey name: {duplicate['name']}")
        self.df_survey.reset_index(drop=True, inplace=True)
        return processed_nodes

    @staticmethod
    def null_literal(operation):
        """XPath has no null: ``''`` where a text or a list is expected (``coalesce`` and the
        operations that return one), else ``false()``, an unknown test."""
        if operation.operator == TriccOperator.COALESCE or operation.get_datatype() in ("string", "list"):
            return "''"
        return "false()"

    def get_tricc_operation_expression(self, operation):
        return self.serialize_simplified(operation, self._tricc_operation_expression)

    def _tricc_operation_expression(self, operation):
        ref_expressions = []
        original_references = []
        if not hasattr(operation, "reference"):
            return self.get_tricc_operation_operand(operation)
        if getattr(operation, "operator", None) == TriccOperator.DMN_CALL:
            return self.table_call_expression(operation)
        if getattr(operation, "operator", None) == TriccOperator.FUNCTION_CALL:
            # a calculate function's hidden calculate: its body (feature/20261227-function-bodies.md)
            return inline_function_call(operation, self.get_tricc_operation_expression, type(self).__name__)

        operator = getattr(operation, "operator", "")
        coalesce_fallback = OPERATOR_COALESCE_FALLBACK[operator] if operator in OPERATOR_COALESCE_FALLBACK else "''"
        for r in operation.reference:
            original_references.append(r)
            if isinstance(r, list):
                r_expr = [
                    (
                        self.get_tricc_operation_expression(sr)
                        if isinstance(sr, TriccOperation)
                        else self.null_literal(operation)
                        if isinstance(sr, TriccNull)
                        else self.get_tricc_operation_operand(sr, coalesce_fallback)
                    )
                    for sr in r
                ]
            elif isinstance(r, TriccOperation):
                r_expr = self.get_tricc_operation_expression(r)
            elif isinstance(r, TriccNull):
                r_expr = self.null_literal(operation)
            else:
                r_expr = self.get_tricc_operation_operand(r, coalesce_fallback)
            if isinstance(r_expr, TriccReference):
                r_expr = self.get_tricc_operation_operand(r_expr, coalesce_fallback)
            ref_expressions.append(r_expr)

        # build lower level
        writer = self.operator_method(operation.operator)  # @implements (feature/20261226-function-registry.md)
        if writer is not None:
            return writer(ref_expressions, original_references)
        else:
            raise NotImplementedError(
                f"This type of opreation '{operation.operator}' is not supported in this strategy"
            )

    @implements(TriccOperator.COUNT)
    def tricc_operation_count(self, ref_expressions, original_references=None):
        return f"count-selected({self.clean_coalesce(ref_expressions[0])})"

    @implements(TriccOperator.MULTIPLIED)
    def tricc_operation_multiplied(self, ref_expressions, original_references=None):
        return "*".join(bracket_arithmetic(ref_expressions, original_references))

    @implements(TriccOperator.DIVIDED)
    def tricc_operation_divided(self, ref_expressions, original_references=None):
        a, b = bracket_arithmetic(ref_expressions, original_references)[:2]
        return f"{a} div {b}"

    @implements(TriccOperator.MODULO)
    def tricc_operation_modulo(self, ref_expressions, original_references=None):
        a, b = bracket_arithmetic(ref_expressions, original_references)[:2]
        return f"{a} mod {b}"

    @implements(TriccOperator.POWER)
    def tricc_operation_power(self, ref_expressions, original_references=None):
        return f"pow({ref_expressions[0]}, {ref_expressions[1]})"

    @implements(TriccOperator.COALESCE)
    def tricc_operation_coalesce(self, ref_expressions, original_references=None):
        if len(ref_expressions) <= 1:
            return ref_expressions[0] if ref_expressions else ""
        result = ref_expressions[-1]
        for expr in reversed(ref_expressions[:-1]):
            result = f"coalesce({self.clean_coalesce(expr)}, {result})"
        return result

    def tricc_operation_module(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]} mod {ref_expressions[1]}"

    @implements(TriccOperator.MINUS)
    def tricc_operation_minus(self, ref_expressions, original_references=None):
        parts = bracket_arithmetic(ref_expressions, original_references)
        if len(parts) > 1:
            return " - ".join(parts)
        elif len(parts) == 1:
            return f"-{parts[0]}"

    @implements(TriccOperator.PLUS)
    def tricc_operation_plus(self, ref_expressions, original_references=None):
        return " + ".join(bracket_arithmetic(ref_expressions, original_references))

    @implements(TriccOperator.NOT)
    def tricc_operation_not(self, ref_expressions, original_references=None):
        return f"not({ref_expressions[0]})"

    @implements(TriccOperator.AND)
    def tricc_operation_and(self, ref_expressions, original_references=None):
        if len(ref_expressions) == 1:
            return ref_expressions[0]
        if len(ref_expressions) > 1:
            ref_expressions = [
                (f"({r})" if isinstance(r, str) and any(op in r for op in [" or ", " + ", " - "]) else r)
                for r in ref_expressions
            ]
            return " and ".join(map(str, ref_expressions))
        else:
            return "1"

    @implements(TriccOperator.OR)
    def tricc_operation_or(self, ref_expressions, original_references=None):
        if len(ref_expressions) == 1:
            return ref_expressions[0]
        if len(ref_expressions) > 1:
            ref_expressions = [
                (f"({r})" if isinstance(r, str) and any(op in r for op in [" and ", " + ", " - "]) else r)
                for r in ref_expressions
            ]
            return " or ".join(map(str, ref_expressions))
        else:
            return "1"

    @implements(TriccOperator.NATIVE)
    def tricc_operation_native(self, ref_expressions, original_references=None):
        """A native function call; ``GetChoiceName(value, field)`` becomes ``jr:choice-name``.

        The field argument of ``jr:choice-name`` is the field reference written as a string
        (``'${field}'``), through ``xpath_literal`` (fix/20261125-xpath-text-literals.md).
        """
        if len(ref_expressions) > 0:
            if ref_expressions[0].startswith(("'", "`",)):
                ref_expressions[0] = ref_expressions[0][1:-1]
            if ref_expressions[0] == "GetChoiceName":
                field = xpath_literal(self.clean_coalesce(ref_expressions[2]))
                return f"jr:choice-name({self.clean_coalesce(ref_expressions[1])}, {field})"
            elif ref_expressions[0] == "GetFacilityParam":
                return "0"
                # return f"jr:choice-name({','.join(ref_expressions[1:])})"
            else:
                return f"{ref_expressions[0]}({','.join(map(str, ref_expressions[1:]))})"

    # XPath: ``and`` binds tighter than ``or``. The and / or writers bracket on their own (any
    # operand holding `` or ``); the contract is used where an ``and`` is built elsewhere.
    def logic_or_operators(self):
        return (" or ",)

    # booleans are 1 / 0 in the form (BOOLEAN_MAP): a number is true from 1
    def number_truth(self, value: bool) -> str:
        if value:
            return f">={BOOLEAN_MAP[str(TRICC_TRUE_VALUE)]}"
        return f"={BOOLEAN_MAP[str(TRICC_FALSE_VALUE)]}"

    @implements(TriccOperator.ISTRUE)
    def tricc_operation_istrue(self, ref_expressions, original_references=None):
        if str(BOOLEAN_MAP[str(TRICC_TRUE_VALUE)]).isnumeric():
            return f"{ref_expressions[0]}{self.number_truth(True)}"
        else:
            return f"{ref_expressions[0]}={BOOLEAN_MAP[str(TRICC_TRUE_VALUE)]}"

    @implements(TriccOperator.ISFALSE)
    def tricc_operation_isfalse(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]}{self.number_truth(False)}"

    @implements(TriccOperator.PARENTHESIS)
    def tricc_operation_parenthesis(self, ref_expressions, original_references=None):
        return f"({ref_expressions[0]})"

    @implements(TriccOperator.SELECTED)
    def tricc_operation_selected(self, ref_expressions, original_references=None):
        """``selected(field, value)`` per value, joined with ``or``.

        A string is an operand already written as XPath; an option or another value (a number)
        is written with ``xpath_literal`` (fix/20261125-xpath-text-literals.md).
        """
        parts = []
        for s in ref_expressions[1:]:
            if isinstance(s, str):
                cleaned_s = s
            elif isinstance(s, TriccNodeSelectOption):
                cleaned_s = xpath_literal(s.name)
            else:
                cleaned_s = xpath_literal(s)
            parts.append(f"selected({self.clean_coalesce(ref_expressions[0])}, {cleaned_s})")
        if len(parts) == 1:
            return parts[0]
        else:
            return self.tricc_operation_or(parts)

    @implements(TriccOperator.MORE_OR_EQUAL)
    def tricc_operation_more_or_equal(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]}>={ref_expressions[1]}"

    @implements(TriccOperator.LESS_OR_EQUAL)
    def tricc_operation_less_or_equal(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]}<={ref_expressions[1]}"

    @implements(TriccOperator.MORE)
    def tricc_operation_more(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]}>{ref_expressions[1]}"

    @implements(TriccOperator.LESS)
    def tricc_operation_less(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]}<{ref_expressions[1]}"

    @implements(TriccOperator.BETWEEN)
    def tricc_operation_between(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]}>={ref_expressions[1]} and {ref_expressions[0]} < {ref_expressions[2]}"

    @implements(TriccOperator.EQUAL)
    def tricc_operation_equal(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]}={ref_expressions[1]}"

    @implements(TriccOperator.NOTEQUAL)
    def tricc_operation_not_equal(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]}!={ref_expressions[1]}"

    @implements(TriccOperator.ISNULL)
    def tricc_operation_isnull(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]}=''"

    @implements(TriccOperator.ISNOTNULL)
    def tricc_operation_isnotnull(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]}!=''"

    @implements(TriccOperator.ISNOTTRUE)
    def tricc_operation_isnottrue(self, ref_expressions, original_references=None):
        if str(BOOLEAN_MAP[str(TRICC_TRUE_VALUE)]).isnumeric():
            return f"{ref_expressions[0]}<{BOOLEAN_MAP[str(TRICC_TRUE_VALUE)]}"
        else:
            return f"{ref_expressions[0]}!={BOOLEAN_MAP[str(TRICC_TRUE_VALUE)]}"

    @implements(TriccOperator.ISNOTFALSE)
    def tricc_operation_isnotfalse(self, ref_expressions, original_references=None):
        if str(BOOLEAN_MAP[str(TRICC_FALSE_VALUE)]).isnumeric():
            return f"{ref_expressions[0]}>{BOOLEAN_MAP[str(TRICC_FALSE_VALUE)]}"
        else:
            return f"{ref_expressions[0]}!={BOOLEAN_MAP[str(TRICC_FALSE_VALUE)]}"

    @implements(TriccOperator.NOTEXISTS)
    def tricc_operation_notexists(self, ref_expressions, original_references=None):
        return f"{ref_expressions[0]}=''"

    @implements(TriccOperator.CASE)
    def tricc_operation_case(self, ref_expressions, original_references=None):
        ifs = 0
        parts = []
        else_found = False
        if isinstance(ref_expressions[0], list):
            return self.tricc_operation_ifs(ref_expressions)
        for i in range(int(len(ref_expressions[1:]))):
            if isinstance(ref_expressions[i], list):
                parts.append(f"if({ref_expressions[0]}={ref_expressions[i+1][0]},{ref_expressions[i+1][1]}")
                ifs += 1
            else:
                else_found = True
                parts.append(ref_expressions[i+1])
        # join the if
        exp = ",".join(map(str, parts))
        # in case there is no default put ''
        if not else_found:
            exp += ",''"
        # add the closing )
        for i in range(ifs):
            exp += ")"
        return exp

    @implements(TriccOperator.IFS)
    def tricc_operation_ifs(self, ref_expressions, original_references=None):
        ifs = 0
        parts = []
        else_found = False
        for i in range(int(len(ref_expressions))):
            if isinstance(ref_expressions[i], list):
                parts.append(f"if({ref_expressions[i][0]},{ref_expressions[i][1]}")
                ifs += 1
            else:
                else_found = True
                parts.append(ref_expressions[i])
                break
        # join the if
        exp = ",".join(map(str, parts))
        # in case there is no default put ''
        if not else_found:
            exp += ",''"
        # add the closing )
        for i in range(ifs):
            exp += ")"
        return exp

    @implements(TriccOperator.LIST_IF)
    def tricc_operation_list_if(self, ref_expressions, original_references=None):
        """Decision table ``rule_order`` result: the values whose condition holds, space-separated.

        ``normalize-space(concat(if(c1, 'v1', ''), ' ', if(c2, 'v2', '')…))``, read by
        ``selected()`` and ``count-selected()`` (feature/20261123-decision-tables.md).
        """
        from tricc_oo.models.decision_table import DecisionTableError, list_value_message

        parts = []
        for i, item in enumerate(ref_expressions):
            original = (original_references or [None] * len(ref_expressions))[i]
            value = original[1] if isinstance(original, list) else original
            text = value.value if isinstance(value, TriccStatic) else None
            if isinstance(text, str) and re.search(r"\s", text.strip()):
                raise DecisionTableError("E_DMN_LIST_VALUE", list_value_message(text))
            if isinstance(item, list):
                parts.append(f"if({item[0]},{item[1]},'')")
            else:
                parts.append(str(item))
        if not parts:
            return "''"
        if len(parts) == 1:
            return f"normalize-space({parts[0]})"
        separator = ",' ',"
        return f"normalize-space(concat({separator.join(parts)}))"

    def check_list_values(self, table, policy, output) -> None:
        """XPath lists are space-separated: a ``rule_order`` output value cannot hold a space."""
        from tricc_oo.models.decision_table import DecisionTableError, list_value_message

        if policy != "rule_order" or table is None:
            return
        at = table.output_index(output) or 0
        for row in table.rules:
            value = row[len(table.inputs) + at] if len(row) > len(table.inputs) + at else ""
            if re.search(r"\s", value.strip()):
                raise DecisionTableError("E_DMN_LIST_VALUE", list_value_message(value))

    def table_call_operand(self, arg) -> str:
        """A ``DMN_CALL`` argument as an XPath value (empty when not entered)."""
        expr = (
            self.get_tricc_operation_expression(arg)
            if isinstance(arg, TriccOperation)
            else self.get_tricc_operation_operand(arg)
        )
        return self.clean_coalesce(expr)

    def table_call_expression(self, operation):
        """A kept decision table call (``DMN_CALL``): inline, or read from an instance when large.

        A table with more rows than ``decision_table_max_inline_rows`` (tricc.yaml, default 10)
        is read from the secondary instance ``dmn_<table>`` (feature/20261123-dmn-instance-lookup.md);
        CHT overrides this with its library.
        """
        from tricc_oo.serializers.dmn_instance import valid_row_count
        from tricc_oo.converters.decision_table import conversion_source

        table_id, policy, output = (r.value for r in operation.reference[1:4])
        table = (getattr(self.project, "decision_tables", None) or {}).get(table_id)
        limit = getattr(self.project, "decision_table_max_inline_rows", 10)
        if table is None or valid_row_count(table) <= limit:
            return self.get_tricc_operation_expression(operation.reference[0])
        self.check_list_values(table, policy, output)
        arguments = []
        for column, arg in zip(table.inputs, operation.reference[4:]):
            raw = self.table_call_operand(arg)
            source = conversion_source(arg)
            if source is not arg:  # a unit conversion: empty when its question is
                raw = f"if({self.table_call_operand(source)}='','',{raw})"
            number = f"int({raw})" if column.type == "integer" else f"number({raw})"

            def boolean_test(value, arg=arg):
                return self.get_tricc_operation_expression(
                    TriccOperation(TriccOperator.EQUAL, [arg, TriccStatic(value=value)])
                )

            arguments.append((raw, number, boolean_test))
        expression = self.table_lookup_expression(table, policy, output, arguments)
        previous = self.instance_tables.get(table_id)
        if previous is None or policy == "rule_order":
            self.instance_tables[table_id] = (table, policy)
        return expression

    def table_lookup_expression(self, table, policy, output, arguments) -> str:
        """The XPath reading the table's secondary instance ``dmn_<table>``:
        ``instance('dmn_t')/root/item[pred][1]/o0`` (``first``, ``unique``) or
        ``join(' ', instance('dmn_t')/root/item[pred]/o0)`` (``rule_order``).

        Args:
            arguments: Per input ``(raw, number, boolean_test)`` as XPath.
        """
        from tricc_oo.serializers.dmn_instance import list_name, output_column, table_tests

        tests = table_tests(table, policy, arguments, self)
        path = f"instance('{list_name(table.id)}')/root/item"
        predicate = f"[{' and '.join(tests)}]" if tests else ""
        out = output_column(table, output)
        if policy == "rule_order":
            return f"join(' ', {path}{predicate}/{out})"
        return f"{path}{predicate}[1]/{out}"

    # an item of the instance: its columns are child nodes; pyxform leaves empty cells out
    def table_item_column(self, name: str) -> str:
        return name

    def table_empty_test(self, raw: str) -> str:
        return f"{raw}=''"

    def table_not_empty_test(self, raw: str) -> str:
        return f"{raw}!=''"

    @implements(TriccOperator.FLOOR)
    def tricc_operation_floor(self, ref_expressions, original_references=None):
        # ODK XPath has no floor(); int() truncates, the same for the non-negative values
        # (ages, counts) a decision table rounds down.
        return f"int({ref_expressions[0]})"

    def get_empty_label(self):
        return "---"

    @implements(TriccOperator.IF)
    def tricc_operation_if(self, ref_expressions, original_references=None):
        return f"if({ref_expressions[0]},{ref_expressions[1]},{ref_expressions[2]})"

    @implements(TriccOperator.CONTAINS)
    def tricc_operation_contains(self, ref_expressions, original_references=None):
        return f"contains({self.clean_coalesce(ref_expressions[0])}, {self.clean_coalesce(ref_expressions[1])})"

    @implements(TriccOperator.EXISTS)
    def tricc_operation_exists(self, ref_expressions, original_references=None):
        parts = []
        for ref in ref_expressions:
            parts.append(self.tricc_operation_not_equal([self.tricc_operation_coalesce([ref, "''"]), "''"]))
        return self.tricc_operation_and(parts)

    @implements(TriccOperator.CAST_NUMBER)
    def tricc_operation_cast_number(self, ref_expressions, original_references=None):
        if isinstance(
            ref_expressions[0],
            (
                int,
                float,
            ),
        ):
            return f"{ref_expressions[0]}"
        elif not ref_expressions or ref_expressions[0] == "":
            logger.warning("empty cast number")
            return "0"
        elif (
            ref_expressions[0] == "true"
            or ref_expressions[0] is True
            or ref_expressions[0] == BOOLEAN_MAP[str(TRICC_TRUE_VALUE)]
        ):
            return 1
        elif (
            ref_expressions[0] == "false"
            or ref_expressions[0] is False
            or ref_expressions[0] == BOOLEAN_MAP[str(TRICC_FALSE_VALUE)]
        ):
            return 0
        else:
            return f"number({ref_expressions[0]})"

    @implements(TriccOperator.CAST_INTEGER)
    def tricc_operation_cast_integer(self, ref_expressions, original_references=None):
        if isinstance(
            ref_expressions[0],
            (
                int,
                float,
            ),
        ):
            return f"{ref_expressions[0]}"
        elif not ref_expressions or ref_expressions[0] == "":
            logger.warning("empty cast number")
            return "0"
        elif (
            ref_expressions[0] == "true"
            or ref_expressions[0] is True
            or ref_expressions[0] == BOOLEAN_MAP[str(TRICC_TRUE_VALUE)]
        ):
            return 1
        elif (
            ref_expressions[0] == "false"
            or ref_expressions[0] is False
            or ref_expressions[0] == BOOLEAN_MAP[str(TRICC_FALSE_VALUE)]
        ):
            return 0
        else:
            return f"int({ref_expressions[0]})"

    @implements(TriccOperator.DATETIME_TO_DECIMAL)
    def tricc_operation_datetime_to_decimal(self, ref_expressions, original_references=None):
        return f"decimal-date-time({ref_expressions[0]})"

    @implements(TriccOperator.ROUND)
    def tricc_operation_round(self, ref_expressions, original_references=None):
        return scaled_round(ref_expressions, original_references, "round({})", " div ", "pow(10, {})")

    def get_tricc_operation_operand(self, r, coalesce_fallback="''"):
        # function transform an object to XLSFORM value
        # @param r reference to be translated
        # Field refs become ${name} and $this becomes '.' (not a quoted/static name).
        if isinstance(r, TriccOperation):
            return self.get_tricc_operation_expression(r)
        elif isinstance(r, TriccNull):
            # XPath has no null: an unknown test is false
            return "false()"
        elif isinstance(r, TriccReference):
            if r.value == "$this":
                return "."
            name = get_export_name(r.value)
            if name == ".":
                return "."
            logger.warning(f"reference `{r.value}` still used in a calculate")
            return f"${{{name}}}"
        elif isinstance(r, (TriccStatic, str, int, float)):
            return get_export_name(r)

        elif isinstance(r, TriccNodeSelectOption):
            logger.debug(f"select option {r.get_name()} from {r.select.get_name()} was used as a reference")
            return get_export_name(r)
        elif isinstance(r, TriccNodeActivityStart):
            if get_export_group_required(r.activity):
                return f"${{{get_export_group_name(r.activity)}}}"
            else:
                return f"({self.get_tricc_operation_expression(r.relevance)})"
        elif isinstance(r, TriccNodeMainStart):
            return "1"
        elif issubclass(r.__class__, (TriccNodeInputModel, TriccNodeSelect)):
            return f"coalesce(${{{get_export_name(r)}}},{coalesce_fallback})"
        elif issubclass(r.__class__, TriccNodeBaseModel):
            return f"${{{get_export_name(r)}}}"
        else:
            raise NotImplementedError(f"This type of node {r.__class__} is not supported within an operation")

    @implements(TriccOperator.CONCATENATE)
    def tricc_operation_concatenate(self, ref_expressions, original_references=None):
        return f"concat({','.join(map(str, ref_expressions))})"

    @implements(TriccOperator.DIAGNOSIS_LIST)
    def tricc_operation_diagnosis_list(self, ref_expressions, original_references=None):
        """The display texts of the diagnoses that hold, each followed by a comma.

        ``concat(if(<dx> = 1, '<display>,', ''), …)``; the display text is written with
        ``xpath_literal`` (fix/20261125-xpath-text-literals.md).
        """
        from tricc_oo.converters.datadictionnary import lookup_codesystems_code

        parts = []
        for i, orig_ref in enumerate(original_references):
            expr = ref_expressions[i] if ref_expressions and i < len(ref_expressions) else None

            code = None
            # Use only original references for code lookup
            if isinstance(orig_ref, TriccReference):
                code = orig_ref.value
            elif issubclass(type(orig_ref), TriccNodeBaseModel):
                code = orig_ref.name
            else:
                logger.critical(f"Unexpected reference type: {type(orig_ref)}, value: {orig_ref}")
                exit(1)

            concept = lookup_codesystems_code(self.project.code_systems, code)
            if concept:
                display = getattr(concept, 'display', code)
            else:
                logger.warning(f"Diagnosis code '{code}' not found in codesystems")
                display = code

            # Always include comma after diagnosis name
            parts.append(f"if({expr} = 1, {xpath_literal(f'{display},')}, '')")

        if parts:
            return f"concat({','.join(parts)})"
        return "''"

    @implements(TriccOperator.FORMAT_DATE)
    def tricc_operation_format_date(self, ref_expressions, original_references=None):
        return f"format-date({ref_expressions[0]}, {ref_expressions[1]})"

    @implements(TriccOperator.LENGTH)
    def tricc_operation_length(self, ref_expressions, original_references=None):
        return f"string-length({ref_expressions[0]})"

    @implements(TriccOperator.NORMALIZE_SPACE)
    def tricc_operation_normalize_space(self, ref_expressions, original_references=None):
        return f"normalize-space({ref_expressions[0]})"

    @implements(TriccOperator.MATCHES)
    def tricc_operation_matches(self, ref_expressions, original_references=None):
        return f"regex({self.clean_coalesce(ref_expressions[0])}, {ref_expressions[1]})"

    @implements(TriccOperator.COUNT_SELECTED)
    def tricc_operation_count_selected(self, ref_expressions, original_references=None):
        return f"count-selected({ref_expressions[0]})"

    @implements(TriccOperator.TODAY)
    def tricc_operation_today(self, ref_expressions, original_references=None):
        return "today()"

    @implements(TriccOperator.NOW)
    def tricc_operation_now(self, ref_expressions, original_references=None):
        return "now()"

    @implements(TriccOperator.CONTENT_VERSION)
    def tricc_operation_content_version(self, ref_expressions, original_references=None):
        # Same value as the injected ``version`` row (fix/20261116-content-version-reference.md).
        return "version()"

    @implements(TriccOperator.ABS)
    def tricc_operation_abs(self, ref_expressions, original_references=None):
        return f"abs({ref_expressions[0]})"

    @implements(TriccOperator.MIN)
    def tricc_operation_min(self, ref_expressions, original_references=None):
        return f"min({', '.join(map(str, ref_expressions))})"

    @implements(TriccOperator.MAX)
    def tricc_operation_max(self, ref_expressions, original_references=None):
        return f"max({', '.join(map(str, ref_expressions))})"

    @implements(TriccOperator.SUM)
    def tricc_operation_sum(self, ref_expressions, original_references=None):
        return f"sum({', '.join(map(str, ref_expressions))})"

    @implements(TriccOperator.CAST_DATE)
    def tricc_operation_cast_date(self, ref_expressions, original_references=None):
        return f"date({ref_expressions[0]})"

    @contextmanager
    def value_owner(self, node):
        """Mark ``node`` as the field whose own ``calculation`` cell is being written.

        Only the strategies that refer to the field's current value (``.``) read it: CHT
        keeps what was typed in a question pre-filled from an earlier version
        (fix/20261209-cht-calculate-inherited-value.md).
        """
        previous = self._value_owner
        self._value_owner = node
        try:
            yield
        finally:
            self._value_owner = previous

    @implements(TriccOperator.GET_INHERITED_VALUE)
    def tricc_operation_get_inherited_value(self, ref_expressions, original_references=None):
        return self.tricc_operation_coalesce(ref_expressions, original_references=None)

    @implements(TriccOperator.GET_REPEATED_VALUE)
    def tricc_operation_get_repeated_value(self, ref_expressions, original_references=None):
        """Render the value operand of ``GetRepeatedValue(<concept>[, <slot>])``.

        The slot argument was consumed while resolving the reference, so the operand is
        already the capture node (its export name carries ``_Rr_<n>`` for ``n > 1``) —
        possibly wrapped in ``GET_INHERITED_VALUE`` when several versions/slots match.
        Rendering is therefore transparent: the trailing slot literal is dropped.

        Not delegated to ``tricc_operation_get_inherited_value`` on purpose: the CHT
        override of that method prepends ``"."`` (the current question's value), which is
        wrong for reading another node's slot.
        See ``feature/20260821-get-repeated-value-operation.md`` and
        ``feature/20260825-get-repeated-value-latest.md``.
        """
        self._assert_repeated_value_resolved(ref_expressions, original_references)
        return ref_expressions[0]

    def _assert_repeated_value_resolved(self, ref_expressions, original_references):
        """Stop the build when GetRepeatedValue did not resolve to a collected field.

        An unresolved concept would serialize as a string literal, and an empty operand
        list produces an empty calculate whose ``${name}`` references are later rewritten
        to ``1`` (including inside note labels), so both must fail loudly instead of
        exporting.
        """
        unresolved = None
        if original_references:
            concept = original_references[0]
            if isinstance(concept, (TriccStatic, TriccReference, TriccNull)):
                unresolved = str(getattr(concept, "value", concept))
        if ref_expressions and unresolved is None:
            return
        logger.critical(
            f"GetRepeatedValue('{unresolved or '?'}') could not be resolved: that concept "
            "is not collected earlier in the flow. Move the calculate after a capture of "
            "the concept, or use a populate node to read it from outside the form."
        )
        exit(1)

    def _get_trigger(self, expression):
        """ODK trigger column: comma-separated field refs (no coalesce(., …))."""
        refs = expression.get_references()
        parts = []
        for ref in refs:
            if issubclass(ref.__class__, (TriccNodeDisplayCalculateBase, TriccNodeDisplayModel)) and not isinstance(
                ref, TriccNodeSelectOption
            ):
                parts.append(f"${{{get_export_name(ref)}}}")
        return ",".join(parts)

    def validate(self):
        """Validate the generated XLS form using pyxform."""
        try:
            # Determine the XLS file path
            form_id = self.project.intervention_name()
            if form_id:
                xls_path = os.path.join(self.output_path, form_id + ".xlsx")

                if not os.path.exists(xls_path):
                    logger.error(f"XLS file not found: {xls_path}")
                    return False

                # Validate using pyxform
                survey = create_survey_from_xls(xls_path)
                xml_output = survey.to_xml()

                # Check if XML was generated successfully
                if xml_output and len(xml_output.strip()) > 0:
                    logger.info("XLSForm validation successful")
                    return True
                else:
                    logger.error("XLSForm validation failed: Empty XML output")
                    return False
            else:
                logger.error("Form ID not found for validation")
                return False
        except Exception as e:
            logger.error(f"XLSForm validation failed: {str(e)}")
            return False
