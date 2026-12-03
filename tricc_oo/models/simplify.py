"""Simplify an expression tree (``TriccOperation``) before an output strategy writes it.

Strategy-neutral: the input and the result are ``TriccOperation`` / ``TriccReference`` /
``TriccStatic`` trees, so every export (XLSForm, CHT, FHIR/CQL, …) can use it. See
``fix/20261202-simplify-operations.md``.

What is simplified:

* boolean algebra (``and`` / ``or`` / ``not``): absorption, duplicates, constants,
  minimisation (Quine-McCluskey, through SymPy) and factorisation of the common terms;
* bounds on one value: ``x > 3 and x > 5`` -> ``x > 5``;
* arithmetic (``+ - * /``): constants folded, like terms collected.

Primitives are variables: a reference, a node, ``istrue(x)``, a comparison, and any operator
without algebra (functions, ``if``, ``coalesce``, …). Their arguments are simplified on their
own. A kept call (``DMN_CALL``, ``FUNCTION_CALL``) is not looked into: the call is a variable; a
table or function expanded inline at the call site is ordinary operators and is simplified
like the rest.

Null: the logic is the one of FHIRPath / CQL, whatever the output. A comparison or a
reference can be null, so a boolean result is kept only when it equals the original for true,
false and null values of every variable (Kleene logic); ``istrue``/``exists`` style tests are
never null. ``TriccNull`` (the ``null`` literal) is a constant: a comparison or arithmetic on it
is null, ``istrue(null)`` is false. Each output writes null its own way (XLSForm ``false()``).
An arithmetic result is kept only when it still uses every variable (``x - x`` stays: it is
null when ``x`` is). The result is used only when it is smaller than the original.
"""

import itertools
import logging
from collections import Counter
from decimal import Decimal

from tricc_oo.models.base import (
    TriccNull,
    TriccOperation,
    TriccOperator,
    TriccStatic,
    expression_structural_key,
)

logger = logging.getLogger("default")

#: tests that are true or false, never null: a boolean variable with two values
NOT_NULL_TESTS = {
    TriccOperator.ISTRUE,
    TriccOperator.ISFALSE,
    TriccOperator.EXISTS,
    TriccOperator.ISNULL,
}
#: ``not(test)`` written as one operator
NEGATED_TESTS = {
    TriccOperator.ISNOTTRUE: TriccOperator.ISTRUE,
    TriccOperator.ISNOTFALSE: TriccOperator.ISFALSE,
    TriccOperator.NOTEXISTS: TriccOperator.EXISTS,
    TriccOperator.ISNOTNULL: TriccOperator.ISNULL,
}
POSITIVE_TESTS = {v: k for k, v in NEGATED_TESTS.items()}
COMPARISONS = {
    TriccOperator.EQUAL,
    TriccOperator.NOTEQUAL,
    TriccOperator.MORE,
    TriccOperator.MORE_OR_EQUAL,
    TriccOperator.LESS,
    TriccOperator.LESS_OR_EQUAL,
}
ARITHMETIC = {TriccOperator.PLUS, TriccOperator.MINUS, TriccOperator.MULTIPLIED, TriccOperator.DIVIDED}
#: operators whose content is not simplified (the call is a variable as it stands)
OPAQUE = {TriccOperator.DMN_CALL, TriccOperator.FUNCTION_CALL}
#: value of each test on null (CQL): ``istrue(null)`` is false, ``isnull(null)`` true
TESTS_ON_NULL = {
    TriccOperator.ISTRUE: False,
    TriccOperator.ISFALSE: False,
    TriccOperator.EXISTS: False,
    TriccOperator.ISNULL: True,
    TriccOperator.ISNOTTRUE: True,
    TriccOperator.ISNOTFALSE: True,
    TriccOperator.NOTEXISTS: True,
    TriccOperator.ISNOTNULL: False,
}
#: largest truth table (3^nullable * 2^not-null rows) checked before keeping a boolean result
MAX_TRUTH_TABLE = 20000
#: largest number of variables minimised with Quine-McCluskey
MAX_MINIMISE_VARIABLES = 8


