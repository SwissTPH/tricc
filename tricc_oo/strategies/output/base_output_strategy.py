import abc
from typing import Callable, Dict, FrozenSet, List, Optional, Tuple
import logging
from tricc_oo.models.base import TriccOperator
from tricc_oo.strategies.output.registry import CONVENTION_PREFIX, implementation
from tricc_oo.visitors.tricc import stashed_node_func
import datetime
from decimal import Decimal, InvalidOperation

logger = logging.getLogger("default")


def _wrapped(expr: str) -> bool:
    """Whether ``expr`` is one bracketed group: ``(a - b)``, not ``(a) - (b)``."""
    if not (expr.startswith("(") and expr.endswith(")")):
        return False
    depth = 0
    for i, ch in enumerate(expr):
        depth += ch == "("
        depth -= ch == ")"
        if depth == 0 and i < len(expr) - 1:
            return False
    return True


def bracket_arithmetic(ref_expressions, original_references=None):
    """The operands, an arithmetic operation among them in brackets.

    The arithmetic writers join their operands with the operator, so ``(a + b) / 2`` would be
    written ``a + b div 2`` without them.
    """
    from tricc_oo.models.base import TriccOperation, TriccOperator

    arithmetic = (
        TriccOperator.PLUS, TriccOperator.MINUS, TriccOperator.MULTIPLIED, TriccOperator.DIVIDED,
        TriccOperator.MODULO, TriccOperator.POWER,
    )
    refs = list(original_references or [])
    out = []
    for i, expr in enumerate(ref_expressions):
        ref = refs[i] if i < len(refs) else None
        text = str(expr)
        if isinstance(ref, TriccOperation) and ref.operator in arithmetic and not _wrapped(text):
            text = f"({text})"
        out.append(text)
    return out


def bracket_precedence(operator, ref_expressions, original_references=None):
    """The operands of ``operator``, bracketed only where the usual precedence needs it.

    For outputs whose operators follow C precedence (``* / %`` before ``+ -``, left to right),
    such as DHIS2 rules and JavaScript (fix/20261228-modulo.md). An arithmetic operand is
    bracketed when it binds less tightly than ``operator``, when it is a right operand of the
    same precedence (``a - (b - c)``, ``a * (b % c)``; not ``a + (b + c)`` nor ``a * (b * c)``), and
    under a unary minus. Text that is already one bracketed group is left as it is.

    Args:
        operator: The ``TriccOperator`` the operands are joined with.
        ref_expressions: The written operands.
        original_references: The operands before writing.

    Returns:
        The operand texts, as a list.
    """
    from tricc_oo.models.base import TriccOperation, TriccOperator

    level = {
        TriccOperator.PLUS: 1, TriccOperator.MINUS: 1,
        TriccOperator.MULTIPLIED: 2, TriccOperator.DIVIDED: 2, TriccOperator.MODULO: 2,
    }
    associative = (TriccOperator.PLUS, TriccOperator.MULTIPLIED)
    refs = list(original_references or [])
    unary = operator == TriccOperator.MINUS and len(ref_expressions) == 1
    out = []
    for i, expr in enumerate(ref_expressions):
        ref = refs[i] if i < len(refs) else None
        text = str(expr)
        inner = ref.operator if isinstance(ref, TriccOperation) else None
        if inner in level and not _wrapped(text):
            if unary or level[inner] < level[operator] or (
                i > 0 and level[inner] == level[operator] and not (inner == operator and operator in associative)
            ):
                text = f"({text})"
        out.append(text)
    return out


def round_precision(original_references):
    """The literal precision of ``Round(x, precision)`` as an ``int``, ``None`` when it is not a literal.

    A missing precision is 0. A computed one (a reference, an operation) gives ``None``.
    """
    from tricc_oo.models.base import TriccStatic

    refs = list(original_references or [])
    if len(refs) < 2:
        return 0
    value = refs[1].value if isinstance(refs[1], TriccStatic) else refs[1]
    if isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return int(number) if number == number.to_integral_value() else None


