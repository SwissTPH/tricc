import logging

from tricc_oo.visitors.calls import CallState, check_project_calls
from tricc_oo.converters.xml_to_tricc import (
    apply_goto_page_to_activity,
    apply_goto_repeat_to_activity,
    create_activity,
    read_start_as_group,
    resolve_as_group,
    resolve_goto_page,
    wrap_snippet_in_group,
)
from tricc_oo.visitors.tricc import (
    load_calculate,
    set_expression_simplification,
    set_prev_next_node,
    replace_node,
    stashed_node_func,
    clone_activity_for_snippet,
    inject_activity_as_snippet,
)
from tricc_oo.visitors.utils import PROCESSES

from tricc_oo.models import (
    OrderedSet,
    TriccNodeActivity,
    TriccNodeBlock,
    TriccNodeGoTo,
    TriccNodeLinkOut,
    TriccNodeMoreInfo,
    TriccNodeSelect,
    TriccNodeSelectNotAvailable,
    TriccRhombusMixIn,
    get_node_from_list

)

from tricc_oo.strategies.input.base_input_strategy import BaseInputStrategy
from tricc_oo.strategies.input.param_build import ParamBuild
from tricc_oo.converters.drawio_params import (
    drawio_add_calculate,
    drawio_calculates,
    drawio_render,
    drawio_resolver,
    drawio_template,
    normalize_types,
)
from tricc_oo.parsers.xml import read_drawio
from tricc_oo.strategies.registry import register_input_strategy

logger = logging.getLogger("default")