_CACHE = {}


def clear_simplify_cache():
    """Drop the memoized results (call at the start of each conversion)."""
    _CACHE.clear()


def simplify_operation(expr, null_values=True):
    """The simplest equivalent of ``expr`` (``expr`` itself when nothing is gained).

    Args:
        expr: An operation, reference, literal or list of them.
        null_values: True (the model, FHIRPath / CQL): a test can be null. False for an output
            that has no null (XLSForm, DHIS2), at serialization: every test is true or false and
            ``null`` is false, as they write it; ``c and x or not c and x`` -> ``x``.
    """
    if isinstance(expr, list):
        return [simplify_operation(e, null_values) for e in expr]
    if not isinstance(expr, TriccOperation):
        return expr
    key = (null_values, expression_structural_key(expr))
    if key in _CACHE:  # None: nothing gained
        return _CACHE[key] or expr
    try:
        result = _Simplifier(null_values).simplify(expr)
    except Exception as e:  # a simplification must never break an export
        logger.debug(f"simplification skipped for {expr}: {e}")
        result = expr
    if cost(result) >= cost(expr):
        result = expr
    _CACHE[key] = None if result is expr else result
    return result


def cost(expr):
    """Size of a tree: one per operator and per leaf (what the form evaluates at runtime)."""
    if isinstance(expr, list):
        return sum(cost(e) for e in expr)
    if isinstance(expr, TriccOperation):
        return 1 + sum(cost(r) for r in expr.reference or [])
    return 1


def _is_number(expr):
    return (
        isinstance(expr, TriccStatic)
        and isinstance(expr.value, (int, float))
        and not isinstance(expr.value, bool)
    )


def _is_bool(expr):
    return isinstance(expr, TriccStatic) and isinstance(expr.value, bool)


def _is_null(expr):
    return isinstance(expr, TriccNull)


def _null_operand(expr):
    """A ``null`` reached through arithmetic only: the whole value is null."""
    if _is_null(expr):
        return True
    return (
        isinstance(expr, TriccOperation)
        and expr.operator in ARITHMETIC
        and any(_null_operand(r) for r in expr.reference)
    )


def _fold_test(expr):
    """The value of ``istrue`` / ``isfalse`` / ``isnull`` / ``exists`` / … on a literal, or None.

    ``null`` gives its CQL value (``istrue(null)`` false, ``isnull(null)`` true). Any other
    literal is not null; ``istrue`` / ``isfalse`` fold only on a boolean. The empty text ``''`` is
    not folded: CQL reads it as a value, XLSForm as "not answered".
    """
    if expr.operator not in TESTS_ON_NULL or len(expr.reference) != 1:
        return None
    arg = expr.reference[0]
    if _is_null(arg):
        return TriccStatic(TESTS_ON_NULL[expr.operator])
    if not isinstance(arg, TriccStatic) or not isinstance(arg.value, (str, int, float, bool)) or arg.value == "":
        return None
    operator = expr.operator
    if operator in (TriccOperator.ISNULL, TriccOperator.NOTEXISTS):
        return TriccStatic(False)
    if operator in (TriccOperator.ISNOTNULL, TriccOperator.EXISTS):
        return TriccStatic(True)
    if not isinstance(arg.value, bool):
        return None
    tests = {
        TriccOperator.ISTRUE: arg.value is True,
        TriccOperator.ISFALSE: arg.value is False,
        TriccOperator.ISNOTTRUE: arg.value is not True,
        TriccOperator.ISNOTFALSE: arg.value is not False,
    }
    return TriccStatic(tests[operator])


def _op(operator, reference):
    return TriccOperation(operator, list(reference))


