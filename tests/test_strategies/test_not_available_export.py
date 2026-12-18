"""A not_available box without option rows exports as one tick box in every strategy.

See fix/20261118-not-available-without-options.md and docs/nodes/not_available.md.

Run with:
    python -m pytest tests/test_strategies/test_not_available_export.py -v
"""

import glob
import json
import os
import subprocess
import sys
import tempfile
import unittest

import pandas as pd

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FIXTURE = os.path.join(REPO, "tests", "data", "yaml", "not_available_tick_box.yaml")
ENABLE_WHEN = "http://hl7.org/fhir/uv/sdc/StructureDefinition/sdc-questionnaire-enableWhenExpression"


def _build(output_strategy, out):
    subprocess.run(
        [sys.executable, "tests/build.py", "-i", FIXTURE, "-o", out, "-I", "YamlStrategy", "-O", output_strategy],
        cwd=REPO,
        check=True,
        capture_output=True,
        env={**os.environ, "PYTHONPATH": REPO},
    )


def _items(items):
    for item in items or []:
        yield item
        yield from _items(item.get("item"))


class TestNotAvailableCht(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as out:
            _build("XLSFormCHTStrategy", out)
            path = next(p for p in glob.glob(os.path.join(out, "*.xlsx")) if "pause" not in p)
            cls.survey = pd.read_excel(path, "survey")
            cls.choices = pd.read_excel(path, "choices")
        cls.label = next(c for c in cls.survey.columns if c.startswith("label"))
        cls.choice_label = next(c for c in cls.choices.columns if c.startswith("label"))

    def _row(self, name):
        return self.survey[self.survey["name"] == name].iloc[0]

    def _options(self, name):
        list_name = self._row(name)["type"].split(" ")[-1]
        rows = self.choices[self.choices["list_name"] == list_name]
        return list(zip(rows["value"].astype(str), rows[self.choice_label]))

    def test_untitled_box_hides_its_label_and_has_one_option(self):
        self.assertEqual(self._row("weight_na")[self.label], "NO_LABEL")
        self.assertEqual(self._options("weight_na"), [("1", "Weight cannot be measured")])

    def test_bracketed_lead_is_the_question_label(self):
        self.assertEqual(self._row("muac_na")[self.label], "MUAC")
        self.assertEqual(self._options("muac_na"), [("1", "not measurable")])


class TestNotAvailableFhir(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as out:
            _build("FHIRStrategy", out)
            cls.items = {}
            for path in glob.glob(os.path.join(out, "**", "Questionnaire-*.json"), recursive=True):
                with open(path) as f:
                    cls.items.update({i["linkId"]: i for i in _items(json.load(f).get("item"))})

    def test_box_is_a_choice_with_one_option(self):
        box = self.items["weight_na"]
        self.assertEqual(box["type"], "choice")
        self.assertEqual(box["text"], "")
        self.assertEqual([o["valueCoding"]["display"] for o in box["answerOption"]], ["Weight cannot be measured"])
        self.assertEqual(self.items["muac_na"]["text"], "MUAC")

    def test_is_true_means_ticked(self):
        ext = next(e for e in self.items["estimate"]["extension"] if e["url"] == ENABLE_WHEN)
        expression = ext["valueExpression"]["expression"]
        self.assertIn("linkId='weight_na').answer", expression)
        self.assertIn(".exists()", expression)
        self.assertNotIn("code.where($this = true)", expression)
        self.assertNotIn("code = true", expression)


if __name__ == "__main__":
    unittest.main()
