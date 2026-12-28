from __future__ import annotations

from typing import Any, Dict, List, Optional, Union, Set, Tuple
from fhir.resources.codesystem import CodeSystem
from fhir.resources.valueset import ValueSet
from pydantic import BaseModel
from tricc_oo.converters.utils import get_rand_name
from tricc_oo.models.base import (
    TriccNodeBaseModel, Expression, TriccOperation,
    TriccNull, TriccStatic, TriccReference, TriccNodeType, TriccGroup, triccName,
    TriccEdge, b64, triccId, DisplayText,
)

import logging
import re


logger = logging.getLogger(__name__)
TRICC_TRUE_VALUE = "true"
TRICC_FALSE_VALUE = "false"


class TriccNodeCalculateBase(TriccNodeBaseModel):
    # input: Dict[TriccOperation, TriccNodeBaseModel] = {}
    reference: Union[
        List[Union[TriccNodeBaseModel, TriccReference, TriccStatic]], Expression, TriccReference, TriccStatic
    ] = None
    expression_reference: Union[str, TriccOperation] = None
    last: bool = None
    datatype: str = "boolean"
    priority: Union[float, int, None] = None

    # to use the enum value of the TriccNodeType
    class Config:
        use_enum_values = True  # <--

    def make_instance(self, instance_nb, activity, **kwargs):
        # shallow copy
        instance = super().make_instance(instance_nb, activity=activity)
        # input = {}
        # instance.input = input
        self.expression.copy() if self.expression is not None else None

        if isinstance(self.expression_reference, (TriccOperation, TriccReference, TriccStatic, TriccNull)):
            instance.expression_reference = self.expression_reference.copy()
        if self.reference:
            instance.reference = [
                (
                    e.copy()
                    if isinstance(e, (TriccReference, TriccOperation))
                    else (TriccReference(e.name) if hasattr(e, "name") else e)
                )
                for e in self.reference
            ]
        else:
            instance.reference = None
        if instance.base_instance != self:
            instance.version = self.version + 1
        return instance

    def __init__(self, **data):
        if "name" not in data:
            data["name"] = get_rand_name(data.get("id", None))
        super().__init__(**data)

    def append(self, elm):
        self.reference.append(elm)

    def get_references(self):
        if isinstance(self.reference, set):
            return self.reference
        elif isinstance(self.reference, list):
            return set(self.reference)
        elif isinstance(self.expression_reference, TriccOperation):
            return self.expression_reference.get_references()
        elif isinstance(self.reference, TriccOperation):
            return self.reference.get_references()

        elif self.reference:
            return self.reference

    def __str__(self):
        return self.get_name()