class _Simplifier:
    def __init__(self, null_values=True):
        import sympy

        self.sp = sympy
        self.null_values = null_values
        self.symbols = {}  # structural key -> Symbol
        self.leaves = {}  # Symbol -> tricc expression
        self.nullable = set()  # Symbols that can be null
        self.order = {}  # Symbol -> first appearance, keeps the written order
        self.written = set()  # Symbols of the arithmetic expression being simplified
        self.always_null = set()  # the Symbol of the null literal: null in every row

    # -- entry -----------------------------------------------------------------------------

    def simplify(self, expr):
        if not isinstance(expr, TriccOperation):
            return expr
        if expr.operator in OPAQUE:
            return expr
        if (expr.operator in ARITHMETIC or expr.operator in COMPARISONS) and any(
            _null_operand(r) for r in expr.reference
        ):
            return TriccNull()
        folded = _fold_test(expr)
        if folded is not None:
            return folded
        if self._is_boolean(expr):
            return self.simplify_boolean(expr)
        if expr.operator in ARITHMETIC:
            return self.simplify_number(expr)
        if expr.operator in COMPARISONS:
            return self.simplify_comparison(expr)
        return self.simplify_arguments(expr)

    def simplify_arguments(self, expr):
        """``expr`` with each argument simplified on its own (``expr`` is a variable)."""
        changed = False
        reference = []
        for r in expr.reference or []:
            s = simplify_operation(r, self.null_values)
            changed = changed or s is not r
            reference.append(s)
        if not changed:
            return expr
        copy = expr.copy()
        copy.reference = reference
        copy._invalidate_identity_cache()
        return copy

    @staticmethod
    def _is_boolean(expr):
        return expr.operator in (TriccOperator.AND, TriccOperator.OR, TriccOperator.NOT) or (
            expr.operator in NEGATED_TESTS or expr.operator in NOT_NULL_TESTS
        )

    # -- variables -------------------------------------------------------------------------

    def variable(self, expr, nullable=True):
        key = expression_structural_key(expr)
        symbol = self.symbols.get(key)
        if symbol is None:
            symbol = self.sp.Symbol(f"v{len(self.symbols)}")
            self.symbols[key] = symbol
            self.leaves[symbol] = expr
            self.order[symbol] = len(self.order)
            if nullable and self.null_values:
                self.nullable.add(symbol)
        return symbol

    # -- comparisons -----------------------------------------------------------------------

    def simplify_comparison(self, expr):
        left, right = (self.simplify(r) if isinstance(r, TriccOperation) else r for r in expr.reference)
        folded = _fold_comparison(expr.operator, left, right)
        if folded is not None:
            return folded
        if left is expr.reference[0] and right is expr.reference[1]:
            return expr
        return _op(expr.operator, [left, right])

    # -- boolean ---------------------------------------------------------------------------

    def simplify_boolean(self, expr):
        sp = self.sp
        normal = self.normalise(expr)  # sound by construction (no variable is dropped unsafely)
        if not isinstance(normal, TriccOperation) or not self._is_boolean(normal):
            return normal
        logic = self.to_logic(normal)
        candidates = [normal, self.from_logic(_factor(logic))]
        variables = logic.free_symbols
        if 0 < len(variables) <= MAX_MINIMISE_VARIABLES and self._table_size(variables) <= MAX_TRUTH_TABLE:
            minimal = sp.simplify_logic(logic, force=True)
            candidates.append(self.from_logic(_factor(minimal)))
        best = normal
        for candidate in candidates[1:]:
            if cost(candidate) < cost(best) and self.equivalent(normal, candidate):
                best = candidate
        return best

    def normalise(self, expr):
        """Bottom-up clean-up kept in TRICC form: flatten, constants, bounds, sub-expressions."""
        if not isinstance(expr, TriccOperation):
            return expr
        op = expr.operator
        if op in (TriccOperator.AND, TriccOperator.OR):
            absorbing, neutral = (False, True) if op == TriccOperator.AND else (True, False)
            items = []
            for r in expr.reference:
                n = self.normalise(r)
                if isinstance(n, TriccOperation) and n.operator == op:
                    items.extend(n.reference)
                else:
                    items.append(n)
            if not self.null_values:  # written false() / false
                items = [TriccStatic(False) if _is_null(i) else i for i in items]
            if any(_is_bool(i) and i.value is absorbing for i in items):
                return TriccStatic(absorbing)
            items = [i for i in items if not (_is_bool(i) and i.value is neutral)]
            items = _merge_bounds(op, items)
            unique = {}
            for i in items:
                unique.setdefault(expression_structural_key(i), i)
            items = list(unique.values())
            if not items:
                return TriccStatic(neutral)
            if len(items) == 1:
                return items[0]
            return _op(op, items)
        if op == TriccOperator.NOT:
            inner = self.normalise(expr.reference[0])
            if _is_bool(inner):
                return TriccStatic(not inner.value)
            if _is_null(inner):
                return inner if self.null_values else TriccStatic(True)
            if isinstance(inner, TriccOperation) and inner.operator == TriccOperator.NOT:
                return inner.reference[0]
            if isinstance(inner, TriccOperation) and inner.operator in POSITIVE_TESTS:
                return _op(POSITIVE_TESTS[inner.operator], inner.reference)
            if isinstance(inner, TriccOperation) and inner.operator in NEGATED_TESTS:
                return _op(NEGATED_TESTS[inner.operator], inner.reference)
            return _op(op, [inner])
        if op in NOT_NULL_TESTS or op in NEGATED_TESTS:
            folded = _fold_test(expr)
            if folded is not None:
                return folded
            return self.simplify_arguments(expr)
        return self.simplify(expr)

    def to_logic(self, expr):
        sp = self.sp
        if _is_bool(expr):
            return sp.true if expr.value else sp.false
        if _is_null(expr) and not self.null_values:
            return sp.false
        if _is_null(expr):
            symbol = self.variable(expr)
            self.always_null.add(symbol)
            return symbol
        if isinstance(expr, TriccOperation):
            op = expr.operator
            if op == TriccOperator.AND:
                return sp.And(*(self.to_logic(r) for r in expr.reference), evaluate=False)
            if op == TriccOperator.OR:
                return sp.Or(*(self.to_logic(r) for r in expr.reference), evaluate=False)
            if op == TriccOperator.NOT:
                return sp.Not(self.to_logic(expr.reference[0]))
            if op in NEGATED_TESTS:
                return sp.Not(self.variable(_op(NEGATED_TESTS[op], expr.reference), nullable=False))
            if op in NOT_NULL_TESTS:
                return self.variable(expr, nullable=False)
        return self.variable(expr)

    def from_logic(self, logic):
        sp = self.sp
        if logic is sp.true:
            return TriccStatic(True)
        if logic is sp.false:
            return TriccStatic(False)
        if isinstance(logic, sp.Symbol):
            return self.leaves[logic]
        if isinstance(logic, sp.Not):
            inner = self.from_logic(logic.args[0])
            if isinstance(inner, TriccOperation) and inner.operator in POSITIVE_TESTS:
                return _op(POSITIVE_TESTS[inner.operator], inner.reference)
            return _op(TriccOperator.NOT, [inner])
        operator = TriccOperator.AND if isinstance(logic, sp.And) else TriccOperator.OR
        args = sorted(logic.args, key=self._first_seen)
        return _op(operator, [self.from_logic(a) for a in args])

    def _first_seen(self, logic):
        return min((self.order[s] for s in logic.free_symbols), default=-1)

    # -- checks ----------------------------------------------------------------------------

    def _table_size(self, variables):
        variables = [v for v in variables if v not in self.always_null]
        nullable = len([v for v in variables if v in self.nullable])
        return 3 ** nullable * 2 ** (len(variables) - nullable)

    def _values(self, variable):
        if variable in self.always_null:
            return (None,)
        return (True, False, None) if variable in self.nullable else (True, False)

    def equivalent(self, original, candidate):
        """Same value for every true / false / null combination of the variables."""
        left, right = self.to_logic(original), self.to_logic(candidate)
        variables = sorted(left.free_symbols | right.free_symbols, key=lambda s: self.order[s])
        if self._table_size(variables) > MAX_TRUTH_TABLE:
            return False
        values = [self._values(v) for v in variables]
        for row in itertools.product(*values):
            env = dict(zip(variables, row))
            if _kleene(left, env, self.sp) != _kleene(right, env, self.sp):
                return False
        return True

    # -- arithmetic ------------------------------------------------------------------------

    def simplify_number(self, expr):
        sp = self.sp
        self.written = set()
        algebra = self.to_algebra(expr)
        # the variables written, not the ones SymPy kept while building (``x - x`` is 0 already)
        variables = self.written
        best = None
        for candidate in (algebra, sp.factor(algebra), sp.expand(algebra)):
            if candidate.free_symbols != variables:  # a dropped variable changes null / NaN results
                continue
            tricc = self.from_algebra(candidate)
            if best is None or cost(tricc) < cost(best):
                best = tricc
        return best if best is not None else expr

    def to_algebra(self, expr):
        sp = self.sp
        if _is_number(expr):
            return sp.Rational(str(Decimal(str(expr.value))))
        if isinstance(expr, TriccOperation) and expr.operator in ARITHMETIC:
            args = [self.to_algebra(r) for r in expr.reference]
            op = expr.operator
            if op == TriccOperator.PLUS:
                return sp.Add(*args)
            if op == TriccOperator.MULTIPLIED:
                return sp.Mul(*args)
            if op == TriccOperator.MINUS:
                return -args[0] if len(args) == 1 else args[0] - sp.Add(*args[1:])
            if op == TriccOperator.DIVIDED and len(args) == 2:
                return args[0] / args[1]
        symbol = self.variable(self.simplify(expr) if isinstance(expr, TriccOperation) else expr)
        self.written.add(symbol)
        return symbol

    def from_algebra(self, algebra):
        sp = self.sp
        if algebra.is_Number:
            return _number(algebra)
        if isinstance(algebra, sp.Symbol):
            return self.leaves[algebra]
        if isinstance(algebra, sp.Add):
            terms = sorted(algebra.args, key=lambda t: (t.could_extract_minus_sign(), t.is_Number, self._first_seen(t)))
            result = None
            for term in terms:
                negative = term.could_extract_minus_sign()
                tricc = self.from_algebra(-term if negative and result is not None else term)
                if result is None:
                    result = tricc
                elif negative:
                    result = _op(TriccOperator.MINUS, [result, tricc])
                else:
                    result = _op(TriccOperator.PLUS, [result, tricc])
            return result
        if isinstance(algebra, sp.Mul):
            numerator, denominator = sp.fraction(algebra)
            if denominator != 1:
                return _op(TriccOperator.DIVIDED, [self.from_algebra(numerator), self.from_algebra(denominator)])
            coefficient, rest = algebra.as_coeff_Mul()
            if coefficient == -1:
                return _op(TriccOperator.MINUS, [self.from_algebra(rest)])
            factors = sorted(sp.Mul.make_args(rest), key=self._first_seen)
            tricc = [self.from_algebra(f) for f in factors]
            if coefficient != 1:
                tricc.insert(0, _number(coefficient))
            return tricc[0] if len(tricc) == 1 else _op(TriccOperator.MULTIPLIED, tricc)
        if isinstance(algebra, sp.Pow) and algebra.exp.is_Integer and algebra.exp > 0:
            base = self.from_algebra(algebra.base)
            return _op(TriccOperator.MULTIPLIED, [base] * int(algebra.exp))
        raise ValueError(f"no TRICC form for {algebra}")