def scaled_round(ref_expressions, original_references, round_call, divide, power=None):
    """``Round(x, precision)`` in a language whose round only gives a whole number.

    Writes ``round(x * 10^p) <divide> 10^p`` (fix/20261227-round-precision.md): a literal ``p`` is
    folded to its factor (``100``, ``0.1``), a computed one is ``power(10, p)``. No precision, or 0,
    writes ``round(x)``.

    Args:
        ref_expressions: The written operands, ``[x]`` or ``[x, p]``.
        original_references: The operands before writing.
        round_call: Format of the language's whole-number round, e.g. ``"round({})"``.
        divide: The division operator, e.g. ``" div "``.
        power: Format of ``10^p`` for a computed ``p``, e.g. ``"pow(10, {})"``; ``None`` refuses it.

    Raises:
        NotImplementedError: The precision is computed and the language has no power function.
    """
    value = bracket_arithmetic(ref_expressions[:1], list(original_references or [])[:1])[0]
    precision = round_precision(original_references)
    if precision == 0:
        return round_call.format(value)
    if precision is None:
        if power is None:
            raise NotImplementedError("Round with a computed precision is not supported in this strategy")
        factor = power.format(ref_expressions[1])
    else:
        factor = format(Decimal(1).scaleb(precision), "f")
    return f"{round_call.format(f'{value} * {factor}')}{divide}{factor}"


def _has_top_level_operator(text: str, operators) -> bool:
    """True when ``text`` has one of ``operators`` outside brackets and quotes."""
    depth, quote, i = 0, None, 0
    lowered = text.lower()
    while i < len(text):
        c = text[i]
        if quote:
            if c == "\\":
                i += 2
                continue
            if c == quote:
                quote = None
        elif c in "'\"":
            quote = c
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        elif depth == 0 and any(lowered.startswith(op, i) for op in operators):
            return True
        i += 1
    return False


class TriccOutputSettingError(ValueError):
    """A ``tricc.yaml`` ``outputs.<output>`` (or command-line) setting an output strategy cannot use.

    Raised by a strategy when it is created; the runner logs it and stops the build.
    """


class InlineDecisionTables:
    """For a strategy that writes every decision table inline (``decision_table_calls`` false):
    it never receives a ``DMN_CALL``, so the table contract of :class:`BaseOutPutStrategy` refuses.
    Declare it explicitly; a new strategy otherwise has to implement the contract."""

    def _no_table_calls(self):
        raise NotImplementedError(
            f"{type(self).__name__} writes decision tables inline (decision_table_calls is false)"
        )

    def table_call_expression(self, operation) -> str:
        self._no_table_calls()

    def table_item_column(self, name: str) -> str:
        self._no_table_calls()

    def table_empty_test(self, raw: str) -> str:
        self._no_table_calls()

    def table_not_empty_test(self, raw: str) -> str:
        self._no_table_calls()


