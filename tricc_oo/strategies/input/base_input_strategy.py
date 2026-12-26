import abc
import os
from typing import Sequence, Tuple

from tricc_oo.models.tricc import (
    TriccIntervention,
    TriccNodeMainStart,
    TriccSegment,
    node_container_for_root,
)
from tricc_oo.converters.utils import generate_id
from tricc_oo.visitors.tricc import (
    get_activity_wait,
    set_prev_next_node,
    export_proposed_diags,
    export_diags,
    create_determine_diagnosis_activity,
)
import logging

logger = logging.getLogger("default")


def check_page_roots(project) -> None:
    """Every page with an end has a way in: an edge from its root, or a calculate with no incoming edge.

    A root (``start``, ``activity_start``, ``block_start``) with no outgoing edge, on a page with no such
    calculate (a diagnosis, a populate), leaves the page's end out of reach: the walk never enters the page,
    and whatever waits for it (the next segment of the process chain, the node after a Go to) never
    resolves ("Stashed node list was unchanged").

    Raises:
        ValueError: ``E_PAGE_ROOT_UNCONNECTED``, naming every such page and its root.
    """
    from tricc_oo.models.calculate import TriccNodeActivityEnd, TriccNodeBridge, TriccNodeEnd

    findings = []
    for page in project.pages.values():
        root = getattr(page, "root", None)
        # a page whose flow starts from calculates with no incoming edge (diagnoses, populates) is entered
        # through them (the activity's dangling calculates), not through its root; a bridge is not one of
        # them: tricc_oo injects it as the path of a rhombus that has no incoming edge
        entries = [c for c in getattr(page, "calculates", None) or [] if not isinstance(c, TriccNodeBridge)]
        if root is None or entries:
            continue
        # the edges, not next_nodes: a draw.io page is wired to its next nodes during the walk
        if getattr(root, "next_nodes", None) or any(
            getattr(e, "source", None) in (root.id, root) for e in getattr(page, "edges", None) or []
        ):
            continue
        nodes = (getattr(page, "nodes", None) or {}).values()
        if any(isinstance(n, (TriccNodeActivityEnd, TriccNodeEnd)) for n in nodes):
            findings.append(
                f"page {page.id!r} ({page.label or page.name}): its root {root.id!r} has no outgoing edge"
            )
    if findings:
        raise ValueError(
            "E_PAGE_ROOT_UNCONNECTED: " + "; ".join(findings)
            + ". Nothing on the page can be reached, so it never ends: draw an edge from the start node to the "
            "page's first node."
        )