def _number(value):
    if value.is_Integer:
        return TriccStatic(int(value))
    if value.is_Rational:
        p, q = int(value.p), int(value.q)
        d = q
        for prime in (2, 5):
            while d % prime == 0:
                d //= prime
        if d != 1:  # not a finite decimal: keep the exact fraction
            return _op(TriccOperator.DIVIDED, [TriccStatic(p), TriccStatic(q)])
    return TriccStatic(float(value))


def _kleene(logic, env, sp):
    if logic is sp.true:
        return True
    if logic is sp.false:
        return False
    if isinstance(logic, sp.Symbol):
        return env[logic]
    if isinstance(logic, sp.Not):
        v = _kleene(logic.args[0], env, sp)
        return None if v is None else not v
    values = [_kleene(a, env, sp) for a in logic.args]
    if isinstance(logic, sp.And):
        return False if False in values else (None if None in values else True)
    return True if True in values else (None if None in values else False)


def _factor(logic):
    """Take the most shared term out: ``a&b | a&c`` -> ``a & (b|c)`` (distributivity only)."""
    import sympy as sp

    if not isinstance(logic, (sp.And, sp.Or)):
        return logic
    outer = type(logic)
    inner = sp.And if outer is sp.Or else sp.Or
    groups = [set(inner.make_args(_factor(a))) for a in logic.args]
    counts = Counter(t for g in groups for t in g)
    if not counts:
        return logic
    term, n = max(counts.items(), key=lambda kv: (kv[1], -len(str(kv[0])), str(kv[0])))
    if n < 2:
        return outer(*(inner(*g) for g in groups))
    shared = [inner(*(g - {term})) for g in groups if term in g]
    rest = [inner(*g) for g in groups if term not in g]
    return _factor(outer(inner(term, _factor(outer(*shared))), *rest))