class TriccNodeActivity(TriccNodeBaseModel):
    tricc_type: TriccNodeType = TriccNodeType.activity
    # an instance scope (feature/20261224-dmn-dispatch.md §2.2, inline): the activities this one reaches
    # through Go to calls of the default instance get this instance number, so a target page of an inline
    # dispatch keeps its own instance of everything it reaches
    instance_scope: Optional[int] = None
    # starting point of the activity
    root: TriccNodeBaseModel
    # edge list
    edges: List[TriccEdge] = []
    # copy of the edge for later restauration
    unused_edges: List[TriccEdge] = []
    # nodes part of that actvity
    nodes: Dict[str, TriccNodeBaseModel] = {}
    # groups
    groups: Dict[str, TriccGroup] = {}
    # save the instance on the base activity
    instances: Dict[int, TriccNodeBaseModel] = {}
    relevance: Optional[Union[Expression, TriccOperation]] = None
    # caclulate that are not part of the any skip logic:
    # - inputs
    # - dangling calculate
    # - case definition
    calculates: List[TriccNodeCalculateBase] = []
    applicability: Optional[Union[Expression, TriccOperation]] = None
    # plain-language twin of ``applicability`` (text or {lang: text}); informational
    intent: Optional[Union[str, Dict[str, str]]] = None
    is_sequence_defined: bool = False
    # resolved from the calls and the start node: shown on its own form page; the goto
    # that set it, for the conflict check of a shared instance
    # (feature/20261120-questionnaire-pages.md)
    page: bool = False
    page_set_by: Optional[str] = None

    # redefine
    def make_instance(self, instance_nb=None, **kwargs):
        from tricc_oo.models.calculate import (
            TriccNodeDisplayBridge,
            TriccNodeBridge,
        )

        # shallow copy
        if instance_nb in self.instances:
            return self.instances[instance_nb]
        else:
            instance = super().make_instance(instance_nb, activity=None)
            base_instance = self.base_instance or self
            instance.base_instance = base_instance
            # instance.base_instance = self
            # we duplicate all the related nodes (not the calculate, duplication is manage in calculate version code)
            nodes = {}
            instance.nodes = nodes
            edges = []
            instance.edges = edges
            unused_edges = []
            instance.edges = unused_edges
            calculates = []
            instance.calculates = calculates
            relevance = None
            instance.relevance = relevance
            groups = {}
            instance.groups = groups
            instance.group = instance
            instance.activity = instance
            for edge in self.edges:
                instance.edges.append(edge.make_instance(instance_nb, activity=instance))
            instance.update_nodes(self.root)
            # we walk throught the nodes and replace them when ready
            for node in list(
                filter(
                    lambda p_node: isinstance(p_node, (TriccNodeDisplayBridge, TriccNodeBridge)),
                    list(self.nodes.values()),
                )
            ):
                instance_node = instance.update_nodes(node)
                # a bridge can be a dangling calculate too: the path injected for a rhombus that has no
                # incoming edge, through which the walk enters a page whose start has no edge
                if node in self.calculates and instance_node:
                    instance.calculates.append(instance_node)
            for node in list(
                filter(
                    lambda p_node: p_node != self.root
                    and not isinstance(p_node, (TriccNodeDisplayBridge, TriccNodeBridge)),
                    list(self.nodes.values()),
                )
            ):
                instance_node = instance.update_nodes(node)
                if node in self.calculates and instance_node:
                    instance.calculates.append(instance_node)
            # update parents
            for node in list(
                filter(
                    lambda p_node: getattr(p_node, "parent", None) is not None,
                    list(instance.nodes.values()),
                )
            ):
                new_parent = list(
                    filter(
                        lambda p_node: p_node.base_instance == node.parent,
                        list(instance.nodes.values()),
                    )
                )
                if new_parent:
                    node.parent = new_parent[0]
                else:
                    logger.error("Parent not found in the activity")
            for group in self.groups.values():
                instance.update_groups(group)
                # update parent group
            for group in self.groups.values():
                instance.update_groups_group(group)

            return instance

    def update_groups_group(self, group):
        # point the copies nested in ``group`` (template) at the copy of ``group``
        group_instance = next((g for g in self.groups.values() if g.base_instance is group), None)
        for instance_group in self.groups.values():
            parent = getattr(instance_group.base_instance, "group", None)
            if parent is group and group_instance is not None:
                instance_group.group = group_instance
            elif not isinstance(parent, TriccGroup):
                instance_group.group = self

    def update_groups(self, group):
        # create new group
        instance_group = group.make_instance(self.instance, activity=self)
        instance_group.activity = self
        # update the group in all activity: a node copy has the activity as its group, its
        # template (base_instance) still has the template group
        for node in list(self.nodes.values()):
            origin = getattr(node, "base_instance", None)
            if node.group == group or getattr(origin, "group", None) is group:
                node.group = instance_group
        self.groups[instance_group.id] = instance_group

    def update_nodes(self, node_origin):
        from tricc_oo.models.calculate import (
            TriccNodeActivityStart,
            TriccNodeActivityEnd,
            TriccRhombusMixIn,
        )

        updated_edges = 0
        node_instance = None
        if not isinstance(node_origin, TriccNodeSelectOption):
            # do not perpetuate the instance number in the underlying activities
            if isinstance(node_origin, TriccNodeActivity):
                node_instance = node_origin.make_instance(
                    node_origin.instance if node_origin.instance < 100 else 0,
                    activity=self,
                )
            else:
                node_instance = node_origin.make_instance(self.instance, activity=self)
            self.nodes[node_instance.id] = node_instance
            if isinstance(node_instance, (TriccNodeActivityEnd)):
                node_instance.set_name()
            # update root
            if (
                isinstance(node_origin, (TriccNodeActivityStart, TriccNodeMainStart))
                and node_origin == node_origin.activity.root
            ):
                self.root = node_instance
            if issubclass(node_instance.__class__, TriccRhombusMixIn):
                old_path = node_origin.path
                if old_path is not None:
                    node_instance.path = None
                    for n in node_instance.activity.nodes.values():
                        if n.base_instance.id == old_path.id:
                            node_instance.path = n
                    # test next_nodes to check that the instance has already prev/next
                    if node_instance.path is None and node_instance.next_nodes:
                        logger.critical("new path not found")
                elif len(node_instance.prev_nodes) == 1:
                    node_origin.path = list(node_instance.prev_nodes)[0]
                elif not (
                    len(node_instance.reference) == 1
                    and issubclass(node_instance.reference[0].__class__, TriccNodeInputModel)
                ):
                    logger.warning("Rhombus without a path")
                    exit(1)
            # generate options
            elif issubclass(node_instance.__class__, TriccNodeSelect):
                for key, option_instance in node_instance.options.items():
                    updated_edges += self.update_edges(node_origin.options[key], option_instance)
            updated_edges += self.update_edges(node_origin, node_instance)
            if updated_edges == 0:
                node_edge = list(
                    filter(
                        lambda x: (x.source == node_instance.id or x.source == node_instance),
                        node_instance.activity.edges,
                    )
                )
                if len(node_edge) == 0 and not issubclass(node_origin.__class__, TriccNodeCalculateBase):
                    logger.warning(
                        "no edge was updated for node {}::{}::{}::{}".format(
                            node_instance.activity.get_name(),
                            node_instance.__class__,
                            node_instance.get_name(),
                            node_instance.instance,
                        )
                    )
        return node_instance

    def update_edges(self, node_origin, node_instance):
        updates = 0

        for edge in self.edges:
            if edge.source == node_origin.id or edge.source == node_origin:
                edge.source = node_instance.id
                updates += 1
            if edge.target == node_origin.id or edge.target == node_origin:
                edge.target = node_instance.id
                updates += 1
        return updates

    def get_end_nodes(self):
        from tricc_oo.models.calculate import (
            TriccNodeEnd,
            TriccNodeActivityEnd,
        )

        return list(
            filter(
                lambda x: isinstance(x, (TriccNodeActivityEnd))
                or (isinstance(x, (TriccNodeEnd)) and isinstance(self.root, TriccNodeMainStart)),
                self.nodes.values(),
            )
        )


