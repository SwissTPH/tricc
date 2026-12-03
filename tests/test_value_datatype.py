"""Regression tests for #121: a boolean literal reports the ``boolean`` data type."""

import pytest

from tricc_oo.models.base import TriccOperation, TriccOperator, TriccReference, TriccStatic
from tricc_oo.visitors.tricc import merge_expressions


@pytest.mark.parametrize("value", [True, False])
def test_bool_literal_is_boolean(value):
    assert TriccStatic(value).get_datatype() == "boolean"


def test_if_with_bool_branches_is_boolean():
    op = TriccOperation(
        TriccOperator.IF, [TriccReference("cond"), TriccStatic(True), TriccStatic(False)]
    )
    assert op.get_datatype() == "boolean"


def test_merge_of_false_literal_keeps_prior_versions():
    """A later ``false`` version is OR-ed with the earlier ones, like any boolean calculate."""
    merged = merge_expressions(TriccStatic(False), TriccReference("prev_calc"))
    # false OR istrue(prev) simplifies to istrue(prev); before the fix it was coalesce(false, prev)
    assert merged.operator != TriccOperator.COALESCE
    assert "prev_calc" in str(merged)


@pytest.mark.parametrize("value", [1, "3"])
def test_numeric_literal_unchanged(value):
    assert TriccStatic(value).get_datatype() == "number"
