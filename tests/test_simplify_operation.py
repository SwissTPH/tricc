"""Simplification of expression trees before export (fix/20261202-simplify-operations.md).

Run with:
    python -m pytest tests/test_simplify_operation.py -v
"""

import os

import pytest

from tests.test_decision_tables import TABLE_MAP, TABLES, expand, run
from tricc_oo.converters.cql_to_operation import transform_cql_to_operation
from tricc_oo.converters.decision_table import expand_decision_tables
from tricc_oo.models.base import TriccNull, TriccOperation, TriccOperator as T, TriccReference, TriccStatic
from tricc_oo.models.simplify import clear_simplify_cache, cost, simplify_operation

a, b, c, d, e, x, y = (TriccReference(n) for n in "abcdexy")


def op(operator, *reference):
    return TriccOperation(operator, list(reference))


def istrue(v):
    return op(T.ISTRUE, v)


@pytest.fixture(autouse=True)
def _fresh_cache():
    clear_simplify_cache()


# ---------------------------------------------------------------- boolean


def test_absorption_and_duplicates():
    assert simplify_operation(op(T.AND, a, op(T.OR, a, b))) == a
    assert simplify_operation(op(T.AND, istrue(a), istrue(a), TriccStatic(True))) == istrue(a)


def test_common_term_is_factored_out():
    expr = op(T.OR, op(T.AND, istrue(a), istrue(b)), op(T.AND, istrue(a), istrue(c)))
    assert simplify_operation(expr) == op(T.AND, istrue(a), op(T.OR, istrue(b), istrue(c)))


def test_nested_factorisation():
    expr = op(
        T.OR,
        op(T.AND, istrue(a), istrue(b), istrue(c)),
        op(T.AND, istrue(a), istrue(b), istrue(d)),
        op(T.AND, istrue(a), istrue(e)),
    )
    result = simplify_operation(expr)
    assert result == op(T.AND, istrue(a), op(T.OR, op(T.AND, istrue(b), op(T.OR, istrue(c), istrue(d))), istrue(e)))
    assert cost(result) < cost(expr)


def test_istrue_is_a_two_valued_variable():
    assert simplify_operation(op(T.OR, istrue(a), op(T.ISNOTTRUE, a))) == TriccStatic(True)
    assert simplify_operation(op(T.NOT, op(T.OR, istrue(a), istrue(b)))) == op(
        T.AND, op(T.ISNOTTRUE, a), op(T.ISNOTTRUE, b)
    )


def test_a_test_that_can_be_null_is_not_excluded_middle():
    """``c and x or not c and x`` is null when ``c`` is (FHIRPath / CQL logic): it stays."""
    cond = op(T.EQUAL, a, TriccStatic(1))
    expr = op(T.OR, op(T.AND, cond, istrue(b)), op(T.AND, op(T.NOT, cond), istrue(b)))
    assert simplify_operation(expr) == op(T.AND, op(T.OR, cond, op(T.NOT, cond)), istrue(b))  # factored
    assert simplify_operation(op(T.OR, a, op(T.NOT, a))) == op(T.OR, a, op(T.NOT, a))


# ---------------------------------------------------------------- null


def test_cql_null_is_a_tricc_null():
    assert transform_cql_to_operation("null") == TriccNull()
    assert transform_cql_to_operation('"a" and null').reference[1] == TriccNull()


def test_null_in_boolean_logic():
    null = TriccNull()
    assert simplify_operation(op(T.AND, null, TriccStatic(False), istrue(a))) == TriccStatic(False)
    assert simplify_operation(op(T.OR, null, TriccStatic(True))) == TriccStatic(True)
    assert simplify_operation(op(T.AND, null, istrue(a), null)) == op(T.AND, null, istrue(a))
    assert simplify_operation(op(T.AND, op(T.NOT, null), istrue(a))) == op(T.AND, null, istrue(a))
    # null is not a variable: "null or not null" is null, not true
    assert simplify_operation(op(T.OR, null, op(T.NOT, null), istrue(a))) == op(T.OR, null, istrue(a))


def test_null_propagates_through_values_and_tests_fold():
    null = TriccNull()
    assert simplify_operation(op(T.MORE, op(T.PLUS, x, null), TriccStatic(3))) == null
    assert simplify_operation(op(T.EQUAL, x, null)) == null
    assert simplify_operation(op(T.AND, istrue(null), istrue(a))) == TriccStatic(False)
    assert simplify_operation(op(T.OR, op(T.ISNULL, null), istrue(a))) == TriccStatic(True)


@pytest.mark.parametrize(
    "cql, expected",
    [
        ("false is null", False),
        ("5 is null", False),
        ("'abc' is null", False),
        ("5 is not null", True),
        ("true is true", True),
        ("false is false", True),
        ("false is true", False),
        ("true is false", False),
        ("null is false", False),
        ("null is null", True),
    ],
)
def test_tests_on_a_literal_fold(cql, expected):
    assert simplify_operation(transform_cql_to_operation(cql)) == TriccStatic(expected)


