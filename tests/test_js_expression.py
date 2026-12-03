"""CQL → TriccOperation → CHT JavaScript for on-demand start.condition."""

from __future__ import annotations

import pytest

from tricc_oo.converters.cql_to_operation import transform_cql_to_operation
from tricc_oo.serializers.js_expression import render_cht_js_expression


def test_age_in_months_less_than():
    op = transform_cql_to_operation("AgeInMonths() < 60")
    assert op is not None
    js = render_cht_js_expression(op)
    assert "ageInMonths(contact)" in js
    assert "< 60" in js


def test_and_contact_field():
    op = transform_cql_to_operation("AgeInMonths() < 60 and \"sex\" = 'F'")
    assert op is not None
    js = render_cht_js_expression(op)
    assert "ageInMonths(contact)" in js
    assert "contact.sex" in js
    assert '"F"' in js
    assert "&&" in js


def test_unsupported_operator_fails():
    op = transform_cql_to_operation("Min({1, 2})")
    assert op is not None
    with pytest.raises(NotImplementedError, match="not supported"):
        render_cht_js_expression(op)


@pytest.mark.parametrize(
    "cql, js",
    [
        ('"a" = 1', "contact.a === 1"),
        ('"a" != 1', "contact.a !== 1"),
        ('"a" <= 2', "contact.a <= 2"),
        ('"a" >= 2.0', "contact.a >= 2"),  # an integral float is written as an integer
        ('"a" > 3', "contact.a > 3"),
        ('not ("a" = 1)', "!((contact.a === 1))"),
        ('"a" = true or "b" = false', "(contact.a === true) || (contact.b === false)"),
        ('("a" = 1)', "(contact.a === 1)"),
        ('"a" is true', "contact.a === true || contact.a === 'true'"),
        ('"a" is false', "contact.a === false || contact.a === 'false'"),
        ("AgeInYears() >= 5", "ageInYears(contact) >= 5"),
        ("AgeInDays() > 1", "ageInDays(contact) > 1"),
        ('"a" = null', "contact.a === null"),
    ],
)
def test_operator_rendering(cql, js):
    assert render_cht_js_expression(transform_cql_to_operation(cql)) == js


def test_a_bare_literal_is_rendered_as_js():
    from tricc_oo.models.base import TriccStatic

    assert render_cht_js_expression(TriccStatic(value=True)) == "true"
    assert render_cht_js_expression(TriccStatic(value="x")) == '"x"'
    assert render_cht_js_expression(TriccStatic(value=2.5)) == "2.5"


def test_an_empty_reference_is_rejected():
    from tricc_oo.models.base import TriccReference

    with pytest.raises(NotImplementedError, match="empty reference"):
        render_cht_js_expression(TriccReference(value=" "))


def test_an_unknown_operand_type_is_rejected():
    with pytest.raises(NotImplementedError, match="operand"):
        render_cht_js_expression(object())
