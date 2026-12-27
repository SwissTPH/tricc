"""FHIR: an End reached in a section skips the called activities after it in the same segment.

XLSForm gates every activity group after an End (``get_process_skip_expression``); FHIR
gated only the segments after it, so an activity called later in the same segment was still
asked. See fix/20261227-fhir-end-node-process-skip.md.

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

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FIXTURE = os.path.join(REPO, "tests", "data", "yaml", "end_gate_sections.yaml")
CALCULATED = "http://hl7.org/fhir/uv/sdc/StructureDefinition/sdc-questionnaire-calculatedExpression"
HIDDEN = "http://hl7.org/fhir/StructureDefinition/questionnaire-hidden"


def _items(items):
    for item in items or []:
        yield item
        yield from _items(item.get("item"))


def _expression(item, url):
    for ext in item.get("extension") or []:
        if ext.get("url") == url:
            return (ext.get("valueExpression") or {}).get("expression")
    return None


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
            p
            for p in glob.glob(os.path.join(out, "**", "Questionnaire-*.json"), recursive=True)
            if "registration" in os.path.basename(p)
        )
        with open(path) as f:
            cls.top = json.load(f)["item"]
        cls.items = {item["linkId"]: item for item in _items(cls.top)}

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _one(self, prefix, **kwargs):
        found = [
            item
            for link_id, item in self.items.items()
            if link_id.startswith(prefix) and all(item.get(k) == v for k, v in kwargs.items())
        ]
        self.assertEqual(len(found), 1, f"{prefix}: {[i['linkId'] for i in found]}")
        return found[0]

    def _gate(self, prefix):
        """The relevance of an activity: on its hidden activity item, else on its section."""
        unit = next((i for i in self.top if i["linkId"].startswith(prefix) and i["type"] == "boolean"), None)
        if unit is not None:
            return _expression(unit, CALCULATED) or ""
        return _expression(self._one(prefix, type="group"), SDC_EXT_ENABLE_WHEN_EXPR) or ""

    def test_sections_follow_the_flow(self):
        sections = [i["linkId"] for i in self.top if i["type"] == "group" and not _hidden(i)]
        fever = next(i for i, link_id in enumerate(sections) if link_id.startswith("fever_module"))
        prevention = next(i for i, link_id in enumerate(sections) if link_id.startswith("prevention_module"))
        self.assertLess(fever, prevention)

    def test_end_is_a_hidden_calculated_item(self):
        end = self._one("end_fever")
        self.assertTrue(_hidden(end))
        self.assertIn("fever", _expression(end, CALCULATED))

    def test_activity_after_the_end_is_skipped(self):
        end = self._one("end_fever")["linkId"]
        self.assertIn(f"linkId='{end}'", self._gate("prevention_module"))

    def test_activity_that_reaches_the_end_is_not_skipped(self):
        self.assertNotIn("end_fever", self._gate("fever_module"))


if __name__ == "__main__":
    unittest.main()
