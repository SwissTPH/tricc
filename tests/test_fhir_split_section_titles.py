"""A call in the middle of an activity splits it; only the first section carries its title.

fix/20261210-fhir-repeated-section-titles.md: Global ALMANACH's Treatment form showed about ten
"Treatment" headers, one per continuation section between two drug calls, empty when the items
of the section were all off.
"""

from __future__ import annotations

import glob
import json
import os
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURE = os.path.join(REPO, "tests", "data", "yaml", "split_section_titles.yaml")


def test_only_the_first_section_of_an_activity_is_titled(tmp_path):
    subprocess.run(
        [
            sys.executable, "tests/build.py", "-i", FIXTURE, "-o", str(tmp_path),
            "-I", "YamlStrategy", "-O", "FHIRStrategy",
        ],
        cwd=REPO,
        check=True,
        capture_output=True,
        env={**os.environ, "PYTHONPATH": REPO},
    )
    (path,) = glob.glob(str(tmp_path / "**" / "Questionnaire*.json"), recursive=True)
    with open(path, encoding="utf-8") as f:
        sections = {i["linkId"]: i for i in json.load(f)["item"]}
    assert sections["start_treatment_Ss_1"]["text"] == "Treatment"
    assert [i["linkId"] for i in sections["start_treatment_Ss_1"]["item"]] == ["first_note"]
    assert sections["start_amoxicillin_Ss_1"]["text"] == "Amoxicillin"
    # the continuation after the call: no title, its items unchanged
    assert sections["start_treatment_Ss_2"]["text"] == ""
    assert "_text" not in sections["start_treatment_Ss_2"]
    assert [i["linkId"] for i in sections["start_treatment_Ss_2"]["item"]] == ["after_note"]
