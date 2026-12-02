"""CQL expression forms -> TriccOperation (TRICC profile), beyond the arithmetic covered elsewhere."""
import pytest

from tricc_oo.converters.cql_to_operation import transform_cql_to_operation
from tricc_oo.models.base import TriccOperation, TriccReference, TriccStatic


def op(cql):
    return transform_cql_to_operation(cql, quiet=True)


@pytest.mark.parametrize(
    "cql, operator",
    [
        ('exists "a"', "exists"),
        ('"a" is true', "istrue"),
        ('"a" is false', "isfalse"),
        ('"a" is not true', "isnottrue"),
        ('"a" is null', "isnull"),
        ('not "a"', "notexists"),
        ('"a" as Integer', "cast_integer"),
        ('"a" as int', "cast_integer"),
        ('"a" as number', "cast_number"),
        ('"a" as float', "cast_number"),
        ('"a" as date', "cast_date"),
        ('"a" + 1', "plus"),
        ('"a" & "b"', "concatenate"),
    ],
)
def test_operator_of_each_form(cql, operator):
    result = op(cql)
    assert isinstance(result, TriccOperation)
    assert str(result.operator) == operator


def test_unary_forms_wrap_the_reference():
    result = op('"a" is true')
    assert isinstance(result.reference[0], TriccReference)
    assert result.reference[0].value == "a"


@pytest.mark.parametrize("cql, value", [("true", True), ("false", False)])
def test_boolean_literals_are_static(cql, value):
    result = op(cql)
    assert isinstance(result, TriccStatic)
    assert result.value is value


def test_membership_in_a_list_is_a_selected_over_the_list():
    result = op('"a" in {1, 2}')
    assert str(result.operator) == "selected"
    values, tested = result.reference
    assert [v.value for v in values] == [1, 2]
    assert tested.value == "a"


def test_not_in_negates_the_membership():
    result = op('"a" not in {1, 2}')
    assert str(result.operator) == "not"
    assert str(result.reference[0].operator) == "selected"


def test_an_unknown_cast_target_is_refused():
    with pytest.raises(NotImplementedError, match="cast"):
        op('"a" as Foo')