def test_tests_on_a_literal_that_cannot_fold():
    empty = op(T.ISNULL, TriccStatic(""))  # CQL: a value; XLSForm: not answered
    assert simplify_operation(op(T.AND, empty, istrue(a))) == op(T.AND, empty, istrue(a))
    number = op(T.ISTRUE, TriccStatic(5))  # istrue on a number: left to the output
    assert simplify_operation(op(T.AND, number, istrue(a))) == op(T.AND, number, istrue(a))


def test_a_function_called_with_a_literal_folds_away():
    """IsAdult(age) := age is not null and age >= 18, inlined for IsAdult(25)."""
    inlined = transform_cql_to_operation("25 is not null and 25 >= 18")
    assert simplify_operation(op(T.AND, inlined, istrue(a))) == istrue(a)


def test_each_output_writes_null():
    from tricc_oo.strategies.output.fhir_form import FHIRStrategy
    from tricc_oo.strategies.output.xls_form import XLSFormStrategy

    assert XLSFormStrategy.get_tricc_operation_operand(None, TriccNull()) == "false()"
    xls = XLSFormStrategy.__new__(XLSFormStrategy)
    # as written, before the two-valued simplification
    assert xls._tricc_operation_expression(op(T.AND, TriccNull(), TriccStatic(True))) == "false() and 1"
    assert xls._tricc_operation_expression(op(T.COALESCE, TriccNull(), TriccStatic("a"))) == "coalesce('', 'a')"
    assert xls._tricc_operation_expression(op(T.CONCATENATE, TriccStatic("a"), TriccNull())) == "concat('a','')"
    # serialized: null is false in a test, so the conjunction is false
    assert xls.get_tricc_operation_expression(op(T.AND, TriccNull(), TriccStatic(True))) == "0"
    assert FHIRStrategy.get_tricc_operation_operand(None, TriccNull()) == "null"
    assert FHIRStrategy.get_tricc_operation_operand_fhirpath(None, TriccNull()) == "{}"
    from tricc_oo.serializers.js_expression import ChtJsExpressionRenderer

    assert ChtJsExpressionRenderer().render(transform_cql_to_operation('"a" = null')) == "contact.a === null"


def test_bounds_on_one_value():
    assert simplify_operation(op(T.AND, op(T.MORE, x, TriccStatic(3)), op(T.MORE, x, TriccStatic(5)))) == op(
        T.MORE, x, TriccStatic(5)
    )
    # either order, loosest bound for or
    assert simplify_operation(op(T.OR, op(T.MORE, x, TriccStatic(3)), op(T.LESS, TriccStatic(5), x))) == op(
        T.MORE, x, TriccStatic(3)
    )
    assert simplify_operation(op(T.AND, op(T.MORE_OR_EQUAL, x, TriccStatic(3)), op(T.MORE, x, TriccStatic(3)))) == op(
        T.MORE, x, TriccStatic(3)
    )


def test_constant_comparisons_fold():
    assert simplify_operation(op(T.AND, op(T.MORE, TriccStatic(3), TriccStatic(2)), istrue(b))) == istrue(b)


# ---------------------------------------------------------------- arithmetic


@pytest.mark.parametrize(
    "expr, expected",
    [
        (op(T.PLUS, op(T.PLUS, x, TriccStatic(1)), TriccStatic(1)), op(T.PLUS, x, TriccStatic(2))),
        (
            op(T.PLUS, op(T.MULTIPLIED, TriccStatic(2), x), op(T.MULTIPLIED, TriccStatic(3), x)),
            op(T.MULTIPLIED, TriccStatic(5), x),
        ),
        (op(T.DIVIDED, op(T.DIVIDED, x, TriccStatic(2)), TriccStatic(2)), op(T.DIVIDED, x, TriccStatic(4))),
    ],
)
def test_arithmetic(expr, expected):
    assert simplify_operation(expr) == expected


def test_a_variable_is_never_dropped():
    """``x - x`` is null / NaN when ``x`` is empty, not 0."""
    expr = op(T.MINUS, x, x)
    assert simplify_operation(expr) is expr
    expr = op(T.MINUS, op(T.PLUS, x, y), y)
    assert simplify_operation(expr) is expr


def test_nothing_gained_returns_the_same_object():
    expr = op(T.MINUS, x, y)
    assert simplify_operation(expr) is expr
    assert simplify_operation(expr) is expr  # from the cache too


# ---------------------------------------------------------------- variables and calls


def test_operator_without_algebra_is_a_variable_with_simplified_arguments():
    expr = op(T.IF, op(T.AND, istrue(a), istrue(a)), op(T.PLUS, x, TriccStatic(0)), y)
    assert simplify_operation(expr) == op(T.IF, istrue(a), x, y)


def test_kept_dmn_call_is_not_looked_into():
    inner = op(T.AND, a, a)
    call = op(T.DMN_CALL, inner, TriccStatic("diazepam"))
    result = simplify_operation(op(T.AND, call, TriccStatic(True)))
    assert result is call
    assert result.reference[0] is inner


def test_kept_call_from_the_expansion_is_unchanged():
    call = expand_decision_tables(
        transform_cql_to_operation("DMN('diazepam', \"w\", \"a\")"), TABLE_MAP, keep_calls=True
    )
    assert call.operator == T.DMN_CALL
    assert simplify_operation(call) is call


