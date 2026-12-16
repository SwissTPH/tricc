"""Segments of several processes: care order first, then the intervention's order; ends gate forward.

fix/20261214-segment-end-gating.md (#187), second fixture: two processes with two segments each,
listed out of care order (a history segment first) and out of file-name order within each process.
"""

from __future__ import annotations

import glob
import logging
import os
import re

import pandas as pd
import pytest

from tricc_oo.runner import run_project_build

PROJECT = os.path.join(os.path.dirname(__file__), "data", "projects", "segment_order_processes")
# registration (care order) before history-and-physical; within each, the tricc.yaml order
QUESTIONS = ("weight_kg", "age_years", "cough_days", "temperature")


@pytest.fixture(scope="module")
def survey(tmp_path_factory):
    out = tmp_path_factory.mktemp("segment_order_processes")
    logging.disable(logging.WARNING)
    try:
        assert run_project_build(PROJECT, str(out), cli_output_strategy="XLSFormStrategy") == 0
    finally:
        logging.disable(logging.NOTSET)
    (form,) = glob.glob(str(out / "**" / "*.xlsx"), recursive=True)
    return pd.read_excel(form, sheet_name="survey", dtype=str).fillna("")


def _relevance(survey, name):
    """Relevance of a question and of the groups it sits in."""
    terms, depth = [], 0
    rows = list(survey.itertuples())
    index = next(i for i, r in enumerate(rows) if r.name == name)
    terms.append(rows[index].relevance)
    for row in reversed(rows[:index]):
        if row.type.startswith("end group"):
            depth += 1
        elif row.type.startswith("begin group"):
            if depth:
                depth -= 1
            else:
                terms.append(row.relevance)
    return " and ".join(t for t in terms if t and t != "1")


def _depends_on(survey, name):
    """Every field a question's relevance reads, followed through the calculates it reads."""
    calculations = {r.name: r.calculation for r in survey.itertuples() if r.type == "calculate"}
    seen, todo = set(), re.findall(r"\$\{(\w+)\}", _relevance(survey, name))
    while todo:
        field = todo.pop()
        if field not in seen:
            seen.add(field)
            todo += re.findall(r"\$\{(\w+)\}", calculations.get(field, ""))
    return seen


def _end(survey, prefix):
    return next(r.name for r in survey.itertuples() if r.name.startswith(prefix) and r.type == "calculate")


def test_processes_in_care_order_segments_in_the_intervention_order(survey):
    assert [n for n in survey["name"] if n in QUESTIONS] == list(QUESTIONS)


def test_a_registration_end_stops_the_next_segments_of_both_processes(survey):
    end_weight = _end(survey, "end_weight")
    assert "end_" not in _relevance(survey, "weight_kg")
    for name in ("age_years", "cough_days", "temperature"):
        assert end_weight in _depends_on(survey, name), name


def test_a_history_end_stops_only_the_later_history_segment(survey):
    end_symptoms = _end(survey, "end_symptoms")
    assert end_symptoms in _depends_on(survey, "temperature")
    for name in ("weight_kg", "age_years", "cough_days"):
        assert end_symptoms not in _depends_on(survey, name), name
