"""An expression reading an item of another Questionnaire reads a local, CQL-filled copy.

A QuestionnaireResponse only holds its own Questionnaire's items: before the fix the
export wrote the other Questionnaire's item path, which is always empty at runtime.
See fix/20261118-fhir-cross-questionnaire-reference.md.

Run with:
    python -m pytest tests/test_strategies/test_fhir_cross_questionnaire_reference.py -v
"""

import glob
import json
import os
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FIXTURE = os.path.join(REPO, "tests", "data", "yaml", "cross_questionnaire_reference.yaml")
ENABLE_WHEN = "http://hl7.org/fhir/uv/sdc/StructureDefinition/sdc-questionnaire-enableWhenExpression"
INITIAL = "http://hl7.org/fhir/uv/sdc/StructureDefinition/sdc-questionnaire-initialExpression"
HIDDEN = "http://hl7.org/fhir/StructureDefinition/questionnaire-hidden"


def _items(items):
    for item in items or []:
        yield item
        yield from _items(item.get("item"))


def _extension(item, url):
    return next((e for e in item.get("extension") or [] if e.get("url") == url), None)


class TestCrossQuestionnaireReference(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        out = cls._tmp.name
        subprocess.run(
            [sys.executable, "tests/build.py", "-i", FIXTURE, "-o", out, "-I", "YamlStrategy", "-O", "OpenSRPStrategy"],
            cwd=REPO,
            check=True,
            capture_output=True,
            env={**os.environ, "PYTHONPATH": REPO},
        )
        cls.questionnaires = {}
        for path in glob.glob(os.path.join(out, "**", "Questionnaire-*.json"), recursive=True):
            with open(path) as f:
                q = json.load(f)
            cls.questionnaires[q["name"]] = {item["linkId"]: item for item in _items(q.get("item"))}
        cls.cql = {}
        for path in glob.glob(os.path.join(out, "**", "*.cql"), recursive=True):
            with open(path) as f:
                cls.cql[os.path.basename(path)] = f.read()

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _questionnaire(self, process):
        names = [n for n in self.questionnaires if n.endswith(process)]
        self.assertEqual(len(names), 1, f"one Questionnaire for {process}: {list(self.questionnaires)}")
        return self.questionnaires[names[0]]

    def test_reader_gets_a_hidden_cql_filled_copy(self):
        items = self._questionnaire("history-and-physical")
        copy = items.get("age_months")
        self.assertIsNotNone(copy, "the assessment Questionnaire imports age_months")
        self.assertEqual(copy["type"], "integer")
        self.assertTrue(_extension(copy, HIDDEN)["valueBoolean"])
        self.assertEqual(_extension(copy, INITIAL)["valueExpression"]["expression"], "Import_age_months")
        library = next(text for name, text in self.cql.items() if "history-and-physical" in name)
        self.assertIn("define Import_age_months:", library)
        self.assertIn("GetObservationValue('age_months')", library)

    def test_expression_reads_the_local_copy(self):
        items = self._questionnaire("history-and-physical")
        expression = _extension(items["breathing"], ENABLE_WHEN)["valueExpression"]["expression"]
        self.assertIn("%resource.item.where(linkId='age_months').answer", expression)

    def test_source_item_is_unchanged(self):
        source = self._questionnaire("registration")["age_months"]
        self.assertIsNone(_extension(source, HIDDEN))
        initial = _extension(source, INITIAL)
        self.assertFalse(initial and initial["valueExpression"]["expression"].startswith("Import_"))


if __name__ == "__main__":
    unittest.main()
