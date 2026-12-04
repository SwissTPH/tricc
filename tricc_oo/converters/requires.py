"""Prerequisites gathered earlier in the same encounter (``requires``).

An intervention lists the interventions it requires (tricc.yaml ``requires``) and an
activity the concepts it requires (``requires`` in its YAML). Each required concept the
intervention references becomes an **encounter read**: a ``TriccNodePopulate`` with
``context="encounter"`` named by the concept and hung on the start page, so it is the first
version of the concept; a node of the intervention with the same name is a later version.
See feature/20261125-requires-and-implied-retrievals.md §1, §2.

A calculate the required intervention computes but does not persist is carried over: the
intervention computes it again from the same definition, and what that definition reads is
required in turn (feature/20261204-requires-derived-calculates.md).
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Iterable, List, Optional, Set

logger = logging.getLogger("default")

E_REQUIRES_UNKNOWN = "E_REQUIRES_UNKNOWN"
W_REQUIRES_DERIVED_VERSIONS = "W_REQUIRES_DERIVED_VERSIONS"
W_REQUIRES_FLOW_CALCULATE = "W_REQUIRES_FLOW_CALCULATE"
# a node kind a rebuilt expression cannot name (feature/20261204-requires-derived-calculates.md)
E_REQUIRES_NOT_RETRIEVABLE = "E_REQUIRES_NOT_RETRIEVABLE"


class TriccRequiresError(ValueError):
    """A ``requires`` entry naming no project intervention or concept.

    Attributes:
        code: The error code (``E_REQUIRES_UNKNOWN``).
    """

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


def check_intervention_requires(interventions: Iterable[Any]) -> None:
    """Every intervention ``requires`` entry must be the id of a project intervention.

    Args:
        interventions: The tricc.yaml ``interventions`` (``TriccInterventionConfig``).

    Raises:
        TriccRequiresError: ``E_REQUIRES_UNKNOWN`` for an entry that is not an intervention id.
    """
    interventions = list(interventions)
    ids = {item.id for item in interventions}
    for item in interventions:
        for entry in item.requires or []:
            if not isinstance(entry, str) or entry not in ids:
                raise TriccRequiresError(
                    E_REQUIRES_UNKNOWN,
                    f"intervention {item.id!r} requires {entry!r}, which is not an intervention id "
                    f"({', '.join(sorted(ids))})",
                )


def activity_required_concept(entry: Any, code_systems, where: str) -> str:
    """The code of one activity ``requires`` entry (code or ``{system, code}``).

    Args:
        entry: The entry as written.
        code_systems: The project CodeSystems (``project.code_systems``).
        where: The activity, for the error.

    Returns:
        The concept code.

    Raises:
        TriccRequiresError: ``E_REQUIRES_UNKNOWN`` when the entry is not a project concept.
    """
    from tricc_oo.converters.datadictionnary import find_concept

    if isinstance(entry, str):
        code, system = entry, None
    elif isinstance(entry, dict):
        code, system = entry.get("code"), entry.get("system")
    else:
        code, system = getattr(entry, "code", None), getattr(entry, "system", None)
    if not code or not code_systems or find_concept(code_systems, code, system) is None:
        raise TriccRequiresError(E_REQUIRES_UNKNOWN, f"{where} requires {entry!r}, which is not a project concept")
    return code


def provided_concepts(project) -> Set[str]:
    """Concepts the loaded activities of ``project`` record: inputs and persisted calculates.

    A calculate is persisted when the FHIR extraction would record it
    (``concept_mapper.classify_extraction``); populate reads and retrievals never are.
    """
    from tricc_oo.converters.fhir.concept_mapper import classify_extraction
    from tricc_oo.models.calculate import TriccNodePopulate
    from tricc_oo.models.tricc import TriccNodeCalculateBase, TriccNodeInputModel

    found: Set[str] = set()
    for page in (getattr(project, "pages", None) or {}).values():
        for node in (getattr(page, "nodes", None) or {}).values():
            name = getattr(node, "name", None)
            if not name or isinstance(node, TriccNodePopulate):
                continue
            if isinstance(node, TriccNodeInputModel):
                found.add(name)
            elif isinstance(node, TriccNodeCalculateBase) and classify_extraction(
                node, getattr(project, "code_systems", None)
            ):
                found.add(name)
    return found


def derived_calculates(project) -> Dict[str, List[Any]]:
    """Calculates the loaded activities of ``project`` compute but do not persist, by name.

    Each is a named ``TriccNodeCalculate`` that ``concept_mapper.classify_extraction`` does not
    record: a later form that requires this intervention cannot read it from the encounter, so it
    computes it again from its expression (feature/20261204-requires-derived-calculates.md). One
    drawn without an expression (true when the flow reaches it) is listed too: it cannot be
    computed again. Several drawings of one name are listed in page order.
    """
    from tricc_oo.converters.fhir.concept_mapper import classify_extraction
    from tricc_oo.converters.retrieval import is_retrieval_node
    from tricc_oo.models.calculate import TriccNodeCalculate, TriccNodePopulate

    found: Dict[str, List[Any]] = {}
    for page in (getattr(project, "pages", None) or {}).values():
        for node in (getattr(page, "nodes", None) or {}).values():
            name = getattr(node, "name", None)
            if not name or is_retrieval_node(node):
                continue
            # a populate the required form reads (patient, encounter, history): read the same way
            if isinstance(node, TriccNodePopulate):
                found.setdefault(name, []).append(node)
            elif isinstance(node, TriccNodeCalculate) and not classify_extraction(
                node, getattr(project, "code_systems", None)
            ):
                found.setdefault(name, []).append(node)
    return found


def select_option_codes(project) -> Dict[str, Dict[str, str]]:
    """Option label -> code of every select of the loaded ``project``, by name.

    An encounter read of a required select gets them, so ``"concept[label]"`` resolves in the
    intervention that reads it (feature/20261204-requires-derived-calculates.md).
    """
    from tricc_oo.models.tricc import TriccNodeSelect
    from tricc_oo.visitors.text_injection import serialize_injection_for_js_text

    found: Dict[str, Dict[str, str]] = {}
    for page in (getattr(project, "pages", None) or {}).values():
        for node in (getattr(page, "nodes", None) or {}).values():
            if not isinstance(node, TriccNodeSelect) or not getattr(node, "name", None):
                continue
            codes = found.setdefault(node.name, {})
            for option in (getattr(node, "options", None) or {}).values():
                label = option.label if isinstance(option.label, str) else serialize_injection_for_js_text(option.label)
                if label is not None:
                    codes.setdefault(str(label).strip(), option.name)
    return found


def flow_calculate_names(derived: Dict[str, List[Any]]) -> List[str]:
    """The names in ``derived`` drawn without an expression in every drawing (true when the flow
    reaches one), not populates: rebuilt from the walked required intervention."""
    from tricc_oo.models.calculate import TriccNodePopulate

    return sorted(
        name
        for name, versions in derived.items()
        if all(_definition(v) is None and not isinstance(v, TriccNodePopulate) for v in versions)
    )


def generated_calculates(project, known: Iterable[str]) -> Dict[str, List[Any]]:
    """Calculates the walk of ``project`` generated (not in ``known``), not persisted, by name.

    The determine-diagnosis activity, built while linking, computes ``final.<code>`` from the
    accept / reject answer and the manual classifications; the treatment pages of a later form read
    it. Each is a ``TriccNodeCalculate`` whose expression is written with names (``_named``).
    feature/20261204-requires-derived-calculates.md.
    """
    from tricc_oo.converters.fhir.concept_mapper import classify_extraction
    from tricc_oo.converters.utils import generate_id
    from tricc_oo.models.calculate import TriccNodeCalculate, TriccNodePopulate

    known = set(known)
    found: Dict[str, List[Any]] = {}
    for page in _walked_pages(project):
        for node in (getattr(page, "nodes", None) or {}).values():
            name = getattr(node, "name", None)
            if (
                not name
                or name in known
                or name in found
                or not isinstance(node, TriccNodeCalculate)
                or isinstance(node, TriccNodePopulate)
                or _definition(node) is None
                or classify_extraction(node, getattr(project, "code_systems", None))
            ):
                continue
            try:
                expression = _named(_definition(node), name)
            except TriccRequiresError as exc:
                logger.info(f"{name} is not carried over: {exc.message}")
                continue
            if expression is None:
                continue
            found[name] = [
                TriccNodeCalculate(
                    id=generate_id(f"requires-generated:{name}"),
                    name=name,
                    label=getattr(node, "label", None) or name,
                    expression=expression,
                    datatype=getattr(node, "datatype", None),
                )
            ]
    return found


def walked_provided_concepts(project) -> Set[str]:
    """``provided_concepts`` over a walked project, its activity instances and generated activities
    included (the accept / reject answers ``pre_final.<code>``, ``tricc.manual.diag``)."""
    from tricc_oo.converters.fhir.concept_mapper import classify_extraction
    from tricc_oo.models.calculate import TriccNodePopulate
    from tricc_oo.models.tricc import TriccNodeCalculateBase, TriccNodeInputModel

    found: Set[str] = set()
    for page in _walked_pages(project):
        for node in (getattr(page, "nodes", None) or {}).values():
            name = getattr(node, "name", None)
            if not name or isinstance(node, TriccNodePopulate):
                continue
            if isinstance(node, TriccNodeInputModel) or (
                isinstance(node, TriccNodeCalculateBase)
                and classify_extraction(node, getattr(project, "code_systems", None))
            ):
                found.add(name)
    return found


def rebuild_flow_calculates(project, names: Iterable[str]) -> Dict[str, Any]:
    """Derived populates computing each flow calculate of the walked ``project`` from names.

    A flow calculate is true when the flow reaches one of its drawings: the OR of each drawing's
    reach expression (``get_node_expressions``). The expressions are written with names, so the
    intervention that reads them resolves each to its own last version; a drawing's references to
    the calculate itself (the inherited versions) are dropped. A name whose expression reads a node
    that cannot be named is left out, with the reason logged.

    Args:
        project: The required intervention, linked and walked (``load_input_project``).
        names: The flow calculates to rebuild (``flow_calculate_names``).

    Returns:
        ``{name: TriccNodePopulate(context="derived")}``.
    """
    from tricc_oo.converters.fhir.populate_helper import DERIVED_CONTEXT
    from tricc_oo.converters.utils import generate_id
    from tricc_oo.models.base import or_join
    from tricc_oo.models.calculate import TriccNodePopulate
    from tricc_oo.visitors.tricc import get_node_expressions

    names = set(names)
    drawings: Dict[str, List[Any]] = {}
    for page in _walked_pages(project):
        for node in (getattr(page, "nodes", None) or {}).values():
            if getattr(node, "name", None) in names and _definition(node) is None:
                if all(node is not other for other in drawings.get(node.name, [])):
                    drawings.setdefault(node.name, []).append(node)
    rebuilt: Dict[str, Any] = {}
    for name, nodes in sorted(drawings.items()):
        try:
            terms = [_named(get_node_expressions(node, None), name) for node in nodes]
        except TriccRequiresError as exc:
            logger.info(f"{name} is not rebuilt: {exc.message}")
            continue
        terms = [t for t in terms if t is not None]
        if not terms:
            continue
        label = getattr(nodes[0], "label", None) or name
        rebuilt[name] = TriccNodePopulate(
            id=generate_id(f"requires-rebuilt:{name}"),
            name=name,
            label=label,
            context=DERIVED_CONTEXT,
            source=name,
            expression=or_join(terms) if len(terms) > 1 else terms[0],
            datatype="boolean",
        )
    return rebuilt


def _walked_pages(project):
    """The pages of a linked project and their activity instances."""
    seen: Set[int] = set()
    stack = list((getattr(project, "pages", None) or {}).values())
    while stack:
        page = stack.pop()
        if id(page) in seen:
            continue
        seen.add(id(page))
        yield page
        instances = getattr(page, "instances", None)
        stack.extend(instances.values() if isinstance(instances, dict) else instances or [])
        nodes = (getattr(page, "nodes", None) or {}).values()
        stack.extend(n for n in nodes if hasattr(n, "nodes") and hasattr(n, "root"))


def _named(value, own: str, depth: int = 0):
    """``value`` with every node replaced by what names it in another intervention.

    A question, a diagnosis, a named calculate or populate becomes a reference to its name; an option
    its code; an activity, its start or an unnamed flow node (rhombus, exclusive, bridge) its own
    reach expression. A reference to ``own`` (an inherited version) is dropped: None, removed from an
    OR, false elsewhere.

    Raises:
        TriccRequiresError: ``E_REQUIRES_NOT_RETRIEVABLE`` for a node kind with no name and no reach
            expression.
    """
    from tricc_oo.models.base import TriccNull, TriccOperation, TriccOperator, TriccReference, TriccStatic
    from tricc_oo.models.calculate import TriccNodeActivityStart, TriccRhombusMixIn
    from tricc_oo.models.tricc import (
        TriccNodeActivity,
        TriccNodeCalculateBase,
        TriccNodeInputModel,
        TriccNodeSelectOption,
    )
    from tricc_oo.visitors.tricc import get_node_expressions

    if depth > 40:
        raise TriccRequiresError(E_REQUIRES_NOT_RETRIEVABLE, "the reach expression nests too deep")
    if isinstance(value, TriccOperation):
        refs = [_named(ref, own, depth + 1) for ref in value.reference]
        if value.operator == TriccOperator.OR:
            refs = [ref for ref in refs if ref is not None]
            if not refs:
                return None
            if len(refs) == 1:
                return refs[0]
        elif any(ref is None for ref in refs):
            if value.operator in (TriccOperator.ISTRUE, TriccOperator.PARENTHESIS) and len(refs) == 1:
                return None
            refs = [TriccStatic(False) if ref is None else ref for ref in refs]
        return TriccOperation(value.operator, refs)
    if value is None or isinstance(value, (TriccStatic, TriccNull, TriccReference, str, int, float, bool)):
        return value
    if isinstance(value, TriccNodeSelectOption):
        return TriccStatic(value.name)
    name = getattr(value, "name", None)
    if name == own:
        return None
    if isinstance(value, (TriccNodeActivity, TriccNodeActivityStart)) or isinstance(value, TriccRhombusMixIn):
        target = value.activity if isinstance(value, TriccNodeActivityStart) else value
        return _named(get_node_expressions(target, None), own, depth + 1)
    if name and isinstance(value, (TriccNodeInputModel, TriccNodeCalculateBase)):
        return TriccReference(name)
    if isinstance(value, TriccNodeCalculateBase):
        return _named(get_node_expressions(value, None), own, depth + 1)
    raise TriccRequiresError(
        E_REQUIRES_NOT_RETRIEVABLE,
        f"its reach expression reads {type(value).__name__} {getattr(value, 'id', value)!r}, which has no name",
    )


def _definition(node) -> Any:
    """The expression a calculate was drawn with (``expression``, else ``expression_reference``)."""
    return getattr(node, "expression", None) or getattr(node, "expression_reference", None)


def build_derived_copy(name: str, versions: List[Any]):
    """A free-standing ``TriccNodeCalculate`` computing ``name`` as the required form does, or None.

    The last drawing with an expression is copied (with ``W_REQUIRES_DERIVED_VERSIONS`` when there
    are several); its references stay unresolved names, resolved in the intervention that reads
    it. None when no drawing has an expression (the caller warns).
    """
    from tricc_oo.converters.utils import generate_id
    from tricc_oo.models.calculate import TriccNodeCalculate, TriccNodePopulate
    from tricc_oo.models.ordered_set import OrderedSet

    populates = [v for v in versions if isinstance(v, TriccNodePopulate)]
    if populates:
        # read (or rebuilt) the same way here
        source = populates[-1]
        return source.copy(
            update={
                "id": generate_id(f"requires-derived:{name}"),
                "activity": None,
                "group": None,
                "prev_nodes": OrderedSet(),
                "next_nodes": OrderedSet(),
                "expression": source.expression.copy(deep=True) if source.expression is not None else None,
                # the walk sets a read populate's accessor again
                "expression_reference": None,
            }
        )
    versions = [v for v in versions if _definition(v) is not None]
    if not versions:
        return None
    source = versions[-1]
    if len(versions) > 1:
        logger.warning(
            f"{W_REQUIRES_DERIVED_VERSIONS}: {name!r} is computed {len(versions)} times in the required "
            "intervention; the last drawing is computed again here"
        )
    return TriccNodeCalculate(
        id=generate_id(f"requires-derived:{name}"),
        name=name,
        label=getattr(source, "label", None) or name,
        expression=_definition(source).copy(deep=True),
        datatype=getattr(source, "datatype", None),
    )


def referenced_names(project) -> Set[str]:
    """Names the loaded pages and library calculates reference (not retrievals)."""
    from tricc_oo.converters.retrieval import expression_nodes, reference_values

    found: Set[str] = set()
    for value in expression_nodes(project):
        reference_values(value, found)
    # values a display text interpolates (``{ds_vitA}`` in a note)
    for page in (getattr(project, "pages", None) or {}).values():
        for node in (getattr(page, "nodes", None) or {}).values():
            for field in ("label", "hint", "help"):
                found.update(_text_names(getattr(node, field, None)))
    return {name for name in found if not name.startswith("#")}


def _text_names(value) -> Set[str]:
    """The names a display text (``TriccText``, or one per language) interpolates."""
    if isinstance(value, dict):
        return set().union(*(_text_names(v) for v in value.values())) if value else set()
    names = getattr(value, "names", None)
    return set(names()) if callable(names) else set()


def build_required_reads(project) -> List[Any]:
    """One encounter read per required concept the intervention references (once per project).

    Fills ``project.required_read_nodes``.
    """
    from tricc_oo.converters.retrieval import reference_values

    if getattr(project, "required_read_nodes", None):
        return project.required_read_nodes
    required = set(getattr(project, "required_concepts", None) or ()) | set(
        getattr(project, "activity_requires", None) or ()
    )
    derived = getattr(project, "required_derived", None) or {}
    if not required and not derived:
        return []
    # a derived calculate read here is computed again, and what it reads is required in turn; as a
    # required concept, it is the first version and a drawing here is a later one
    # (feature/20261204-requires-derived-calculates.md)
    referenced = referenced_names(project)
    copies: Dict[str, Any] = {}
    flow: List[str] = []
    pending = sorted(name for name in referenced if name in derived and name not in required)
    while pending:
        name = pending.pop()
        if name in copies or name in flow:
            continue
        copy = build_derived_copy(name, derived[name])
        if copy is None:
            flow.append(name)
            continue
        copies[name] = copy
        for ref in sorted(reference_values(copy.expression)):
            referenced.add(ref)
            if ref in derived and ref not in required and ref not in copies:
                pending.append(ref)
    used = sorted(required & referenced)
    project.required_read_nodes = [build_encounter_read(code, project) for code in used] + [
        copies[name] for name in sorted(copies)
    ]
    if used:
        logger.info(f"required concepts read from the encounter: {', '.join(used)}")
    if copies:
        logger.info(f"required calculates computed again: {', '.join(sorted(copies))}")
    if flow:
        logger.warning(
            f"{W_REQUIRES_FLOW_CALCULATE}: {', '.join(sorted(flow))} read here, computed by the required "
            "intervention from its flow (no expression) and not persisted: give it a concept type to "
            "persist it, or write its expression"
        )
    return project.required_read_nodes


def build_encounter_read(code: str, project=None):
    """The ``TriccNodePopulate`` (``context="encounter"``) reading ``code`` from the encounter."""
    from tricc_oo.converters.datadictionnary import find_concept
    from tricc_oo.converters.retrieval import _data_type_to_item, _property_text
    from tricc_oo.converters.utils import generate_id
    from tricc_oo.models.calculate import TriccNodePopulate

    concept: Optional[Any] = None
    code_systems = getattr(project, "code_systems", None)
    if code_systems:
        concept = find_concept(code_systems, code, None)
    return TriccNodePopulate(
        option_codes=dict((getattr(project, "required_option_codes", None) or {}).get(code) or {}),
        id=generate_id(f"requires:{code}"),
        name=code,
        label=(getattr(concept, "display", None) or code),
        context="encounter",
        source=code,
        concept_type=_property_text(concept, "conceptType") if concept is not None else None,
        data_type=_data_type_to_item(_property_text(concept, "dataType")) if concept is not None else None,
    )
