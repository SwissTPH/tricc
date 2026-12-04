"""OpenMRS O3 form output checked against what the O3 form engine runs (issues #143-#146).

Each test builds a YAML fixture with ``-O OpenMRSStrategy`` and inspects the written form.
"""

import glob
import json
import os
import re
import subprocess
import sys
import tempfile

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FIXTURES = os.path.join(REPO, "tests", "data", "yaml")


def build(fixture, out):
    """Build ``fixture`` into ``out`` and return the form JSON."""
    subprocess.run(
        [
            sys.executable, "tests/build.py", "-i", os.path.join(FIXTURES, fixture), "-o", out,
            "-I", "YamlStrategy", "-O", "OpenMRSStrategy",
        ],
        cwd=REPO,
        check=True,
        capture_output=True,
    )
    forms = glob.glob(os.path.join(out, "*.json"))
    assert len(forms) == 1, forms
    with open(forms[0], encoding="utf-8") as file:
        return json.load(file)


def all_questions(form):
    for page in form["pages"]:
        for section in page["sections"]:
            yield from section["questions"]


@pytest.fixture(scope="module")
def edge_labels():
    with tempfile.TemporaryDirectory() as out:
        yield build("edge_labels.yaml", out), out


def by_id(form):
    return {question["id"]: question for question in all_questions(form)}


# --- #145: version() is not a form-engine function ---------------------------------------------

def test_version_is_a_build_time_literal(edge_labels):
    form, _ = edge_labels
    version = by_id(form)["version"]["questionOptions"]["calculate"]["calculateExpression"]
    assert "version()" not in json.dumps(form)
    assert re.fullmatch(r"'\d{12}'", version), version
    # the form record carries the same build version
    assert form["version"] == version.strip("'")
