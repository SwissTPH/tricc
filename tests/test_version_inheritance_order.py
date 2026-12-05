"""Versions of one name do not hold earlier pages open.

A later version (a form end, a calculate such as Global ALMANACH's che.referral) inherits from every
earlier one. Linking it to them while walking put it in the earlier pages: a registration segment
that ends the form waited for the tests page's end, and the registration wait never completed. See
feature/20261204-version-inheritance-at-export.md.
"""

import glob
import os
import shutil

import pandas as pd

from tricc_oo.runner import run_project_build

FIXTURE = os.path.join(os.path.dirname(__file__), "data", "projects", "version_inheritance_order")


def survey(tmp_path):
    root = tmp_path / "project"
    shutil.copytree(FIXTURE, root)
    assert run_project_build(str(root), str(root / "out")) == 0
    (xlsx,) = glob.glob(str(root / "out" / "**" / "*.xlsx"), recursive=True)
    return pd.read_excel(xlsx, sheet_name="survey", dtype=str).fillna("")


def test_pages_after_segments_that_end_the_form_are_reached(tmp_path):
    names = set(survey(tmp_path)["name"])
    assert {"age", "visits", "follow_up_note", "temperature", "rdt", "p_text"} <= names


def test_referral_inherits_from_the_earlier_version(tmp_path):
    rows = survey(tmp_path)
    referral = rows[rows["name"].str.startswith("referral")]
    assert len(referral) == 2
    # the later version still falls back on the earlier one, written at export
    later = referral.iloc[-1]["calculation"]
    assert referral.iloc[0]["name"] in later
