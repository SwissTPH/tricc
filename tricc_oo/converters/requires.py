"""Prerequisites gathered earlier in the same encounter (``requires``).

An intervention lists the interventions it requires (tricc.yaml ``requires``) and an
activity the concepts it requires (``requires`` in its YAML). Each required concept the
intervention references becomes an **encounter read**: a ``TriccNodePopulate`` with
``context="encounter"`` named by the concept and hung on the start page, so it is the first
version of the concept; a node of the intervention with the same name is a later version.
See feature/20261125-requires-and-implied-retrievals.md §1, §2.

What the required form computes without recording it is recomputed here (§5, #97): its
calculates and populate reads are copied, marked ``recomputed``, and read what the record
holds. A confirmed diagnosis ``final.<code>`` is read as the Condition ``<code>`` (proposed or
confirmed).
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, Iterable, List, Optional, Set

logger = logging.getLogger("default")

E_REQUIRES_UNKNOWN = "E_REQUIRES_UNKNOWN"

#: the diagnosis a form confirms (``visitors.tricc.get_diagnostic_node``)
FINAL_PREFIX = "final."
#: a rhombus on a select option is the reference ``"<select>[<option label>]"``
_OPTION_SUFFIX = re.compile(r"\[[^\]]*\]$")
#: node fields a recomputed copy does not take: its place in the required form's graph (the
#: loaded ``expression`` still names its references, so it is kept)
_GRAPH_FIELDS = {
    "id", "activity", "group", "next_nodes", "prev_nodes", "expression_inputs",
    "base_instance", "instance", "version", "path_len", "is_sequence_defined",
}
#: the node fields that hold an expression
_EXPRESSION_FIELDS = ("expression", "expression_reference", "reference", "remote_reference")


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


def recomputable_definitions(project) -> Dict[str, List[Any]]:
    """What the loaded activities of ``project`` compute without recording it, by name.

    The calculates the FHIR extraction does not record (``classify_extraction``) and the populate
    reads (not the retrievals): a form requiring this one recomputes them (§5).
    """
    from tricc_oo.converters.fhir.concept_mapper import classify_extraction
    from tricc_oo.converters.retrieval import is_retrieval_node
    from tricc_oo.models.calculate import TriccNodeAdd, TriccNodeCalculate, TriccNodeCount, TriccNodePopulate

    found: Dict[str, List[Any]] = {}
    for page in (getattr(project, "pages", None) or {}).values():
        for node in (getattr(page, "nodes", None) or {}).values():
            name = getattr(node, "name", None)
            if not name:
                continue
            if isinstance(node, TriccNodePopulate):
                recompute = not is_retrieval_node(node)
            else:
                recompute = isinstance(node, (TriccNodeCalculate, TriccNodeAdd, TriccNodeCount)) and not (
                    classify_extraction(node, getattr(project, "code_systems", None))
                )
            if recompute:
                found.setdefault(name, []).append(node)
    return found


def option_concept(name: str) -> str:
    """The select a ``"<select>[<option label>]"`` reference tests; ``name`` otherwise."""
    return _OPTION_SUFFIX.sub("", name)


def referenced_names(project) -> Set[str]:
    """Names the loaded pages and library calculates reference (not retrievals)."""
    from tricc_oo.converters.retrieval import expression_nodes, reference_values

    found: Set[str] = set()
    for value in expression_nodes(project):
        reference_values(value, found)
    return {name for name in found if not name.startswith("#")}


def build_required_reads(project) -> List[Any]:
    """The nodes that give this intervention what its required interventions produced.

    Once per project (fills ``project.required_read_nodes``), for each name the loaded pages
    reference, then each name the copies reference:

    - a required concept: an encounter read (§2);
    - ``final.<code>`` of a required concept: an encounter read of the Condition ``<code>``;
    - a calculate or populate read the required form does not record: its copies, marked
      ``recomputed`` (§5).

    A ``"<select>[<option>]"`` reference counts as its select.
    """
    if getattr(project, "required_read_nodes", None):
        return project.required_read_nodes
    required = set(getattr(project, "required_concepts", None) or ()) | set(
        getattr(project, "activity_requires", None) or ()
    )
    definitions = getattr(project, "required_definitions", None) or {}
    if not required and not definitions:
        return []
    from tricc_oo.converters.retrieval import reference_values

    reads, copies = [], []
    pending, seen = sorted(referenced_names(project)), set()
    while pending:
        name = pending.pop(0)
        if name in seen:
            continue
        seen.add(name)
        concept = option_concept(name)
        if concept != name:
            pending.append(concept)
        elif name in required:
            reads.append(build_encounter_read(name, project))
        elif name.startswith(FINAL_PREFIX) and name[len(FINAL_PREFIX):] in required:
            reads.append(build_encounter_read(name[len(FINAL_PREFIX):], project, name=name))
        elif name in definitions:
            for index, node in enumerate(definitions[name]):
                copy = recomputed_copy(node, index)
                copies.append(copy)
                found: Set[str] = set()
                for attribute in _EXPRESSION_FIELDS:
                    reference_values(getattr(copy, attribute, None), found)
                pending.extend(sorted(n for n in found if not n.startswith("#")))
    # the reads first: each is the first version of its concept
    project.required_read_nodes = reads + copies
    if reads:
        logger.info(f"required concepts read from the encounter: {', '.join(n.name for n in reads)}")
    if copies:
        logger.info(f"recomputed from the required interventions: {', '.join(sorted({n.name for n in copies}))}")
    return project.required_read_nodes


def recomputed_copy(node: Any, index: int = 0) -> Any:
    """A copy of a required form's calculate (or populate read), out of that form's graph.

    It is marked ``recomputed``: FHIR populates it from CQL rather than a live FHIRPath.
    """
    from tricc_oo.converters.utils import generate_id

    data = {}
    for field in type(node).model_fields:
        if field in _GRAPH_FIELDS:
            continue
        value = getattr(node, field, None)
        if value is None:
            continue
        if isinstance(value, list):
            value = [v.copy() if hasattr(v, "copy") and not isinstance(v, str) else v for v in value]
        elif hasattr(value, "copy") and not isinstance(value, (str, dict, set)):
            value = value.copy()
        data[field] = value
    copy = type(node)(id=generate_id(f"recompute:{node.name}:{index}"), **data)
    copy.recomputed = True
    return copy


def build_encounter_read(code: str, project=None, name: Optional[str] = None):
    """The ``TriccNodePopulate`` (``context="encounter"``) reading ``code`` from the encounter.

    ``name``: the node name when it is not ``code`` (``final.<code>``).
    """
    from tricc_oo.converters.datadictionnary import find_concept
    from tricc_oo.converters.retrieval import _data_type_to_item, _property_text
    from tricc_oo.converters.utils import generate_id
    from tricc_oo.models.calculate import TriccNodePopulate

    concept: Optional[Any] = None
    code_systems = getattr(project, "code_systems", None)
    if code_systems:
        concept = find_concept(code_systems, code, None)
    return TriccNodePopulate(
        id=generate_id(f"requires:{name or code}"),
        name=name or code,
        label=(getattr(concept, "display", None) or code),
        context="encounter",
        source=code,
        concept_type=_property_text(concept, "conceptType") if concept is not None else None,
        data_type=_data_type_to_item(_property_text(concept, "dataType")) if concept is not None else None,
    )
