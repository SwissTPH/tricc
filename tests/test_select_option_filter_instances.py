"""A select option with a condition, in an activity called more than once.

Every instance of the question filters its list on its own condition fingerprint
(``choice_filter='<hash>'``). The choices sheet must carry a row for each fingerprint
a question uses, not only the first instance's, or the option never shows in the
other instances.
"""

import glob
import os
import re
import subprocess
import sys
import tempfile
import unittest

import pandas as pd

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURE = os.path.join(REPO, "tests", "data", "yaml", "select_option_filter_instances.yaml")
HASH = re.compile(r"choice_filter='([0-9a-f]+)'")


def _xlsform(output_strategy="XLSFormStrategy"):
    """(survey, choices) data frames of the fixture built with ``output_strategy``."""
    with tempfile.TemporaryDirectory() as out:
        subprocess.run(
            [sys.executable, "tests/build.py", "-i", FIXTURE, "-o", out, "-I", "YamlStrategy", "-O", output_strategy],
            cwd=REPO,
            check=True,
            capture_output=True,
            env={**os.environ, "PYTHONPATH": REPO},
        )
        (path,) = glob.glob(os.path.join(out, "**", "*.xlsx"), recursive=True)
        survey = pd.read_excel(path, sheet_name="survey").fillna("")
        choices = pd.read_excel(path, sheet_name="choices").fillna("")
    return survey, choices


class TestSelectOptionFilterInstances(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.survey, cls.choices = _xlsform()
        cls.selects = cls.survey[cls.survey["type"].str.startswith("select_one")]
        cls.selects = cls.selects[cls.selects["name"].str.startswith("mc_level")]

    def test_both_instances_exported(self):
        self.assertEqual(len(self.selects), 2, self.selects[["type", "name"]].to_string())

    def test_every_fingerprint_reaches_the_conditional_option(self):
        """The 'high' option of the question's list carries each fingerprint the question filters on.

        Instances may share one fingerprint (derived from the original condition) or not.
        """
        for _, row in self.selects.iterrows():
            list_name = row["type"].split()[1]
            options = self.choices[self.choices["list_name"] == list_name]
            for fingerprint in HASH.findall(row["choice_filter"]):
                rows = options[options["choice_filter"].astype(str) == fingerprint]
                self.assertIn(
                    "high",
                    list(rows["value"]),
                    f"{row['name']} filters on {fingerprint} but list {list_name} has\n{options.to_string()}",
                )


if __name__ == "__main__":
    unittest.main()