class TriccNodeDisplayModel(TriccNodeBaseModel):
    name: str
    image: Optional[b64] = None
    hint: Optional[Union[DisplayText, TriccNodeBaseModel]] = None
    help: Optional[Union[DisplayText, TriccNodeBaseModel]] = None
    group: Optional[Union[TriccGroup, TriccNodeActivity]] = None
    relevance: Optional[Union[Expression, TriccOperation]] = None
    default: Optional[Union[Expression, TriccOperation, TriccReference, TriccStatic]] = None
    trigger: Optional[Union[Expression, TriccOperation, TriccReference]] = None
    priority: Union[float, int, None] = None
    concept_type: str = None
    datatype: str = None
    # explicit CodeSystem concept (YAML `concept`) when it is not the node name;
    # concept_system is a code_systems key, CodeSystem url, id or name
    concept_code: Optional[str] = None
    concept_system: Optional[str] = None
    # to use the enum value of the TriccNodeType


class TriccNodeNote(TriccNodeDisplayModel):
    tricc_type: TriccNodeType = TriccNodeType.note
    datatype: str = "string"
    is_sequence_defined: bool = True


class TriccNodeInputModel(TriccNodeDisplayModel):
    required: Optional[Union[Expression, TriccOperation, TriccReference, TriccStatic]] = "1"
    constraint_message: Optional[DisplayText] = None
    required_message: Optional[DisplayText] = None
    constraint: Optional[Expression] = None
    save: Optional[str] = None  # contribute to another calculate
    is_sequence_defined: bool = True