class BaseOutPutStrategy(abc.ABC):
    processes = ["main"]
    # the output language has a null (FHIRPath, CQL, JavaScript). False: every test is true or
    # false and null is written false, so expressions are simplified again at serialization
    # with that logic (fix/20261202-simplify-operations.md)
    null_values = True
    _serializing = False
    project = None
    output_path = None
    # list of supported processes for the strategy,
    # the order of the list will be apply

    #: the expression contexts this output writes (feature/20261125-output-capabilities.md): ``form``, or
    #: ``inline`` (FHIRPath) and ``library`` (CQL) for FHIR
    expression_contexts: Tuple[str, ...] = ("form",)
    #: the context of an ``@implements`` without ``context`` (feature/20261226-function-registry.md §2)
    default_context = "form"
    #: the deprecated naming convention of the operator writers, by context
    operation_prefixes: Dict[str, str] = {"form": CONVENTION_PREFIX}
    #: catalogue functions without an operator (retrievals) this output writes as they are called, in a
    #: library of its own (FHIR: the Helper library)
    library_functions: FrozenSet[str] = frozenset()

    def __init__(self, project, output_path):
        self.output_path = output_path
        self.project = project

    def operator_method(self, operator: TriccOperator, context: Optional[str] = None) -> Optional[Callable]:
        """The bound method that writes ``operator`` in ``context`` (default: ``default_context``), looked
        up through the class MRO (``@implements``, feature/20261226-function-registry.md §2); None when this
        output has no writer for it. A refusing writer (``@not_implemented``) is given back: it raises
        ``NotImplementedError`` with its own message."""
        found = implementation(type(self), operator, context)
        return getattr(self, found.method) if found is not None else None

    def simplify_for_output(self, expression):
        """``expression`` simplified for a language without null (``null_values`` False)."""
        if self.null_values or not getattr(self.project, "simplify_expressions", True):
            return expression
        from tricc_oo.models.simplify import simplify_operation

        return simplify_operation(expression, null_values=False)

    def serialize_simplified(self, operation, serialize):
        """``serialize(operation)`` after ``simplify_for_output``, once per expression: the
        recursive calls on its sub-expressions are not simplified again."""
        if self._serializing:
            return serialize(operation)
        self._serializing = True
        try:
            simplified = self.simplify_for_output(operation)
            result = serialize(simplified)
        finally:
            self._serializing = False
        if simplified is not operation and result is not None and not isinstance(result, str):
            result = str(result)  # folded to a literal: written as the operation would be
        return result

    def get_tricc_operation_expression(self, operation):
        raise NotImplementedError("get_tricc_operation_expression not implemented")

    def retrieval_expression(self, retrieval) -> str:
        """The expression loading a project retrieval in this strategy's language.

        Strategies that export retrievals override it (feature/20261109-project-retrievals.md);
        by default every retrieval is unsupported.

        Args:
            retrieval: A used ``tricc_oo.converters.retrieval.Retrieval``.

        Returns:
            The expression.

        Raises:
            TriccRetrievalError: This strategy cannot export the retrieval.
        """
        from tricc_oo.converters.retrieval import TriccRetrievalError, unsupported

        if retrieval.effective_function is None:
            raise TriccRetrievalError(
                f"retrieval {retrieval.code}: {type(self).__name__} does not support custom retrievals"
            )
        raise unsupported(retrieval, type(self).__name__)

    def check_retrievals(self) -> None:
        """Fail early, naming the retrieval and the strategy, when a used retrieval cannot be
        exported."""
        from tricc_oo.converters.retrieval import iter_retrievals

        for retrieval in iter_retrievals(self.project):
            self.retrieval_expression(retrieval)

    def execute(self):

        version = datetime.datetime.now().strftime("%Y%m%d%H%M")
        logger.info(f"build version: {version}")
        if "main" in self.project.start_pages:
            self.process_base(self.project.start_pages, pages=self.project.pages, version=version)
        else:
            logger.critical("Main process required")

        logger.info("generate the relevance based on edges")
        self.process_relevance(self.project.start_pages, pages=self.project.pages)

        logger.info("generate the calculate based on edges")
        self.process_calculate(self.project.start_pages, pages=self.project.pages)
        logger.info("generate the export format")
        self.process_export(self.project.start_pages, pages=self.project.pages)

        logger.info("print the export")

        self.export(self.project.start_pages, version=version)

        logger.info("validate the output")
        self.validate()

    # walking function
    def process_base(self, start_pages, **kwargs):
        # for each node, check if condition is required issubclass(TriccNodeDisplayModel)
        # process name
        stashed_node_func(
            start_pages[self.processes[0]].root,
            self.generate_base,
            **{**self.get_kwargs(), **kwargs},
        )
        self.do_clean(**{**self.get_kwargs(), **kwargs})

    def process_relevance(self, start_pages, **kwargs):

        stashed_node_func(
            start_pages[self.processes[0]].root,
            self.generate_relevance,
            **{**self.get_kwargs(), **kwargs},
        )
        self.do_clean(**{**self.get_kwargs(), **kwargs})

    def process_calculate(self, start_pages, **kwargs):
        # call the strategy specific code
        stashed_node_func(
            start_pages[self.processes[0]].root,
            self.generate_calculate,
            **{**self.get_kwargs(), **kwargs},
        )
        self.do_clean(**{**self.get_kwargs(), **kwargs})

    def process_export(self, start_pages, **kwargs):
        stashed_node_func(
            start_pages[self.processes[0]].root,
            self.generate_export,
            **{**self.get_kwargs(), **kwargs},
        )
        self.do_clean(**{**self.get_kwargs(), **kwargs})

    # node function — walker always supplies processed_nodes, stashed_nodes, process, warn
    @abc.abstractmethod
    def generate_calculate(
        self, node, processed_nodes=None, stashed_nodes=None, process=None, warn=False, **kwargs
    ):
        # called to generate the calculates on the project
        pass

    @abc.abstractmethod
    def generate_base(
        self, node, processed_nodes=None, stashed_nodes=None, process=None, warn=False, **kwargs
    ):
        pass

    @abc.abstractmethod
    def generate_relevance(
        self, node, processed_nodes=None, stashed_nodes=None, process=None, warn=False, **kwargs
    ):
        # called to generate the references on the project

        pass

    @abc.abstractmethod
    def generate_export(
        self, node, processed_nodes=None, stashed_nodes=None, process=None, warn=False, **kwargs
    ):
        # called to the project export

        pass

    @abc.abstractmethod
    def export(self, **kwargs):
        pass

    @abc.abstractmethod
    def validate(self):
        pass

    # Decision table calls kept as DMN_CALL (``decision_table_calls``): every strategy says how it
    # writes them. A large table is read as a list of items by one predicate whose tests are built
    # by tricc_oo.serializers.dmn_instance with the three syntax methods below
    # (feature/20261123-dmn-instance-lookup.md, fix/20261209-fhir-decision-table-contained-lookup.md).
    @abc.abstractmethod
    def table_call_expression(self, operation) -> str:
        """A kept decision table call (``DMN_CALL``): its inline expansion, or a lookup."""

    @abc.abstractmethod
    def table_item_column(self, name: str) -> str:
        """Read column ``name`` of the table item the lookup predicate is testing."""

    @abc.abstractmethod
    def table_empty_test(self, raw: str) -> str:
        """True when the call argument ``raw`` has no value."""

    @abc.abstractmethod
    def table_not_empty_test(self, raw: str) -> str:
        """True when the call argument ``raw`` has a value."""

    # Logic every output language writes its own way (fix/20261209-fhir-and-or-brackets.md,
    # fix/20261209-fhir-is-true-on-number.md).
    @abc.abstractmethod
    def logic_or_operators(self) -> Tuple[str, ...]:
        """The operators of this language that bind looser than its ``and`` (``" or "``,
        ``"||"``…), as written between operands; an ``and`` brackets an operand holding one."""

    @abc.abstractmethod
    def number_truth(self, value: bool) -> str:
        """The comparison reading a number as a boolean, appended to the number: TRICC reads 1 /
        0 as true / false (XLSForm), so true is ``>= 1`` and false ``= 0`` in most languages."""

    def bracket_or_operands(self, ref_expressions) -> List[str]:
        """The operands of an ``and``, one holding a top-level ``or`` of this language in
        brackets: ``and`` binds tighter, so ``a and (b or c)`` was written ``a and b or c``."""
        operators = tuple(op.lower() for op in self.logic_or_operators())
        return [f"({e})" if _has_top_level_operator(str(e), operators) else str(e) for e in ref_expressions]

    # Utils
    def do_clean(self, **kwargs):
        pass

    def get_kwargs(self):
        return {}

    def link_follow_up(self, child_strategy, start) -> None:
        """Wire a follow-up intervention onto this (parent) export. Default: ignore."""
        child_id = getattr(getattr(child_strategy, "project", None), "config", None)
        child_id = getattr(child_id, "id", None) or "?"
        logger.info(
            "%s ignores start.on=follow_up for intervention %s",
            self.__class__.__name__,
            child_id,
        )
