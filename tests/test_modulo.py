"""``mod`` is written with its brackets in every output and agrees with the folding (fix/20261228-modulo.md)."""

import json
import shutil
import subprocess
from decimal import Decimal

import pytest
from lxml import etree

from tests.test_round_precision import _bare, _project
from tricc_oo.models.base import TriccOperation, TriccOperator, TriccReference, TriccStatic
from tricc_oo.strategies.output.dhis2_form import DHIS2Strategy
from tricc_oo.strategies.output.fhir_form import FHIRStrategy
from tricc_oo.strategies.output.openmrs_form import OpenMRSStrategy
from tricc_oo.strategies.output.xls_form import XLSFormStrategy
from tricc_oo.visitors.constant_eval import evaluate_constant

T = TriccOperator


def _op(operator, *refs):
    return TriccOperation(operator, [TriccStatic(r) if isinstance(r, (int, float)) else r for r in refs])


def _cases(x, n):
    """The expressions under test, over the operands ``x`` and ``n``."""
    return {
        "x mod 3": _op(T.MODULO, x, 3),
        "(x + 1) mod 3": _op(T.MODULO, _op(T.PLUS, x, 1), 3),
        "x mod (n + 1)": _op(T.MODULO, x, _op(T.PLUS, n, 1)),
        "2 * (x mod 3)": _op(T.MULTIPLIED, 2, _op(T.MODULO, x, 3)),
        "(x mod 3) * 2": _op(T.MULTIPLIED, _op(T.MODULO, x, 3), 2),
        "-(x mod 3)": _op(T.MINUS, _op(T.MODULO, x, 3)),
        "x mod 3 + 1": _op(T.PLUS, _op(T.MODULO, x, 3), 1),
        "2 * (x + n)": _op(T.MULTIPLIED, 2, _op(T.PLUS, x, n)),
        "2 * (x - n)": _op(T.MULTIPLIED, 2, _op(T.MINUS, x, n)),
        "x - (n - 1)": _op(T.MINUS, x, _op(T.MINUS, n, 1)),
        "x / (n * 2)": _op(T.DIVIDED, x, _op(T.MULTIPLIED, n, 2)),
        "(x + n) / 2": _op(T.DIVIDED, _op(T.PLUS, x, n), 2),
        "x * (n mod 3)": _op(T.MULTIPLIED, x, _op(T.MODULO, n, 3)),
        "x * n + 1": _op(T.PLUS, _op(T.MULTIPLIED, x, n), 1),
        "x + n * 2": _op(T.PLUS, x, _op(T.MULTIPLIED, n, 2)),
    }


X, N = TriccReference("x"), TriccReference("n")
CASES = _cases(X, N)
#: (x, n) pairs, negatives included: every output keeps the sign of the dividend
VALUES = [(7, 2), (-7, 2), (7, -3), (-7, -3), (8, 0.5), (7.5, 2), (-7.5, 1)]


def _xls(operation):
    return XLSFormStrategy(_project(), "/tmp/modulo").get_tricc_operation_expression(operation)


def _dhis2(operation):
    strategy = _bare(DHIS2Strategy)
    strategy.concept_map = {}
    return strategy.get_tricc_operation_expression(operation)


def _openmrs(operation):
    strategy = _bare(OpenMRSStrategy)
    strategy.concept_map = {}
    return strategy.get_tricc_operation_expression(operation)


def _folded(name, x, n):
    value = evaluate_constant(_cases(x, n)[name])
    return None if value is None else Decimal(str(value.value))


def _number(value):
    return f"({value})"