class TriccNodeDate(TriccNodeInputModel):
    tricc_type: TriccNodeType = TriccNodeType.date
    datatype: str = "date"


class TriccNodeTrigger(TriccNodeInputModel):
    tricc_type: TriccNodeType = TriccNodeType.trigger


class TriccNodeMainStart(TriccNodeBaseModel):
    tricc_type: TriccNodeType = TriccNodeType.start
    form_id: Optional[str] = None
    process: Optional[str] = None
    relevance: Optional[Union[Expression, TriccOperation]] = None
    datatype: str = "boolean"


class TriccSegment(TriccNodeActivity):
    """Process / CPG-common-process container.

    Same shape as ``TriccNodeActivity`` (root, nodes, edges, make_instance)
    but a distinct class: a page whose root is ``TriccNodeMainStart`` is a
    segment; a page whose root is ``TriccNodeActivityStart`` stays an activity.
    The main start remains a separate node and is this container's ``root``.
    """

    tricc_type: TriccNodeType = TriccNodeType.segment


def node_container_for_root(root, **kwargs):
    """Build a TriccSegment when ``root`` is a main start, else TriccNodeActivity."""
    cls = TriccSegment if isinstance(root, TriccNodeMainStart) else TriccNodeActivity
    return cls(root=root, **kwargs)


class TriccNodeLinkIn(TriccNodeBaseModel):
    tricc_type: TriccNodeType = TriccNodeType.link_in
    datatype: str = "n/a"


class TriccNodeLinkOut(TriccNodeBaseModel):
    tricc_type: TriccNodeType = TriccNodeType.link_out
    reference: Optional[Union[TriccNodeLinkIn, triccId]] = None
    # no need to copy
    datatype: str = "n/a"


class TriccNodeGoTo(TriccNodeBaseModel):
    tricc_type: TriccNodeType = TriccNodeType.goto
    link: Union[TriccNodeActivity, triccId]
    datatype: str = "n/a"
    #  n > 0: named nested activity instance; 0: auto-unique instance
    # -1: DEPRECATED, use as_group=False (feature/20261120-questionnaire-pages.md)
    instance: int = 1
    # None: not set, the called activity_start decides (feature/20261120-questionnaire-pages.md)
    page: Optional[bool] = None
    # False: inline the activity in the caller (no group, no instance)
    as_group: Optional[bool] = None

    # no need ot copy
    def make_instance(self, instance_nb, activity, **kwargs):
        # shallow copy
        instance = super().make_instance(instance_nb, activity=activity)
        # do not use activity instance for goto
        instance.instance = self.instance
        return instance


class TriccNodeBlock(TriccNodeGoTo):
    """Uses a block: ``link`` names the block instance built for ``args``.

    Linked like a ``goto`` with ``as_group=False``: the block is cloned and inlined; with
    ``as_group`` or ``page`` resolved true its nodes are wrapped in a generated group.
    """

    tricc_type: TriccNodeType = TriccNodeType.block
    instance: int = -1
    args: Dict[str, Any] = {}


class TriccNodeSelectOption(TriccNodeDisplayModel):
    tricc_type: TriccNodeType = TriccNodeType.select_option
    label: DisplayText
    save: Optional[str] = None
    select: TriccNodeInputModel
    list_name: str
    is_none: bool = False

    def get_datatype(self):
        if self.name.isnumeric():
            return "number"
        else:
            return "string"

    def make_instance(self, instance_nb, activity, select, **kwargs):
        # shallow copy
        instance = super().make_instance(instance_nb, activity=activity)
        instance.select = select
        return instance

    def get_name(self):
        name = super().get_name()
        select_name = self.select.get_name()
        return select_name + "|" + name


