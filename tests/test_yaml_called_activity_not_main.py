"""A called activity listed first is not the main start page (YamlStrategy).

See fix/20261203-yaml-called-activity-not-main.md.
"""

import glob
import os
import subprocess
import sys
import tempfile

import pandas as pd

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURE = os.path.join(REPO, "tests", "data", "yaml", "called_activity_listed_first.yaml")


def test_process_pages_are_chained_when_a_called_activity_comes_first():
    with tempfile.TemporaryDirectory() as out:
        subprocess.run(
            [sys.executable, "tests/build.py", "-i", FIXTURE, "-o", out, "-I", "YamlStrategy", "-O", "XLSFormStrategy"],
            cwd=REPO,
            check=True,
            capture_output=True,
            env={**os.environ, "PYTHONPATH": REPO},
        )
        (xlsx,) = glob.glob(os.path.join(out, "**", "*.xlsx"), recursive=True)
        names = set(pd.read_excel(xlsx, sheet_name="survey", dtype=str)["name"].dropna())
    assert {"r_question", "m_question", "h_question"} <= names
