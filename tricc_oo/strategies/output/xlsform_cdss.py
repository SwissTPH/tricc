import logging
import re
from typing import List

from tricc_oo.models.tricc import TriccNodeActivity
from tricc_oo.models.calculate import TriccNodePopulate
from tricc_oo.converters.retrieval import is_retrieval_node
from tricc_oo.models.base import (
    TriccOperation,
    TriccOperator,
    TriccReference,
    TriccNull, TriccStatic,
)
from tricc_oo.converters.tricc_to_xls_form import get_export_name
from tricc_oo.strategies.output.xls_form import XLSFormStrategy
from tricc_oo.strategies.registry import register_output_strategy
from tricc_oo.models.lang import SingletonLangClass

langs = SingletonLangClass()
logger = logging.getLogger("default")

_TRIGGER_REF_SPLIT = re.compile(r"\s*,\s*|\s+")


def _comma_join_survey_trigger_refs(*chunks: str) -> str:
    """ODK/pyxform require comma-separated ``${field}`` tokens in the survey trigger column."""
    parts: List[str] = []
    for ch in chunks:
        if not ch:
            continue
        s = str(ch).strip()
        if not s:
            continue
        for p in _TRIGGER_REF_SPLIT.split(s):
            p = p.strip()
            if p and p not in parts:
                parts.append(p)
    return ", ".join(parts)


@register_output_strategy("XLSFormCDSSStrategy")
class XLSFormCDSSStrategy(XLSFormStrategy):

    def process_export(self, start_pages, **kwargs):
        self.activity_export(start_pages[self.processes[0]], **kwargs)

    def generate_export(self, node, **kwargs):
        # Coalesce($this, …) becomes coalesce(${…},'') plus triggers (CDSS only).
        self._extract_this_coalesce_trigger(node)
        return super().generate_export(node, **kwargs)

    @staticmethod
    def _is_this_marker(value):
        if isinstance(value, str):
            return value == "$this"
        if isinstance(value, (TriccStatic, TriccReference, TriccNull)):
            return getattr(value, "value", None) == "$this"
        return False
    def _coalesce_operand_is_this(self, value):
        """True for ``$this`` markers, including legacy ``\"\"`` from string operands."""
        if self._is_this_marker(value):
            return True
        return isinstance(value, str) and value == ""

    def _extract_this_coalesce_trigger(self, node):
        """When ``node.expression`` contains ``$this`` inside ``coalesce``, drop
        ``$this``, set ``trigger`` to every remaining field reference (same refs
        that stay in the calculation), and simplify the expression before XPath.

        Only ``node.expression`` is considered (not ``expression_reference``),
        so hidden save calculates without ``$this`` are unchanged.
        """

        def _clean_this_in_coalesce(expression):
            if not isinstance(expression, TriccOperation):
                return expression
            if expression.operator != TriccOperator.COALESCE:
                return expression
            refs = list(expression.reference)
            if any(self._coalesce_operand_is_this(r) for r in refs):
                if len(refs) == 2:
                    return [r for r in refs if not self._coalesce_operand_is_this(r)][0]
                expression.reference = [r for r in refs if not self._coalesce_operand_is_this(r)]
                return expression

            expression.reference = [_clean_this_in_coalesce(ref) for ref in refs]
            return expression

        expression = getattr(node, "expression", None)
        if not isinstance(expression, TriccOperation) or expression.operator != TriccOperator.COALESCE:
            return
        if not any(self._coalesce_operand_is_this(r) for r in expression.reference):
            return

        node.expression = _clean_this_in_coalesce(expression)
        cleaned = node.expression
        if isinstance(cleaned, TriccOperation):
            trigger_refs = cleaned.get_references()
        else:
            trigger_refs = [cleaned]

        trigger_tokens = []
        for ref in trigger_refs:
            if self._coalesce_operand_is_this(ref):
                continue
            name = ref.value if isinstance(ref, TriccReference) else get_export_name(ref)
            token = f"${{{name}}}"
            if token not in trigger_tokens:
                trigger_tokens.append(token)

        if not trigger_tokens:
            return
        new_trigger = ", ".join(trigger_tokens)
        existing = getattr(node, "trigger", None)
        if existing:
            if isinstance(existing, (TriccOperation, TriccStatic, TriccReference, TriccNull)):
                existing_str = self.get_tricc_operation_expression(existing)
            else:
                existing_str = str(existing)
            node.trigger = _comma_join_survey_trigger_refs(existing_str, new_trigger)
        else:
            node.trigger = new_trigger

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
                    and all(n is not node for n in inputs):
                inputs.append(node)
        return inputs
   
    def tricc_operation_has_qualifier(self, ref_expressions):
        raise NotImplementedError("This type of opreration  is not supported in this strategy")

    def tricc_operation_age_day(self, ref_expressions, original_references=None):
        dob_node_name = ref_expressions[0].value if ref_expressions else "birthday"
        return f"int((today()-date(${{{dob_node_name}}})))"

    def tricc_operation_age_month(self, ref_expressions, original_references=None):
        dob_node_name = ref_expressions[0].value if ref_expressions else "birthday"
        return f"int((today()-date(${{{dob_node_name}}})) div 30.25)"

    def tricc_operation_age_year(self, ref_expressions, original_references=None):
        dob_node_name = ref_expressions[0].value if ref_expressions else "birthday"
        return f"int((today()-date(${{{dob_node_name}}})) div 365.25)"