class TriccNodeSelect(TriccNodeInputModel):
    filter: Optional[str] = None
    options: Dict[int, TriccNodeSelectOption] = {}
    list_name: str

    def get_datatype(self):
        rtype = set()
        for k, o in self.options.items():
            rtype.add(o.get_datatype())
        if len(rtype) > 1:
            return "mixed"
        else:
            return rtype.pop()

    def make_instance(self, instance_nb, activity, **kwargs):
        # shallow copy, no copy of filter and list_name
        instance = super().make_instance(instance_nb, activity=activity)
        instance.options = {}
        for key, option in self.options.items():
            instance.options[key] = option.make_instance(instance_nb, activity=activity, select=instance)
        return instance


class TriccNodeSelectOne(TriccNodeSelect):
    tricc_type: TriccNodeType = TriccNodeType.select_one


class TriccNodeSelectYesNo(TriccNodeSelectOne):
    pass


class TriccNodeAcceptDiagnostic(TriccNodeSelectYesNo):
    severity: Optional[str] = None
    priority: Union[float, int, None] = None


class TriccParentMixIn(BaseModel):
    parent: Optional[TriccNodeBaseModel] = None


#    options: List[TriccNodeSelectOption] = [TriccNodeSelectOption(label='Yes', name='yes'),
#                 TriccNodeSelectOption(label='No', name='no')]
class TriccNodeSelectNotAvailable(TriccNodeSelectOne, TriccParentMixIn):
    ...


class TriccNodeSelectMultiple(TriccNodeSelect):
    tricc_type: TriccNodeType = TriccNodeType.select_multiple


class TriccNodeNumber(TriccNodeInputModel):
    min: Optional[float] = None
    max: Optional[float] = None
    datatype: str = "number"
    # no need to copy min max in make isntance


class TriccNodeDecimal(TriccNodeNumber):
    tricc_type: TriccNodeType = TriccNodeType.decimal


class TriccNodeInteger(TriccNodeNumber):
    tricc_type: TriccNodeType = TriccNodeType.integer


class TriccNodeQuantity(TriccNodeNumber):
    """A numeric answer that carries a unit of measure.

    Exported as an SDC ``quantity`` Questionnaire item (with a
    ``questionnaire-unit`` extension) so the answer is a full ``Quantity`` rather
    than a bare decimal, and extracted to ``Observation.valueQuantity`` with the
    unit preserved. ``unit`` is the human-readable code (e.g. ``C``, ``kg``);
    ``unit_system`` / ``unit_code`` default to UCUM.
    """

    tricc_type: TriccNodeType = TriccNodeType.quantity
    unit: Optional[str] = None
    unit_system: Optional[str] = None
    unit_code: Optional[str] = None


class TriccNodeText(TriccNodeInputModel):
    tricc_type: TriccNodeType = TriccNodeType.text
    datatype: str = "string"


class TriccNodeMoreInfo(TriccNodeInputModel, TriccParentMixIn):
    tricc_type: TriccNodeType = TriccNodeType.help
    datatype: str = "n/a"