_BOUNDS = {
    TriccOperator.MORE: ("lower", True),
    TriccOperator.MORE_OR_EQUAL: ("lower", False),
    TriccOperator.LESS: ("upper", True),
    TriccOperator.LESS_OR_EQUAL: ("upper", False),
}
_FLIP = {
    TriccOperator.MORE: TriccOperator.LESS,
    TriccOperator.LESS: TriccOperator.MORE,
    TriccOperator.MORE_OR_EQUAL: TriccOperator.LESS_OR_EQUAL,
    TriccOperator.LESS_OR_EQUAL: TriccOperator.MORE_OR_EQUAL,
}


def _bound(expr):
    """``(value key, side, limit, strict)`` for ``value <op> number`` (either order)."""
    if not (isinstance(expr, TriccOperation) and expr.operator in _BOUNDS and len(expr.reference) == 2):
        return None
    left, right = expr.reference
    operator = expr.operator
    if _is_number(left) and not _is_number(right):
        left, right, operator = right, left, _FLIP[operator]
    if not _is_number(right) or _is_number(left):
        return None
    side, strict = _BOUNDS[operator]
    return expression_structural_key(left), side, right.value, strict


def _merge_bounds(operator, items):
    """Keep the tightest (``and``) or loosest (``or``) bound of each value on each side.

    Sound with nulls too: every bound on a null value is null."""
    keep_tight = operator == TriccOperator.AND
    best = {}
    for i, item in enumerate(items):
        b = _bound(item)
        if b is None:
            continue
        key, side, limit, strict = b
        current = best.get((key, side))
        if current is None:
            best[(key, side)] = (i, limit, strict)
            continue
        _, c_limit, c_strict = current
        higher = limit > c_limit or (limit == c_limit and strict and not c_strict)
        lower = limit < c_limit or (limit == c_limit and not strict and c_strict)
        tighter = higher if side == "lower" else lower
        looser = lower if side == "lower" else higher
        if (keep_tight and tighter) or (not keep_tight and looser):
            best[(key, side)] = (i, limit, strict)
    kept = {i for i, _, _ in best.values()}
    return [item for i, item in enumerate(items) if _bound(item) is None or i in kept]


def _fold_comparison(operator, left, right):
    if not (_is_number(left) and _is_number(right)):
        return None
    a, b = left.value, right.value
    result = {
        TriccOperator.EQUAL: a == b,
        TriccOperator.NOTEQUAL: a != b,
        TriccOperator.MORE: a > b,
        TriccOperator.MORE_OR_EQUAL: a >= b,
        TriccOperator.LESS: a < b,
        TriccOperator.LESS_OR_EQUAL: a <= b,
    }[operator]
    return TriccStatic(result)


