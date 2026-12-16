"""The segments of one process run in the intervention's order and an ``end`` stops the next ones.

fix/20261214-segment-end-gating.md (#187): the segments of a process were parallel branches of
the main flow, and an ``end`` only gated the nodes the walk processed after it. The walk stashes
an activity called through a goto and goes on with the next segment, so Global ALMANACH's danger
signs came before the follow-up (and their first question before the registration) and were
asked after the visit had ended.
"""

from __future__ import annotations

import glob
import logging
import os

import pandas as pd

from tricc_oo.runner import run_project_build

PROJECT = os.path.join(os.path.dirname(__file__), "data", "projects", "segment_end_gating")
QUESTIONS = ("age_months", "is_follow_up", "days_since", "resp_rate", "convulsions")


def _survey(tmp_path):
    logging.disable(logging.WARNING)
    try:
        assert run_project_build(PROJECT, str(tmp_path), cli_output_strategy="XLSFormStrategy") == 0
    finally:
        logging.disable(logging.NOTSET)
    (form,) = glob.glob(str(tmp_path / "**" / "*.xlsx"), recursive=True)
    return pd.read_excel(form, sheet_name="survey", dtype=str).fillna("")


def _relevance(survey, name):
    """Relevance of a question and of the groups it sits in, joined."""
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


def _calculation(survey, prefix):
    return next(r.calculation for r in survey.itertuples() if r.name.startswith(prefix))


def _end(survey, prefix):
    return next(r.name for r in survey.itertuples() if r.name.startswith(prefix) and r.type == "calculate")


def test_segments_come_in_the_intervention_order(tmp_path):
    survey = _survey(tmp_path)
    assert [n for n in survey["name"] if n in QUESTIONS] == list(QUESTIONS)


def test_an_end_stops_every_later_segment(tmp_path):
    survey = _survey(tmp_path)
    end_reg, end_follow_up = _end(survey, "end_reg"), _end(survey, "end_follow_up")
    for name in ("resp_rate", "convulsions"):
        relevance = _relevance(survey, name)
        follow_up_calc = _calculation(survey, end_follow_up)
        # the danger signs wait for both ends (the follow-up end may carry the registration's)
        assert end_follow_up in relevance, relevance
        assert end_reg in relevance or end_reg in follow_up_calc, (relevance, follow_up_calc)
    assert end_reg in _relevance(survey, "is_follow_up")


def test_an_end_does_not_gate_an_earlier_segment(tmp_path):
    survey = _survey(tmp_path)
    assert "end_" not in _relevance(survey, "age_months")
    assert "end_follow_up" not in _calculation(survey, _end(survey, "end_reg"))
