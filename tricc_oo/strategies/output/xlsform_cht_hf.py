import logging

import pandas as pd

from tricc_oo.models.lang import SingletonLangClass
from tricc_oo.serializers.xls_form import (
    SURVEY_MAP,
)
from tricc_oo.strategies.output.xlsform_cht import XLSFormCHTStrategy
from tricc_oo.strategies.registry import register_output_strategy

langs = SingletonLangClass()
logger = logging.getLogger("default")


@register_output_strategy("XLSFormCHTHFStrategy")
class XLSFormCHTHFStrategy(XLSFormCHTStrategy):
    output_key = "cht_hf"

    def inputs_group_contexts(self) -> frozenset:
        """The form is opened on the health facility: its location / facility populates are
        fields of that contact (feature/20261207-cht-populate-by-start.md)."""
        return super().inputs_group_contexts() | {"location", "facility"}

    def get_contact_inputs(self, df_inputs):
        return None

    def get_contact_inputs_calculate(self, df_inputs):
        return None

    def get_cht_summary(self):

        df_summary = pd.DataFrame(columns=SURVEY_MAP.keys())
        return df_summary

    def tricc_operation_age_day(self, ref_expressions, original_references=None):
        raise NotImplementedError(f"AgeInDays is not supported by {type(self).__name__}")

    def tricc_operation_age_year(self, ref_expressions, original_references=None):
        raise NotImplementedError(f"AgeInYears is not supported by {type(self).__name__}")

    def tricc_operation_age_month(self, ref_expressions, original_references=None):
        raise NotImplementedError(f"AgeInMonths is not supported by {type(self).__name__}")