def _run(expr, env):
    """``run`` of the decision-table tests, with the operators a simplification may write."""
    if isinstance(expr, TriccOperation) and expr.operator == T.NOT:
        return not _run(expr.reference[0], env)
    if isinstance(expr, TriccOperation) and expr.operator in (T.AND, T.OR):
        values = [_run(r, env) for r in expr.reference]
        return all(values) if expr.operator == T.AND else any(values)
    if isinstance(expr, TriccOperation) and expr.operator == T.IFS:
        for item in expr.reference:
            if not isinstance(item, list):
                return _run(item, env)
            if _run(item[0], env):
                return _run(item[1], env)
        return None
    return run(expr, env)


@pytest.mark.parametrize(
    "case", [c for c in TABLES["cases"] if c["table"] == "diazepam"], ids=lambda c: str(c["inputs"])
)
def test_inline_dmn_expansion_is_simplified_and_gives_the_vector_result(case):
    """A table expanded at the call site is ordinary operators: simplified like the rest."""
    expanded = expand("DMN('diazepam', \"w\", \"a\")")
    simplified = simplify_operation(expanded)
    assert cost(simplified) <= cost(expanded)
    weight, age = case["inputs"]
    assert _run(simplified, {"w": weight, "a": age}) == case["first"]


# ---------------------------------------------------------------- wiring


def test_project_switch_is_on_by_default():
    from tricc_oo.models.project_config import TriccProjectConfig

    assert TriccProjectConfig().simplify_expressions is True
    assert TriccProjectConfig.model_validate({"simplify_expressions": False}).simplify_expressions is False


def test_visitor_follows_the_switch():
    import tricc_oo.visitors.tricc as visitors

    expr = op(T.AND, istrue(a), op(T.OR, istrue(a), istrue(b)))
    try:
        visitors.set_expression_simplification(False)
        assert visitors.simplify_expression(expr) is expr
        visitors.set_expression_simplification(True)
        assert visitors.simplify_expression(expr) == istrue(a)
    finally:
        visitors.set_expression_simplification()


def _etat_relevance(tmp_path, simplify):
    import glob
    import shutil

    import pandas as pd

    from tricc_oo.runner import run_project_build

    project = tmp_path / f"etat_{simplify}"
    project.mkdir()
    shutil.copy(os.path.join(os.path.dirname(__file__), "data", "etat.drawio"), project / "etat.drawio")
    (project / "tricc.yaml").write_text(
        "\n".join([
            "title: Etat",
            "output_strategies: [XLSFormStrategy]",
            f"simplify_expressions: {str(simplify).lower()}",
            "interventions:",
            "  - id: etat",
            "    title: Etat",
            "    activity: [etat.drawio]",
        ]),
        encoding="utf-8",
    )
    out = tmp_path / f"out_{simplify}"
    assert run_project_build(str(project), str(out)) == 0
    xlsx = glob.glob(str(out / "**" / "*.xlsx"), recursive=True)
    survey = pd.read_excel(xlsx[0], sheet_name="survey").fillna("")
    return dict(zip(survey["name"], survey["relevance"]))


def test_rhombus_branches_merge_in_an_xlsform_unless_switched_off(tmp_path):
    """etat: both answers of the age rhombus lead to the choking question. XPath has no null,
    so at serialization the age test goes."""
    on, off = _etat_relevance(tmp_path, True), _etat_relevance(tmp_path, False)
    assert on["etat_a_009"] == "coalesce(${etat_a_008},'')=1"
    assert "etat_r_001" in off["etat_a_009"]


def test_two_valued_mode_for_outputs_without_null():
    cond = op(T.EQUAL, a, TriccStatic(1))
    expr = op(T.OR, op(T.AND, cond, istrue(b)), op(T.AND, op(T.NOT, cond), istrue(b)))
    assert simplify_operation(expr, null_values=False) == istrue(b)
    null = TriccNull()
    assert simplify_operation(op(T.OR, null, istrue(a)), null_values=False) == istrue(a)  # null is false
    assert simplify_operation(op(T.AND, op(T.NOT, null), istrue(a)), null_values=False) == istrue(a)
    # a coalesce argument is a value, not a test: left as written ('')
    keep = op(T.COALESCE, null, TriccStatic("a"))
    assert simplify_operation(op(T.AND, op(T.EQUAL, keep, TriccStatic("a")), TriccStatic(True)),
                              null_values=False) == op(T.EQUAL, keep, TriccStatic("a"))


def test_outputs_declare_null_support():
    from tricc_oo.strategies.output.dhis2_form import DHIS2Strategy
    from tricc_oo.strategies.output.fhir_form import FHIRStrategy
    from tricc_oo.strategies.output.xls_form import XLSFormStrategy
    from tricc_oo.strategies.output.xlsform_cht import XLSFormCHTStrategy

    assert XLSFormStrategy.null_values is False
    assert XLSFormCHTStrategy.null_values is False
    assert DHIS2Strategy.null_values is False
    assert FHIRStrategy.null_values is True
