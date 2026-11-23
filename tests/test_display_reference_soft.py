"""``${name}`` in display text is a soft reference: it never blocks processing.

- a name the export provides itself (``version``) is kept and filled by the export;
- a name that only matches a note is kept as text, with a warning;
- a calculate still resolves, and the note still waits for it.

See fix/20261123-injection-blocks-processing.md.

Run with:
    python -m pytest tests/test_display_reference_soft.py -v
"""

import glob
import logging
import os
import tempfile

import pandas as pd

import tricc_oo.strategies  # noqa: F401  (registers the output strategies)
from tests.helpers import get_node_by_name, load_yaml_project
from tricc_oo.models.base import TriccReference
from tricc_oo.models.calculate import TriccNodeCalculate
from tricc_oo.models.message import TriccMessage
from tricc_oo.models.tricc import TriccNodeActivity, TriccNodeMainStart, TriccNodeNote
from tricc_oo.serializers.xls_form import CHOICE_MAP, SURVEY_MAP
from tricc_oo.strategies.output.fhir_form import FHIRStrategy
from tricc_oo.strategies.output.xls_form import XLSFormStrategy
from tricc_oo.strategies.registry import get_output_strategy
from tricc_oo.converters.xml_to_tricc import load_expressions
from tricc_oo.visitors.text_injection import export_provided_text_references, serialize_injection_for_js_text
from tricc_oo.visitors.tricc import (
    collect_display_reference_targets,
    is_display_reference_target,
    process_reference,
)

DATA = os.path.join(os.path.dirname(__file__), "data", "yaml")
EXPORT_FIELD = os.path.join(DATA, "display_ref_export_field.yaml")
NOTE_ONLY = os.path.join(DATA, "display_ref_note_only.yaml")
CALCULATE_ORDER = os.path.join(DATA, "display_ref_calculate_order.yaml")


def _node(project, name):
    for activity in project.pages.values():
        node = get_node_by_name(activity, name)
        if node is not None:
            return node
    raise AssertionError(f"no node named {name}")


def _refs(message):
    return [r for r in message.get_references()]


def _find_item(items, link_id):
    for item in items or []:
        if item.get("linkId") == link_id:
            return item
        found = _find_item(item.get("item"), link_id)
        if found is not None:
            return found
    return None


def _reset_xlsform():
    XLSFormStrategy.df_survey = pd.DataFrame(columns=SURVEY_MAP.keys())
    XLSFormStrategy.df_calculate = pd.DataFrame(columns=SURVEY_MAP.keys())
    XLSFormStrategy.df_choice = pd.DataFrame(columns=CHOICE_MAP.keys())


class TestExportField:
    def test_processing_completes_and_keeps_the_reference(self):
        project = load_yaml_project(EXPORT_FIELD)
        note = _node(project, "note_disclaimer")
        assert isinstance(note.label, TriccMessage)
        assert TriccReference("version") in _refs(note.label)
        assert serialize_injection_for_js_text(note.label) == "Content release ${version}"

    def test_xlsform_label_reads_the_version_field(self):
        _reset_xlsform()
        with tempfile.TemporaryDirectory() as out_dir:
            strategy = get_output_strategy("XLSFormStrategy")(load_yaml_project(EXPORT_FIELD), out_dir)
            strategy.execute()
            survey = pd.read_excel(glob.glob(os.path.join(out_dir, "*.xlsx"))[0], sheet_name="survey")
        label_col = next(c for c in survey.columns if str(c).startswith("label"))
        note = survey[survey["name"] == "note_disclaimer"]
        assert list(note[label_col]) == ["Content release ${version}"]
        assert list(survey[survey["name"] == "version"]["calculation"]) == ["version()"]

    def test_fhir_text_shows_the_build_version(self):
        project = load_yaml_project(EXPORT_FIELD)
        strategy = FHIRStrategy(project, "/tmp/display_ref_export_field_out")
        strategy.process_base(project.start_pages, pages=project.pages)
        strategy.process_display_text(project.start_pages, pages=project.pages)
        item = _find_item(strategy.questionnaires["main"]["item"], "note_disclaimer")
        expression = item["_text"]["extension"][0]["valueExpression"]["expression"]
        assert f"'{strategy.content_version}'" in expression
        assert "linkId='version'" not in expression

    def test_providers_are_listed_per_strategy(self):
        providers = export_provided_text_references()
        assert {"XLSFormStrategy", "XLSFormCHTStrategy", "FHIRStrategy", "OpenSRPStrategy"} <= set(
            providers["version"]
        )
        assert "HTMLStrategy" not in providers["version"]
        assert providers["patient_name"] == ["XLSFormCHTHFStrategy", "XLSFormCHTStrategy"]


class TestNoteOnly:
    def test_note_is_not_a_target_and_the_reference_is_kept_as_text(self, caplog):
        caplog.set_level(logging.WARNING, logger="default")
        project = load_yaml_project(NOTE_ONLY)
        note = _node(project, "note_show")
        assert TriccReference("remark") in _refs(note.label)
        assert serialize_injection_for_js_text(note.label) == "See ${remark}"
        assert any("${remark}" in r.getMessage() and "kept as text" in r.getMessage() for r in caplog.records)

    def test_note_is_not_a_display_reference_target(self):
        project = load_yaml_project(NOTE_ONLY)
        assert not is_display_reference_target(_node(project, "remark"))
        assert "remark" not in collect_display_reference_targets(project.pages)
        assert "age" in collect_display_reference_targets(project.pages)


class TestCalculate:
    def test_calculate_resolves_and_the_note_waits_for_it(self):
        project = load_yaml_project(CALCULATE_ORDER)
        note = _node(project, "note_double")
        calc = _node(project, "double_age")
        assert calc in list(note.label.children)
        assert not any(isinstance(r, TriccReference) for r in _refs(note.label))
        assert note.path_len >= calc.path_len

    def test_pending_target_elsewhere_defers(self):
        start = TriccNodeMainStart(id="start", name="start", label="Start")
        activity = TriccNodeActivity(id="act", name="act", root=start, label="Act")
        start.activity = start.group = activity
        note = TriccNodeNote(
            id="n1", name="note_calc", label="Value ${calc}", activity=activity, group=activity
        )
        activity.nodes = {start.id: start, note.id: note}
        load_expressions(note)
        kwargs = dict(processed_nodes={start}, calculates={}, replace_reference=True)
        # a calculate named `calc` exists elsewhere in the project and is not processed yet
        assert process_reference(note, display_targets={"calc"}, **kwargs) is False
        # no such calculate anywhere: kept as text, never blocks
        assert process_reference(note, display_targets=set(), **kwargs) is True
        assert TriccReference("calc") in _refs(note.label)

    def test_processed_calculate_in_another_activity_resolves(self):
        start = TriccNodeMainStart(id="start", name="start", label="Start")
        activity = TriccNodeActivity(id="act", name="act", root=start, label="Act")
        start.activity = start.group = activity
        other = TriccNodeActivity(id="other", name="other", root=start, label="Other")
        calc = TriccNodeCalculate(id="c1", name="calc", label="Calc", activity=other, group=other)
        note = TriccNodeNote(
            id="n1", name="note_calc", label="Value ${calc}", activity=activity, group=activity
        )
        activity.nodes = {start.id: start, note.id: note}
        load_expressions(note)
        assert process_reference(
            note, processed_nodes={start, calc}, calculates={}, replace_reference=True, display_targets={"calc"}
        ) is True
        assert calc in list(note.label.children)