class TestText:
    @pytest.mark.parametrize("name, expected", [
        ("x mod 3", "${x} mod 3"),
        ("(x + 1) mod 3", "(${x} + 1) mod 3"),
        ("x mod (n + 1)", "${x} mod (${n} + 1)"),
        ("2 * (x mod 3)", "2*(${x} mod 3)"),
        ("(x mod 3) * 2", "(${x} mod 3)*2"),
    ])
    def test_xlsform(self, name, expected):
        assert _xls(CASES[name]) == expected

    @pytest.mark.parametrize("name, expected", [
        ("x mod 3", "(x mod 3)"),
        ("(x + 1) mod 3", "((x + 1) mod 3)"),
        ("x mod (n + 1)", "(x mod (n + 1))"),
        ("2 * (x mod 3)", "(2 * (x mod 3))"),
        ("(x mod 3) * 2", "((x mod 3) * 2)"),
    ])
    def test_cql(self, name, expected):
        text = FHIRStrategy(_project(), "/tmp/modulo").get_tricc_operation_expression(CASES[name])
        for ref in ("x", "n"):
            text = text.replace(f"Helper.GetObservationValue('{ref}')", ref)
        assert text == expected

    @pytest.mark.parametrize("name, expected", [
        ("x mod 3", "(x mod 3.0)"),
        ("(x + 1) mod 3", "(((x + 1.0).toDecimal()) mod 3.0)"),
        ("x mod (n + 1)", "(x mod ((n + 1.0).toDecimal()))"),
        ("2 * (x mod 3)", "(2.0 * (((x mod 3.0)).toDecimal()))"),
        ("(x mod 3) * 2", "((((x mod 3.0)).toDecimal()) * 2.0)"),
    ])
    def test_fhirpath(self, name, expected):
        text = FHIRStrategy(_project(), "/tmp/modulo").convert_expression_to_fhirpath(CASES[name])
        for ref in ("x", "n"):
            text = text.replace(
                f"(%resource.repeat(item).where(linkId='{ref}').answer.where($this.exists()).value).toDecimal()", ref
            )
        assert text == expected

    @pytest.mark.parametrize("name, expected", [
        ("x mod 3", "(#{x} % 3)"),
        ("(x + 1) mod 3", "((#{x} + 1) % 3)"),
        ("x mod (n + 1)", "(#{x} % (#{n} + 1))"),
        ("2 * (x mod 3)", "2*(#{x} % 3)"),
        ("(x mod 3) * 2", "(#{x} % 3)*2"),
        ("-(x mod 3)", "-(#{x} % 3)"),
        ("x mod 3 + 1", "(#{x} % 3) + 1"),
        ("2 * (x + n)", "2*(#{x} + #{n})"),
        ("2 * (x - n)", "2*(#{x} - #{n})"),
        ("x - (n - 1)", "#{x} - (#{n} - 1)"),
        ("x / (n * 2)", "#{x} / (#{n}*2)"),
        ("(x + n) / 2", "(#{x} + #{n}) / 2"),
        ("x * (n mod 3)", "#{x}*(#{n} % 3)"),
        # already right: no bracket added
        ("x * n + 1", "#{x}*#{n} + 1"),
        ("x + n * 2", "#{x} + #{n}*2"),
    ])
    def test_dhis2(self, name, expected):
        assert _dhis2(CASES[name]) == expected

    @pytest.mark.parametrize("name, expected", [
        ("x mod 3", "(x % 3)"),
        ("(x + 1) mod 3", "((x + 1) % 3)"),
        ("x mod (n + 1)", "(x % (n + 1))"),
        ("2 * (x mod 3)", "2*(x % 3)"),
        ("(x mod 3) * 2", "(x % 3)*2"),
        ("-(x mod 3)", "-(x % 3)"),
        ("x mod 3 + 1", "((x % 3) + 1)"),
        ("2 * (x + n)", "2*(x + n)"),
        ("2 * (x - n)", "2*(x - n)"),
        ("x - (n - 1)", "x - (n - 1)"),
        ("x / (n * 2)", "x / (n*2)"),
        ("(x + n) / 2", "(x + n) / 2"),
        ("x * (n mod 3)", "x*(n % 3)"),
        # already right: no bracket added
        ("x * n + 1", "(x*n + 1)"),
        ("x + n * 2", "(x + n*2)"),
    ])
    def test_openmrs(self, name, expected):
        assert _openmrs(CASES[name]) == expected


class TestFolding:
    @pytest.mark.parametrize("text, expected", [
        ("-7 mod 3", -1), ("7 mod -3", 1), ("-7 mod -3", -1), ("7.5 mod 2", 1.5), ("-7.5 mod 2", -1.5),
        ("7 mod 3", 1),
    ])
    def test_truncated(self, text, expected):
        value = evaluate_constant(text).value
        assert value == expected
        assert type(value) is type(expected)

    def test_by_zero_is_null(self):
        assert evaluate_constant(_op(T.MODULO, 7, 0)) is None


def _substitute(text, template, x, n):
    return text.replace(template.format("x"), _number(x)).replace(template.format("n"), _number(n))


@pytest.mark.parametrize("name", list(CASES))
@pytest.mark.parametrize("x, n", VALUES)
def test_xpath_runtime_equals_the_folded_value(name, x, n):
    folded = _folded(name, x, n)
    if folded is None:
        pytest.skip("division by zero: null when folded, NaN at runtime (out of scope)")
    expression = _substitute(_xls(CASES[name]), "${{{}}}", x, n)
    runtime = etree.XPath(expression)(etree.fromstring("<a/>"))
    assert Decimal(str(runtime)) == folded, expression


def _node(expressions):
    script = f"console.log(JSON.stringify([{', '.join(expressions)}]))"
    return json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
@pytest.mark.parametrize("writer, template", [(_openmrs, "{}"), (_dhis2, "#{{{}}}")])
def test_javascript_runtime_equals_the_folded_value(writer, template):
    """OpenMRS runs the text as JavaScript; DHIS2 rules share its precedence and truncated ``%``."""
    checks = [
        (name, x, n, _folded(name, x, n), _substitute(writer(operation), template, x, n))
        for name, operation in CASES.items()
        for x, n in VALUES
    ]
    checks = [check for check in checks if check[3] is not None]
    for (name, x, n, folded, expression), value in zip(checks, _node([c[4] for c in checks])):
        assert Decimal(str(value)) == folded, (name, x, n, expression)
