"""CHT: ``AgeInDays/Months/Years()`` read the patient's date of birth from the contact.

fix/20261217-cht-age-from-contact.md: with no argument, an age function in a CHT form is computed
from ``../inputs/contact/date_of_birth`` (the CHT person field), through a ``patient_dob``
calculate. The ``date_of_birth`` input is added to the ``inputs/contact`` group when the form does
not already declare it. With an argument, the named field is used, as before.
"""

from __future__ import annotations

import glob
import logging
import shutil

import pandas as pd

from tricc_oo.runner import run_project_build

from tests.test_requires import REQUIRES

AGE_NODES = (
    "  - {id: age_m, type: calculate, name: age_in_months, label: Age in months, calculate: 'AgeInMonths()'}\n"
    "  - {id: age_y, type: calculate, name: age_in_years, label: Age in years, calculate: 'AgeInYears()'}\n"
    "  - {id: age_d, type: calculate, name: age_in_days, label: Age in days, calculate: 'AgeInDays()'}\n"
    "  - {id: young, type: note, name: young_note, label: Young, relevance: '\"age_in_months\" < 2"
    " or \"age_in_years\" < 1 or \"age_in_days\" < 60'}\n"
)
AGE_EDGES = (
    "  - {id: e5, source: heavy, target: age_m}\n"
    "  - {id: e6, source: age_m, target: age_y}\n"
    "  - {id: e7, source: age_y, target: age_d}\n"
    "  - {id: e8, source: age_d, target: young}\n"
    "  - {id: e9, source: young, target: end}"
)


def _project(tmp_path, nodes=AGE_NODES, edges=AGE_EDGES):
    root = tmp_path / "project"
    shutil.copytree(REQUIRES, root)
    consult = root / "activities" / "consult.activity.yaml"
    text = consult.read_text(encoding="utf-8")
    if nodes:
        text = text.replace("  - {id: end, type: end", nodes + "  - {id: end, type: end")
        text = text.replace("  - {id: e5, source: heavy, target: end}", edges)
    consult.write_text(text, encoding="utf-8")
    return root


def _survey(root, out, strategy="XLSFormCHTStrategy"):
    logging.disable(logging.WARNING)
    try:
        assert run_project_build(str(root), str(out), cli_output_strategy=strategy) == 0
    finally:
        logging.disable(logging.NOTSET)
    (path,) = glob.glob(str(out / "**" / "consult.xlsx"), recursive=True)
    return pd.read_excel(path, sheet_name="survey", dtype=str).fillna("")


def _row(df, name):
    rows = df[df["name"] == name]
    assert len(rows) == 1, f"{name}: {len(rows)} rows"
    return rows.iloc[0]


def _contact_group(df):
    names, inside = [], False
    for _, row in df.iterrows():
        if row["type"] == "begin_group" and row["name"] == "contact":
            inside = True
        elif row["type"] == "end_group" and inside:
            break
        elif inside:
            names.append(row["name"])
    return names


def test_age_functions_read_the_contact_date_of_birth(tmp_path):
    df = _survey(_project(tmp_path), tmp_path / "out")
    assert _contact_group(df).count("date_of_birth") == 1
    assert _row(df, "date_of_birth")["type"] == "hidden"
    assert _row(df, "patient_dob")["calculation"] == "../inputs/contact/date_of_birth"
    assert "date(${patient_dob})" in _row(df, "age_in_months")["calculation"]
    assert "div 30.25" in _row(df, "age_in_months")["calculation"]
    assert "div 365.25" in _row(df, "age_in_years")["calculation"]
    assert "date(${patient_dob})" in _row(df, "age_in_days")["calculation"]
    assert "birthday" not in " ".join(df["calculation"])


def test_patient_dob_comes_before_the_age_calculations(tmp_path):
    df = _survey(_project(tmp_path), tmp_path / "out")
    names = list(df["name"])
    assert names.index("patient_dob") < names.index("age_in_months")


def test_no_age_function_adds_no_date_of_birth(tmp_path):
    df = _survey(_project(tmp_path, nodes=None), tmp_path / "out")
    assert "date_of_birth" not in _contact_group(df)
    assert "patient_dob" not in set(df["name"])


def test_an_explicit_date_field_is_kept(tmp_path):
    nodes = (
        "  - {id: dob, type: populate, name: dob_asked, label: Date of birth, context: patient}\n"
        "  - {id: age_m, type: calculate, name: age_in_months, label: Age in months,"
        " calculate: 'AgeInMonths(\"dob_asked\")'}\n"
    )
    edges = (
        "  - {id: e5, source: heavy, target: dob}\n"
        "  - {id: e6, source: dob, target: age_m}\n"
        "  - {id: e7, source: age_m, target: end}"
    )
    df = _survey(_project(tmp_path, nodes, edges), tmp_path / "out")
    assert "dob_asked" in _row(df, "age_in_months")["calculation"]
    assert "date_of_birth" not in _contact_group(df)
    assert "patient_dob" not in set(df["name"])


def test_cdss_keeps_the_birthday_default(tmp_path):
    df = _survey(_project(tmp_path), tmp_path / "out", strategy="XLSFormCDSSStrategy")
    assert "date(${birthday})" in _row(df, "age_in_months")["calculation"]
    assert "patient_dob" not in set(df["name"])