@register_input_strategy("DrawioStrategy")
class DrawioStrategy(BaseInputStrategy):

    processes = PROCESSES
    file_extensions = (".drawio",)

    def process_pages(self, start_page, project):
        # calls (decision tables, functions) are checked here and stay calls during the walk: bound
        # and expanded when their node is instantiated (feature/20261125-calculate-functions.md)
        call_state = project.call_state or CallState(project)
        project.call_state = call_state
        check_project_calls(project)
        call_state.start_page = start_page
        processed_nodes = OrderedSet()
        # create the graph
        self.linking_nodes(start_page.root, start_page, project.pages)
        # Save the calculate list [node]
        calculates = {}
        # save when a calcualte is used dict[name, Dict[id, node]]
        used_calculates = {}

        # save the node that are processed dict[id, node]

        # add save nodes and merge nodes
        set_expression_simplification(project.simplify_expressions)
        stashed_node_func(
            start_page.root,
            load_calculate,
            used_calculates=used_calculates,
            calculates=calculates,
            recursive=False,
            codesystems=project.code_systems,
            decision_tables=project.decision_tables,
            aliases=project.aliases,
            decision_table_calls=project.decision_table_calls,
            call_state=call_state,
            processed_nodes=processed_nodes,
            process=[start_page.root.process],
        )
        # unread free-standing calculates holding a call: bound now when saved, else dropped
        call_state.finish_walk(processed_nodes)
        project.data_needs = call_state.records

        logger.info("# check if all edges (arrow) where used")
        for key, page in project.pages.items():
            if page.unused_edges is not None and len(page.unused_edges) > 0:
                logger.warning(
                    "Page {0} has still {1}/{2} edges that were not used:".format(
                        page.label, len(page.unused_edges), len(page.edges)
                    )
                )
        # refresh the edges (were remove by previous code)

    def execute(self, file_content, media_path, project_config=None, intervention=None):
        project = self.new_project(project_config, intervention)
        self.load(file_content, media_path, project)
        return self.finalize(project, media_path)

    def load(self, file_content, media_path, project):
        # read all project.pages
        logger.info("# Create the activities from diagram project.pages")
        from tricc_oo.converters.drawio_params import read_start_as_activity_start, reject_dispatch_shapes

        config = getattr(project, "config", None)
        segments = bool(config is not None and getattr(config, "segments", None) is not None)
        diagrams = []
        for f in file_content:
            for diagram in read_drawio(f):
                normalize_types(diagram)
                reject_dispatch_shapes(diagram)
                if segments:
                    read_start_as_activity_start(diagram)
                diagrams.append(diagram)
        # every page is a template: one without parameters gets a single copy identical
        # to the original (same ids); a block is built only where it is used
        self._load_pages(diagrams, media_path, project)

    def _create_page(self, diagram, media_path, project):
        old_page_len = len(project.pages)
        id_tab = diagram.attrib.get("id")
        name_tab = diagram.attrib.get("name")
        if id_tab in project.pages:
            logger.critical(f"{id_tab} diagram (drawio tab) already loaded (Duplicate diagram ID ?)")
            exit(1)
        logger.info("Create the activity {0}::{1}".format(id_tab, name_tab))

        create_activity(diagram, media_path, project)
        if len(project.pages) == old_page_len:
            logger.error(f"diagram {id_tab}::{name_tab} was not loaded properly")

    def _load_pages(self, diagrams, media_path, project):
        """Build the pages: one copy of each diagram per distinct set of parameter values
        (feature/20261111-block-params-and-start-node.md)."""
        templates = {}
        for diagram in diagrams:
            template = drawio_template(diagram)
            if template.id in templates:
                logger.critical(f"{template.id} diagram (drawio tab) already loaded (Duplicate diagram ID ?)")
                exit(1)
            templates[template.id] = template
            # a goto's bridge skip needs the asGroup of the page it calls, built later
            as_group = read_start_as_group(diagram)
            if as_group is not None:
                project.start_as_group[template.id] = as_group

        def build(template, rendered):
            self._create_page(rendered, media_path, project)

        ParamBuild(templates, drawio_resolver(templates), project, drawio_render, build, drawio_add_calculate,
                   drawio_calculates).run()

    def finalize(self, project, media_path):
        """Write the project CodeSystems, then link the pages through ``link_project``.

        A draw.io file without a project intervention is one intervention: ``link_project``
        wraps its start pages in a generated main flow, like the YAML and mixed inputs.
        """
        logger.info("# Create the graph from the start node")
        self.write_terminology(project, media_path)
        return self.link_project(project)

    def linking_nodes(self, node, page, pages, processed_nodes=None, path=None):
        # New set per project. A mutable default survives the previous intervention,
        # and nodes compare equal by draw.io id, so a later project skips shared pages.
        if processed_nodes is None:
            processed_nodes = OrderedSet()
        if path is None:
            path = []
        # get the edges that have that node as source
        node_edge = list(
            filter(
                lambda x: (
                    (x.source and x.source == node.id)
                    or (not x.source and x.source_external_id and x.source_external_id == node.external_id)
                    or x.source == node
                ),
                page.edges,
            )
        )
        node.activity = page
        # build current path
        current_path = path + [node.id]
        # don't stop the walkthroug by default
        for edge in node_edge:
            # get target node
            if edge.target in page.nodes:
                target_node = page.nodes[edge.target]
                # link perv / next nodes
                # walk only if the target node was not processed already
                if target_node not in processed_nodes:
                    if isinstance(target_node, TriccNodeActivity):
                        self.linking_nodes(
                            target_node.root,
                            target_node,
                            pages,
                            processed_nodes,
                            current_path,
                        )
                        for c in target_node.calculates:
                            if len(c.prev_nodes) == 0:
                                self.linking_nodes(
                                    c,
                                    target_node,
                                    pages,
                                    processed_nodes,
                                    current_path,
                                )

                    elif isinstance(target_node, TriccNodeGoTo):
                        next_page = self.walkthrough_goto_node(target_node, page, pages, processed_nodes, current_path)
                        for n in page.nodes:
                            sn = page.nodes[n]
                            if (
                                issubclass(sn.__class__, TriccRhombusMixIn)
                                and isinstance(sn.reference, list)
                                and target_node in sn.reference
                            ):
                                sn.reference.remove(target_node)
                                sn.reference.append(next_page)
                        # set next page as node to link the next_node of the activity
                        if next_page is not None:
                            target_node = next_page
                    elif isinstance(target_node, TriccNodeLinkOut):
                        link_out = self.walkthrough_link_out_node(
                            target_node, page, pages, processed_nodes, current_path
                        )
                        if link_out is not None:
                            target_node = link_out
                    elif isinstance(node, TriccNodeMoreInfo):

                        if target_node.name == node.parent.name:
                            node.parent = target_node
                    if issubclass(target_node.__class__, TriccNodeSelect):
                        for key, option in target_node.options.items():
                            self.linking_nodes(option, page, pages, processed_nodes, current_path)
                    processed_nodes.add(target_node)
                    logger.debug(
                        "{}::{}: processed ({})".format(
                            "linking_nodes",
                            target_node.get_name(),
                            len(processed_nodes),
                        )
                    )
                    self.linking_nodes(target_node, page, pages, processed_nodes, current_path)
                elif edge.target in current_path:
                    logger.error(
                        "possible loop detected for node {0} in page {1}; path:".format(node.get_name(), page.label)
                    )
                    for node_id in current_path:
                        node = get_node_from_list(processed_nodes, node_id)
                        if node is not None:
                            logger.warning(node.get_name())
                if isinstance(node, TriccNodeSelectNotAvailable) and node.options:
                    for opt in node.options.values():
                        set_prev_next_node(opt, target_node)
                else:
                    set_prev_next_node(node, target_node)
            else:
                logger.error("target not found {0} for node {1}".format(edge.target, node.get_name()))
            # page.edges.remove(edge)

    def walkthrough_goto_node(self, node, page, pages, processed_nodes, current_path):
        # find the page
        if node.link in pages:
            next_page = pages[node.link]

            # asGroup false (deprecated: instance == -1), or a block: inline the target as a
            # snippet (no nested activity / wait); the instance number is then ignored
            as_group = resolve_as_group(node, next_page.root)
            is_block = isinstance(node, TriccNodeBlock)
            if is_block or not as_group:
                if not is_block and getattr(node, "instance", 1) not in (1, -1):
                    logger.warning(
                        f"goto {node.get_name()}: instance {node.instance} ignored, the activity is inlined"
                    )
                # Clone then link the snippet graph (make_instance clears prev/next;
                # nested gotos / edges inside the module need the same walk as a normal page).
                #
                # Use a *local* processed set for the clone walk. Sharing the caller's
                # processed_nodes marks snippet nodes as done so the parent walk skips
                # them after inject — then edges exist but prev_nodes stay empty/stale
                # (especially when the caller page is itself an activity instance).
                clone = clone_activity_for_snippet(node, next_page)
                clone.instance_scope = getattr(page, "instance_scope", None)
                logger.debug(
                    "linking snippet page {0} before inject into {1} from {2}".format(
                        next_page.label, page.label, node.get_name()
                    )
                )
                snippet_processed = OrderedSet()
                self.linking_nodes(clone.root, clone, pages, snippet_processed, list(current_path))
                for c in clone.calculates:
                    if len(getattr(c, "prev_nodes", []) or []) == 0:
                        self.linking_nodes(
                            c,
                            clone,
                            pages,
                            snippet_processed,
                            list(current_path),
                        )
                page_flag = resolve_goto_page(node, next_page.root)
                if page_flag or (is_block and as_group):
                    # a section (a page is one) needs a group: wrap the inlined nodes in one
                    wrap_snippet_in_group(clone, node, page_flag)
                entry = inject_activity_as_snippet(node, page, clone)
                logger.debug(
                    "injected page {0} as snippet into {1} from {2}".format(
                        next_page.label, page.label, node.get_name()
                    )
                )
                # Caller continues linking from entry on the parent page (full re-walk)
                return entry

            # walk thought the next page
            if node.instance == 0 or next_page.root.instance == 0:
                next_page = next_page.make_instance(
                    (1000 + node.activity.instance) if node.activity.instance > 1 else None
                )
            else:
                # return existing instance if any; a Go to of the default instance in an instance scope
                # (a target page of an inline dispatch and what it reaches) takes the scope's instance
                scope = getattr(page, "instance_scope", None)
                if scope and node.instance == 1:
                    next_page = next_page.make_instance(scope)
                    next_page.instance_scope = scope
                else:
                    next_page = next_page.make_instance(node.instance)
            apply_goto_repeat_to_activity(node, next_page)
            apply_goto_page_to_activity(node, next_page)
            if next_page.id not in pages:
                pages[next_page.id] = next_page
            logger.debug(
                "jumping to page {0}::{1} from {2}".format(next_page.label, next_page.instance, node.get_name())
            )
            if next_page not in processed_nodes:
                self.linking_nodes(next_page.root, next_page, pages, processed_nodes, current_path)
                for c in next_page.calculates:
                    if len(c.prev_nodes) == 0:
                        self.linking_nodes(
                            c,
                            next_page,
                            pages,
                            processed_nodes,
                            current_path,
                        )

                processed_nodes.add(next_page)

            replace_node(node, next_page, page)

            # continue on the initial page
            return next_page
        else:
            logger.critical(
                "node {0} from page {1} doesnot have a valid link: {2}".format(node.label, page.label, node.link)
            )
            exit(1)

    def walkthrough_link_out_node(self, node, page, pages, processed_nodes, current_path):
        if node.reference is not None:
            link_in_list = []
            link_in_page = None
            link_in_list += list(filter(lambda x: (x.name == node.reference), page.nodes.values()))
            if len(link_in_list) > 0 and link_in_page is None:
                link_in_page = page

            if not link_in_list:
                for page in pages.values():
                    link_in_list += list(filter(lambda x: (x.name == node.reference), page.nodes.values()))
                    # save the first page where a link is found to continue the walktrhough
                    if len(link_in_list) > 0:
                        if link_in_page is None:
                            link_in_page = page
                    break
            if len(link_in_list) == 0:
                logger.warning(
                    "link in {0} not found for link out {1} in page {2}".format(node.reference, node.name, page.label)
                )
            elif len(link_in_list) > 1:
                logger.warning(
                    "more than one link in {0} found for link out {1} in page {2}".format(
                        node.reference, node.name, page.label
                    )
                )
            else:
                # all good, only one target node found
                linked_target_node = link_in_list[0]

                # steal the edges
                replace_node(node, linked_target_node, page)

                if linked_target_node not in processed_nodes:
                    self.linking_nodes(
                        linked_target_node,
                        link_in_page,
                        pages,
                        processed_nodes,
                        current_path,
                    )
                return linked_target_node
        else:
            logger.warning("link out {0} in page {1} : reference not found".format(node.name, page.label))