class BaseInputStrategy:
    input_path = None
    project = None
    processes = ["main"]
    #: file extensions this strategy reads (lower case, with the dot)
    file_extensions: Tuple[str, ...] = ()

    @classmethod
    def accepts(cls, paths: Sequence[str], kind: str = "files") -> bool:
        """Whether resolved ``paths`` are input this strategy reads (feature/20261217-source-resolvers.md §2).

        Default: ``kind="files"`` — at least one path, each a file with one of ``file_extensions``;
        ``kind="project"`` — one folder holding ``tricc.yaml``, or files as above. Override for
        other layouts.
        """
        from tricc_oo.resolvers.base import default_accepts

        return default_accepts(paths, kind, cls.file_extensions)

    def chain_processes(self, project) -> list:
        """The processes of the chain in run order: this strategy's, with the custom processes of tricc.yaml
        ``processes:`` placed by their number (feature/20261224-dmn-dispatch.md §2.1)."""
        custom = dict(getattr(project, "process_numbers", None) or {})
        if not custom:
            return list(self.processes)
        from tricc_oo.visitors.utils import ordered_processes

        known = [p for p in self.processes if p != "main"]
        return [p for p in ordered_processes(custom) if p in known or p in custom]

    def execute_linked_process(self, project):
        # create an overall activity only if not specified
        processes = self.chain_processes(project)
        if "main" not in project.start_pages:
            page_processes = [
                (
                    p.root.process,
                    p,
                )
                for p in list(project.pages.values())
                if getattr(p.root, "process", None)
            ]
            sorted_pages = {}
            diags = []
            proposed_diags = []
            for a in project.pages.values():
                proposed_diags += export_proposed_diags(a, [])
                diags +=  export_diags(a, [])
            seen_diags = set()
            unique_diags = []
            for diag in proposed_diags:
                if diag.name not in seen_diags:
                    unique_diags.append(diag)
                    seen_diags.add(diag.name)
            # get the highest priority 
            for udiag in unique_diags:
                diag_map = [d.priority or 0 for d in diags if udiag.name == d.name[7:]]
                if diag_map:
                    udiag.priority = max((udiag.priority or 0), *diag_map)
            
            severity_order = {"severe": 3, "moderate": 2, "mild": 1, "light": 0}
            unique_diags = sorted(
                unique_diags,
                key=lambda x: (
                    -getattr(severity_order, x.severity or "light", 0),
                    x.label,
                ),
            )
            for process in processes:
                if process in [p[0] for p in page_processes]:
                    sorted_pages[process] = [p[1] for p in page_processes if p[0] == process]
                # only when the form proposes a classification: its manual classifications list
                # them (a form with anchors only reads final.<code> from the form it requires:
                # feature/20261204-requires-derived-calculates.md)
                elif process == "determine-diagnosis" and diags and unique_diags:
                    diags_activity = create_determine_diagnosis_activity(unique_diags)
                    sorted_pages[process] = [diags_activity]
                    project.start_pages["determine-diagnosis"] = diags_activity
                    if isinstance(diags_activity, TriccSegment):
                        project.register_segment(diags_activity)
            root_process = sorted_pages[list(sorted_pages.keys())[0]][0].root
            root = TriccNodeMainStart(
                id=generate_id("s-main"),
                form_id=root_process.form_id,
                label=root_process.label,
                process="main",
            )
            nodes = {}
            nodes[root.id] = root
            app = node_container_for_root(
                root, id=generate_id("a-main"), name=root_process.name, nodes=nodes
            )
            root.activity = app
            root.group = app
            # loop back to app to avoid None
            app.activity = app
            app.group = app
            # setting the activity/group to main
            # The segments run one after the other: the processes in care order, the segments of
            # a process in the intervention's order, each waiting for the previous one. An `end`
            # in a segment then stops every later one, whatever order the walk reaches their
            # nodes in (fix/20261214-segment-end-gating.md).
            prev_bridge = root
            prev_page = None
            for process in processes:
                for page in sorted_pages.get(process, []):
                    if prev_page is not None:
                        prev_bridge = get_activity_wait(prev_bridge, [prev_page], [page], activity=app)
                    else:
                        set_prev_next_node(prev_bridge, page, edge_only=True)
                    app.nodes[prev_bridge.id] = prev_bridge
                    page.activity = app
                    page.group = app
                    app.nodes[page.id] = page
                    prev_page = page

            return app
        else:
            return project.start_pages["main"]

    def __init__(self, input_path):
        self.input_path = input_path

    # walking function
    @abc.abstractmethod
    def execute(in_filepath, media_path):
        pass

    # ------------------------------------------------------------------
    # Building blocks, so several input strategies can feed one project
    # (tricc.yaml ``activity: {DrawioStrategy: [...], YamlStrategy: [...]}``).
    # ``execute`` == new_project + load + finalize for every strategy.
    # ------------------------------------------------------------------
    @staticmethod
    def new_project(project_config=None, intervention=None) -> TriccIntervention:
        project = TriccIntervention()
        if project_config is not None:
            project.title = project_config.title
            project.image_max_width = project_config.image_max_width()
            project.image_max_height = project_config.image_max_height()
            project.calculate_code_system = project_config.calculate_code_system
            project.retrieve_code_system = project_config.retrieve_code_system
            default_lang, languages = project_config.languages()
            if default_lang:
                project.lang_code = default_lang
                project.languages = languages
            from tricc_oo.models.decision_table import decode_aliases

            project.aliases = decode_aliases(project_config.aliases)
            project.decision_table_max_inline_rows = project_config.decision_table_max_inline_rows
            project.simplify_expressions = project_config.simplify_expressions
            project.parameters = dict(project_config.parameters or {})
            project.outputs = {key: dict(block) for key, block in project_config.outputs.items()}
            project.process_numbers = project_config.process_numbers()
        project.config = intervention
        return project

    @staticmethod
    def load_decision_tables(project, sources) -> None:
        """Load tricc.yaml ``decision_tables`` (``[(path, yaml text)]``) into ``project.decision_tables``.

        Raises:
            DecisionTableError: A file is not a valid table, or two files share an id.
        """
        from tricc_oo.models.decision_table import DecisionTableError, read_table

        tables = dict(project.decision_tables or {})
        for path, text in sources:
            table = read_table(text, path)
            if table.id in tables:
                raise DecisionTableError("E_DMN_SHAPE", f"{path}: decision table {table.id!r} is defined twice.")
            tables[table.id] = table
        project.decision_tables = tables

    def load(self, file_content, media_path, project) -> None:
        """Read this strategy's files into ``project.pages``; no linking."""
        raise NotImplementedError

    @staticmethod
    def load_terminology(project, sources) -> None:
        """Load tricc.yaml ``terminology`` CodeSystems into ``project.code_systems``.

        ``sources`` is ``[(path, json text)]``. Keys follow the drawio import: the
        CodeSystem ``name`` (the concept-code prefix, e.g. ``demo`` for ``demo.fever``),
        falling back to its ``id``, so concepts added later by an input strategy land in
        the same CodeSystem.
        """
        import json

        from fhir.resources.codesystem import CodeSystem

        for path, text in sources:
            data = json.loads(text)
            if data.get("resourceType") != "CodeSystem":
                raise ValueError(f"{path}: terminology files must be FHIR CodeSystem resources")
            code_system = CodeSystem.model_validate(data)
            key = code_system.name or code_system.id
            if not key:
                raise ValueError(f"{path}: CodeSystem needs a name or id")
            if key in project.code_systems:
                raise ValueError(f"{path}: CodeSystem {key!r} is defined twice in terminology")
            if code_system.concept is None:
                code_system.concept = []
            project.code_systems[key] = code_system
            project.terminology_concepts.update((key, c.code) for c in code_system.concept)

    @staticmethod
    def load_libraries(project, sources) -> None:
        """Parse tricc.yaml ``libraries`` (``[(path, cql text)]``) into calculates.

        ``define "#code"`` entries are retrievals and go to ``project.library_retrievals``
        (feature/20261201-logic-library-retrievals.md). Function declarations go to
        ``project.function_signatures``, linked with the functions
        of the calculate dictionary (load the terminology first;
        feature/20261125-calculate-functions.md §1).
        """
        from tricc_oo.converters.cql_library import (
            build_library_calculates,
            link_functions,
            parse_cql_library_functions,
            parse_cql_library_retrievals,
            read_dictionary_functions,
        )
        from tricc_oo.converters.retrieval import E_RETRIEVAL_TWICE, TriccRetrievalError

        seen = {}
        retrieved = {}
        declared = {}
        library_functions = {}
        for path, text in sources:
            for name, signature in parse_cql_library_functions(text, path).items():
                if name in declared:
                    raise ValueError(f"{path}: function {name!r} is already declared in {declared[name]}")
                declared[name] = path
                library_functions[name] = signature
            # ``define "#code"``: retrievals (feature/20261201-logic-library-retrievals.md)
            for code, retrieval in parse_cql_library_retrievals(text, path).items():
                if code in retrieved:
                    raise TriccRetrievalError(
                        f"{path}: retrieval {code} is already defined in {retrieved[code]}", E_RETRIEVAL_TWICE
                    )
                retrieved[code] = path
                project.library_retrievals[code] = retrieval
            for calc in build_library_calculates(text, path):
                if calc.name in seen:
                    raise ValueError(f"{path}: define {calc.name!r} is already defined in {seen[calc.name]}")
                seen[calc.name] = path
                project.library_calculates.append(calc)
        project.function_signatures.update(link_functions(library_functions, read_dictionary_functions(project)))

    @staticmethod
    def write_terminology(project, media_path) -> None:
        """Write the project CodeSystems / ValueSets next to the media folder.

        Abstract (template) concepts are not written: they only exist to build each block
        use's concrete concepts (feature/20261111-block-params-and-start-node.md §18.8).
        """
        from tricc_oo.converters.datadictionnary import exportable_code_system

        out_dir = os.path.dirname(media_path)
        for k, v in project.code_systems.items():
            with open(os.path.join(out_dir, f"{k}_codesystem.json"), "w", encoding="utf-8") as file:
                file.write(exportable_code_system(v).json(indent=4))
        for k, v in project.value_sets.items():
            with open(os.path.join(out_dir, f"{k}_valueset.json"), "w") as file:
                file.write(v.json(indent=4))

    @staticmethod
    def attach_library_calculates(project, page) -> None:
        """Hang the tricc.yaml library calculates on ``page`` as dangling calculates.

        The walkers schedule a page's prev-less calculates when they reach its root, so
        library defines join the stash next to the root and are processed once their
        references are ready -- exactly like a free-floating calculate drawn on the page.

        The retrievals the loaded pages use (``"#name"``) are hung the same way
        (feature/20261109-project-retrievals.md), and so are the encounter reads of the
        required concepts they reference, first, so each is the first version of its concept
        (feature/20261125-requires-and-implied-retrievals.md §2).
        """
        from tricc_oo.converters.requires import build_required_reads
        from tricc_oo.converters.retrieval import build_used_retrievals

        if page is None:
            return
        calculates = list(build_required_reads(project))
        calculates += list(getattr(project, "library_calculates", None) or [])
        calculates += build_used_retrievals(project)
        if not calculates:
            return
        for calc in calculates:
            if calc.id in page.nodes:
                continue
            calc.activity = page
            calc.group = page
            page.nodes[calc.id] = calc
            page.calculates.append(calc)

    def link_project(self, project):
        """Build the main flow from the loaded pages, then link and process them.

        One ``CallState`` per project is shared by every ``process_pages``: a call in an earlier
        walk counts as an earlier call (feature/20261125-calculate-functions.md §2.6).

        Raises:
            ExpressionTypeError: ``E_CQL_MIXED_BRANCH_TYPES``, an ``if`` / ``case`` whose branches
                have different types (fix/20261209-mixed-branch-types.md), checked before the walk.
        """
        from tricc_oo.visitors.calls import CallState
        from tricc_oo.visitors.expression_checks import (
            check_boolean_tests,
            check_branch_types,
            check_constant_calculates,
        )

        check_boolean_tests(project)  # warnings first: shown even when an error follows
        check_constant_calculates(project)
        check_branch_types(project)
        check_page_roots(project)
        project.call_state = CallState(project)
        app = self.execute_linked_process(project)
        if app:
            project.start_pages["main"] = app
            project.pages[app.id] = app
            self.attach_library_calculates(project, app)
            self.process_pages(app, project)
            return project
        # Projects that only have non-main processes
        if project.start_pages:
            first = True
            for process, pages in project.start_pages.items():
                targets = pages if isinstance(pages, list) else [pages]
                for page in targets:
                    if first:
                        self.attach_library_calculates(project, page)
                        first = False
                    self.process_pages(page, project)
            return project
        return project if project.pages else None