class TriccIntervention(BaseModel):
    """One intervention being converted: its loaded activities, terminology and outputs.

    A tricc.yaml project with several ``interventions`` builds one TriccIntervention per
    entry (``config`` holds that entry); without ``interventions`` the whole
    input is a single implicit intervention. Formerly ``TriccProject``.
    """

    title: str = "My project"
    description: str = ""
    # default language (tricc.yaml parameters.languages.default) and every configured one
    lang_code: str = "en"
    languages: List[str] = []
    # abstract graph / Scheduling
    # abs_graph: MultiDiGraph = MultiDiGraph()
    # abs_graph_process_start: Dict = {}
    # implementation graph
    # impl_graph: MultiDiGraph = MultiDiGraph()
    # impl_graph_process_start: Dict = {}
    # authored graph
    # graph: MultiDiGraph = MultiDiGraph()
    # graph_process_start: Dict = {}
    # list of context:
    pages: Dict[str, TriccNodeActivity] = {}
    # draw.io: ``asGroup`` of each page's start node by page id, read before the pages are
    # built, for the goto bridge skip (feature/20261120-questionnaire-pages.md)
    start_as_group: Dict[str, bool] = {}
    start_pages: Dict[str, TriccNodeActivity] = {}
    # process name -> authored segments (main-start pages)
    segments: Dict[str, List[TriccSegment]] = {}
    images: List[Dict[str, str]] = []
    contexts: Set[triccName] = set()
    image_max_width: Optional[int] = None
    image_max_height: Optional[int] = None
    # tricc.yaml entry of this intervention (TriccInterventionConfig); None when implicit
    config: Optional[Any] = None
    # tricc.yaml ``calculate_code_system``: the calculate dictionary (url, id or name)
    calculate_code_system: Optional[str] = None
    # tricc.yaml ``retrieve_code_system``: the retrieval dictionary (url, id or name)
    retrieve_code_system: Optional[str] = None
    # retrievals the intervention uses, by code (``#name``), and their nodes; built once the
    # pages are loaded (tricc_oo.converters.retrieval.attach_used_retrievals)
    retrievals: Dict[str, Any] = {}
    retrieval_nodes: List[Any] = []
    # retrievals the tricc.yaml ``libraries`` define (``define "#code"`` with @retrieval.* tags),
    # by code; read with the retrieval dictionary (feature/20261201-logic-library-retrievals.md)
    library_retrievals: Dict[str, Any] = {}
    # concepts the interventions this one ``requires`` record (set by the runner), the
    # concepts its activities ``requires``, and the encounter reads built for the referenced
    # ones (tricc_oo.converters.requires, feature/20261125-requires-and-implied-retrievals.md)
    required_concepts: Set[str] = set()
    activity_requires: Set[str] = set()
    required_read_nodes: List[Any] = []
    # calculates the required interventions compute but do not persist, by name (set by the
    # runner): computed again here when read (feature/20261204-requires-derived-calculates.md)
    required_derived: Dict[str, List[Any]] = {}
    # option label -> code of the selects they ask, by name (set by the runner)
    required_option_codes: Dict[str, Dict[str, str]] = {}
    # () -> option label -> code of the selects of every intervention of the project, by name (read on
    # first use: an ODK form asks a facility retrieval with them, feature/20261227-odk-facility-questions.md)
    retrieval_answers: Optional[Any] = None
    # legacy form_id values already reported by intervention_name()
    ignored_form_ids: Set[str] = set()
    # Calculates from the tricc.yaml ``libraries`` (CQL defines); attached to the main
    # start page as dangling calculates, i.e. stashed next to the root.
    library_calculates: List[Any] = []
    # tricc.yaml ``decision_tables`` by id and ``aliases`` (DecisionTable / FunctionAlias),
    # read by the DMN expansion (feature/20261123-decision-tables.md)
    decision_tables: Dict[str, Any] = {}
    aliases: Dict[str, Any] = {}
    # keep each expanded call as DMN_CALL for an output strategy that evaluates the tables
    # itself (XLSFormCHTStrategy: dmn-<project>.js); set by the runner from the strategy class
    decision_table_calls: bool = False
    # tricc.yaml decision_table_max_inline_rows: XLSForm reads larger tables from an instance
    decision_table_max_inline_rows: int = 10
    # tricc.yaml simplify_expressions (fix/20261202-simplify-operations.md)
    simplify_expressions: bool = True
    # tricc.yaml ``parameters`` (free settings read by the strategies, e.g. dhis2_org_units)
    parameters: Dict[str, Any] = {}
    # tricc.yaml ``outputs``: settings per output, e.g. ``{"opensrp": {"app_id": ["bkm"]}}``
    # (feature/20261216-opensrp-app-id.md)
    outputs: Dict[str, Any] = {}
    # tricc.yaml ``processes``: the number of each custom process (feature/20261224-dmn-dispatch.md §2.1);
    # the process chain and the FHIR process orders place them among the CPG processes
    process_numbers: Dict[str, int] = {}
    # Functions the tricc.yaml ``libraries`` declare, by name: FunctionSignature (return
    # type, arguments, CQL documentation tags such as @retrieve); see
    # tricc_oo.converters.cql_library.function_signature
    function_signatures: Dict[str, Any] = {}
    # the calls' shared state across the walks (tricc_oo.visitors.calls.CallState) and the data
    # needs report it fills (feature/20261125-calculate-functions.md §2.6, §4)
    call_state: Optional[Any] = None
    # the output writes each calculate function once and calls it (Feature.FUNCTION_BODIES,
    # FHIRStrategy: a Helper ``define function``); otherwise each distinct call is a hidden
    # calculate (feature/20261227-function-bodies.md). Set by the runner
    function_bodies: bool = False
    data_needs: List[Dict[str, Any]] = []
    # block pages (rooted by block_start), by id: templates, never start pages
    blocks: Dict[str, Any] = {}

    def register_segment(self, segment: TriccSegment) -> None:
        root = getattr(segment, "root", None)
        proc = getattr(root, "process", None) or "main"
        self.segments.setdefault(proc, [])
        if segment not in self.segments[proc]:
            self.segments[proc].append(segment)

    def _legacy_form_ids(self) -> List[str]:
        """Distinct ``form_id`` of the loaded roots, main start first."""
        activities = []
        for process in ["main", *[p for p in self.start_pages if p != "main"]]:
            page = self.start_pages.get(process)
            activities.extend(page if isinstance(page, (list, tuple)) else [page])
        activities.extend(self.pages.values())
        found = []
        for activity in activities:
            form_id = getattr(getattr(activity, "root", None), "form_id", None)
            form_id = str(form_id).strip() if form_id is not None else ""
            if form_id and form_id not in found:
                found.append(form_id)
        return found

    def intervention_name(self) -> str:
        """Name of the form in every output (see feature/20261008-intervention-name-replaces-form-id.md).

        With a tricc.yaml intervention: its ``name``, else its ``id``; a drawing ``form_id`` is
        ignored and reported once per distinct value. Without one (implicit single
        intervention): the main start's legacy ``form_id``, else the project title slug.
        Empty only for an empty title; callers keep their own default for that case.
        """
        intervention = getattr(self, "config", None)
        if intervention is not None:
            name = getattr(intervention, "name", None) or getattr(intervention, "id", None) or ""
            for form_id in self._legacy_form_ids():
                if form_id not in self.ignored_form_ids:
                    self.ignored_form_ids.add(form_id)
                    logger.warning(
                        f"form_id {form_id!r} is ignored when interventions are declared; "
                        f"set interventions[].name (intervention {intervention.id!r} uses {name!r})"
                    )
            return name
        legacy = self._legacy_form_ids()
        if legacy:
            return legacy[0]
        return re.sub(r"[^a-z0-9]+", "_", (self.title or "").lower()).strip("_")

    def export_form_title(self, fallback_label: Optional[str] = None) -> str:
        """Intervention title from tricc.yaml, else the start-node label, else project title."""
        intervention = getattr(self, "config", None)
        titled = getattr(intervention, "title", None) if intervention is not None else None
        if titled:
            return titled
        if fallback_label:
            return fallback_label
        return self.title

    # dict of code_system_id: codesystem
    code_systems: Dict[str, CodeSystem] = {}
    # (code_systems key, code) of the concepts loaded from the tricc.yaml terminology;
    # their text wins over the one authored in activities
    terminology_concepts: Set[Tuple[str, str]] = set()
    # dict of valueset_id: valueset
    value_sets: Dict[str, ValueSet] = {}

    # class Config:
    # Allow arbitrary types for validation
    #    arbitrary_types_allowed = True


# Deprecated name, kept for code outside this repository.
TriccProject = TriccIntervention
