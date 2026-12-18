"""FHIR sections follow the XLSForm export, and an end node skips the groups after it.

* fix/20261118-fhir-group-aware-sections.md: one flat group per run of an activity, in the
  XLSForm walk order; a later run of the same activity is a continuation group.
* fix/20261118-fhir-end-node-process-skip.md: an end node is a hidden flag; a group after
  it is skipped once it is true, the group that sets it is not.

Run with:
    python -m pytest tests/test_strategies/test_fhir_end_gate_sections.py -v
"""

import glob
import json
import os
import subprocess
import sys
import tempfile
import unittest

from tricc_oo.converters.fhir.questionnaire_item_mapper import SDC_EXT_ENABLE_WHEN_EXPR
from tricc_oo.strategies.output.fhir_form import FHIRStrategy

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FIXTURE = os.path.join(REPO, "tests", "data", "yaml", "end_gate_sections.yaml")
CALCULATED = "http://hl7.org/fhir/uv/sdc/StructureDefinition/sdc-questionnaire-calculatedExpression"
HIDDEN = "http://hl7.org/fhir/StructureDefinition/questionnaire-hidden"
END_FEVER_NOT_TRUE = "(%resource.item.where(linkId='end_fever').answer.where($this.exists()).value.where($this = true).empty())"


def _expression(item, url):
    return next(
        ((e.get("valueExpression") or {}).get("expression") for e in item.get("extension") or [] if e.get("url") == url),
        None,
    )


def _hidden(item):
    return any(e.get("url") == HIDDEN and e.get("valueBoolean") is True for e in item.get("extension") or [])


class TestEndGateSections(unittest.TestCase):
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
        path = next(
            p for p in glob.glob(os.path.join(out, "**", "Questionnaire-*.json"), recursive=True)
            if "registration" in os.path.basename(p)
        )
        with open(path) as f:
            cls.items = json.load(f)["item"]
        cls.top = {item["linkId"]: item for item in cls.items}

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_sections_are_flat_and_in_flow_order(self):
        groups = [item["linkId"] for item in self.items if item["type"] == "group"]
        self.assertEqual(groups, ["start_registration", "fever_module", "prevention_module"])
        self.assertFalse(any(child["type"] == "group" for child in self.top["start_registration"]["item"]))

    def test_end_is_a_hidden_calculated_flag_after_the_sections(self):
        end = self.top["end_fever"]
        self.assertEqual(end["type"], "boolean")
        self.assertTrue(_hidden(end))
        self.assertIn("fever", _expression(end, CALCULATED))
        visible = [i for i, item in enumerate(self.items) if not _hidden(item)]
        self.assertLess(max(visible), self.items.index(end))

    def test_group_after_the_end_is_skipped(self):
        self.assertIn(END_FEVER_NOT_TRUE, _expression(self.top["prevention_module"], SDC_EXT_ENABLE_WHEN_EXPR))

    def test_group_that_sets_the_flag_is_not_skipped(self):
        for link_id in ("start_registration", "fever_module"):
            self.assertNotIn("end_fever", _expression(self.top[link_id], SDC_EXT_ENABLE_WHEN_EXPR) or "", link_id)


class TestContinuationSection(unittest.TestCase):
    """A later run of an activity reopens its group as ``<linkId>_<n>`` with the same enableWhen."""

    def test_continuation_gets_the_header_enable_when(self):
        strategy = FHIRStrategy.__new__(FHIRStrategy)
        strategy._section_continuations = {}
        q = {"item": []}
        header = {"linkId": "danger", "type": "group", "text": "Danger signs"}
        self.assertIs(strategy._open_section(q, header), header)
        q["item"].append({"linkId": "weight", "type": "decimal"})
        second = strategy._open_section(q, header)
        self.assertEqual(second["linkId"], "danger_1")
        self.assertEqual(second["text"], "Danger signs")
        self.assertEqual([i["linkId"] for i in q["item"]], ["danger", "weight", "danger_1"])
        header["extension"] = [
            {"url": SDC_EXT_ENABLE_WHEN_EXPR, "valueExpression": {"language": "text/fhirpath", "expression": "true"}}
        ]
        strategy._sync_section_continuations()
        self.assertEqual(_expression(second, SDC_EXT_ENABLE_WHEN_EXPR), "true")


if __name__ == "__main__":
    unittest.main()
