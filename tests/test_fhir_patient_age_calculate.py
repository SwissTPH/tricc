"""AgeInDays() / AgeInMonths() / AgeInYears() with no argument in a calculate.

Without an argument they are the age of the patient: in CQL the Helper defines of the same
name (from the Patient's birthDate). The FHIR export used to fail on them (IndexError), skip
the calculate without a warning, and the item was then filled from an earlier Observation of
the same code instead (``Dedup_*``): empty for a new visit.

See fix/20261209-fhir-patient-age-calculate.md.

Run with:
    python -m pytest tests/test_fhir_patient_age_calculate.py -v
"""

import glob
import json
import os
import tempfile
import unittest

from tests.helpers import load_yaml_project
from tricc_oo.models.base import TriccOperation, TriccOperator
from tricc_oo.strategies.output.fhir_form import FHIRStrategy
from tricc_oo.strategies.registry import get_output_strategy

FIXTURE = os.path.join(os.path.dirname(__file__), "data", "yaml", "patient_age_calculate.yaml")


def _find_item(items, link_id):
    for item in items:
        if item.get("linkId") == link_id:
            return item
        found = _find_item(item.get("item", []), link_id)
        if found:
            return found
    return None


class TestPatientAgeOperatorCql(unittest.TestCase):
    def test_no_argument_reads_the_helper_define(self):
        strategy = FHIRStrategy(load_yaml_project(FIXTURE), "/tmp/patient_age_out")
        for operator, define in (
            (TriccOperator.AGE_DAY, "Helper.AgeInDays"),
            (TriccOperator.AGE_MONTH, "Helper.AgeInMonths"),
            (TriccOperator.AGE_YEAR, "Helper.AgeInYears"),
        ):
            operation = TriccOperation(operator=operator, reference=[])
            self.assertEqual(strategy.convert_expression_to_cql(operation), define)

    def test_with_a_date_argument_is_unchanged(self):
        strategy = FHIRStrategy(load_yaml_project(FIXTURE), "/tmp/patient_age_out")
        self.assertEqual(strategy.tricc_operation_age_day(["dob"]), "AgeInDays(dob)")


class TestPatientAgeFhirExport(unittest.TestCase):
    def test_calculate_reads_the_patient_age(self):
        with tempfile.TemporaryDirectory() as out_dir:
            strategy = get_output_strategy("FHIRStrategy")(load_yaml_project(FIXTURE), out_dir)
            strategy.execute()
            base = os.path.join(out_dir, "patient_age")
            main = open(glob.glob(os.path.join(base, "library", "*-main.cql"))[0]).read()
            questionnaire = json.load(open(glob.glob(os.path.join(base, "questionnaire", "*.json"))[0]))

        self.assertIn("define Calc_age_in_days: Helper.AgeInDays", main)
        self.assertIn("define Calc_age_in_months: Helper.AgeInMonths", main)
        self.assertIn("define Calc_age_in_years: Helper.AgeInYears", main)
        self.assertNotIn("Dedup_age_in_days", main)
        for link_id, define in (
            ("age_in_days", "Calc_age_in_days"),
            ("age_in_months", "Calc_age_in_months"),
            ("age_in_years", "Calc_age_in_years"),
        ):
            item = _find_item(questionnaire["item"], link_id)
            self.assertIsNotNone(item, link_id)
            expressions = [
                e["valueExpression"]["expression"] for e in item.get("extension", []) if "valueExpression" in e
            ]
            self.assertEqual(expressions, [define], link_id)


if __name__ == "__main__":
    unittest.main()
