import logging
import re
from typing import List

from tricc_oo.models.base import (
    TriccOperation,
    TriccOperator,
    TriccReference,
    TriccNull, TriccStatic,
)
from tricc_oo.converters.tricc_to_xls_form import get_export_name
from tricc_oo.strategies.output.xls_form import XLSFormStrategy
from tricc_oo.strategies.registry import register_output_strategy
from tricc_oo.strategies.output.capabilities import Capabilities
from tricc_oo.strategies.output.registry import implements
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


#: how the age functions read the date of birth here (feature/20261226-function-registry.md §4)
AGE_DOC = (
    "From the date of birth in the form's question named birthday (or the field given as argument) to today(): "
    "whole days; months are days / 30.25 and years days / 365.25, rounded down."
)


@register_output_strategy("XLSFormCDSSStrategy")
class XLSFormCDSSStrategy(XLSFormStrategy):
    capabilities = Capabilities(
        key="cdss", package="xlsform-cdss", description="XLSForm CDSS forms (ages, diagnoses).",
    )

    def process_export(self, start_pages, **kwargs):
        self.activity_export(start_pages[self.processes[0]], **kwargs)
        self.inject_encounter_reads(start_pages[self.processes[0]], **kwargs)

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

    def default_dob_expression(self) -> str:
        """The date of birth an age function reads when it is given no field."""
        return "${birthday}"

    def _days_since_birth(self, ref_expressions) -> str:
        """``(today()-date(<dob>))``: the argument as serialized, or the default date of birth."""
        if ref_expressions:
            dob = ref_expressions[0]
            dob = f"${{{dob.value}}}" if hasattr(dob, "value") else str(dob)
        else:
            dob = self.default_dob_expression()
        return f"(today()-date({dob}))"

    @implements(TriccOperator.AGE_DAY, doc=AGE_DOC)
    def tricc_operation_age_day(self, ref_expressions, original_references=None):
        return f"int({self._days_since_birth(ref_expressions)})"

    @implements(TriccOperator.AGE_MONTH, doc=AGE_DOC)
    def tricc_operation_age_month(self, ref_expressions, original_references=None):
        return f"int({self._days_since_birth(ref_expressions)} div 30.25)"

    @implements(TriccOperator.AGE_YEAR, doc=AGE_DOC)
    def tricc_operation_age_year(self, ref_expressions, original_references=None):
        return f"int({self._days_since_birth(ref_expressions)} div 365.25)"
