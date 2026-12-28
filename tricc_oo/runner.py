"""Run a TRICC conversion from a local project folder (``tricc.yaml`` + drawings).

Clinical projects live *outside* this repo. After ``pip install tricc-oo`` (or an
editable install), run::

    cd /path/to/almanach
    tricc -o ./build

``-i`` defaults to the current directory, which must contain ``tricc.yaml``
(optional) and the drawings. Google Drive file/folder URLs may appear in
``activity:`` next to local globs. ``tests/build.py`` remains the debug harness.
"""

from __future__ import annotations

import logging
import os
import tempfile
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

import tricc_oo.strategies  # noqa: F401  — register built-in strategies
from tricc_oo.converters.capabilities import (
    ResolvedStatement,
    TriccCapabilityError,
    check_output_options,
    output_key,
    check_output_statements,
    check_project,
    load_project_statements,
    report_issues,
)
from tricc_oo.converters.project_config import (
    CONFIG_FILENAMES,
    enforce_tricc_version,
    find_project_root,
    load_project_config_for_input,
    resolve_input_strategy,
    resolve_output_dir,
    resolve_output_strategies,
    resolve_segment_globs,
    valid_exts_for_strategy,
)
from tricc_oo.models.project_config import TriccInterventionConfig, TriccProjectConfig
from tricc_oo.strategies.input.base_input_strategy import BaseInputStrategy
from tricc_oo.strategies.output.base_output_strategy import TriccOutputSettingError
from tricc_oo.strategies.output.capabilities import Feature, declares_feature
from tricc_oo.visitors.calls import write_data_needs
from tricc_oo.strategies.registry import (
    all_input_extensions,
    get_input_strategy,
    get_output_strategy,
    get_test_strategy,
)
from tricc_oo.visitors.expression_checks import check_unknown_functions
from tricc_oo.converters.segments import (
    RUNTIME_SEGMENT_DISPATCH,
    DuplicateActivity,
    TriccSegmentError,
    merge_activities,
    plan_segments,
    scan_activity_files,
)
from tricc_oo.converters.static_functions import StaticContext, TriccStaticError, fold_project

logger = logging.getLogger("default")

Job = Tuple[Optional[TriccInterventionConfig], List[str]]
# One input strategy and the files it reads.
InputGroup = Tuple[str, List[str]]
GroupedJob = Tuple[Optional[TriccInterventionConfig], List[InputGroup]]


def list_local_folder_files(folder_path: str, valid_exts: Sequence[str] = (".drawio",)) -> List[str]:
    folder_path = os.path.abspath(folder_path)
    if not folder_path or not os.path.isdir(folder_path):
        return []
    files = [
        os.path.join(folder_path, name)
        for name in os.listdir(folder_path)
        if name.lower().endswith(tuple(valid_exts))
    ]
    return sorted(files)


def add_unique_files(files: List[str], new_paths: Sequence[str]) -> None:
    seen = {os.path.abspath(f) for f in files}
    for path in new_paths:
        abs_path = os.path.abspath(path)
        if abs_path not in seen:
            files.append(path)
            seen.add(abs_path)


def collect_local_files(in_filepath: str, skip_listing: bool = False) -> List[str]:
    """Collect top-level local files from comma-separated ``-i`` paths."""
    files: List[str] = []
    if skip_listing:
        return files
    for current in in_filepath.split(","):
        current = current.strip()
        if not current or current.startswith("https://"):
            continue
        if os.path.isdir(current):
            found = list_local_folder_files(current, valid_exts=all_input_extensions())
            if not found:
                logger.warning("No matching files found in folder: %s", current)
            else:
                logger.info("Found %s file(s) in folder.", len(found))
                add_unique_files(files, found)
        elif os.path.isfile(current) and current.lower().endswith(all_input_extensions()):
            add_unique_files(files, [current])
        elif os.path.exists(current):
            logger.warning("Skipping invalid input (unknown extension): %s", current)
    return files


def read_input_file_contents(files: Sequence[str]) -> List[str]:
    file_content: List[str] = []
    for path in files:
        try:
            with open(path, "r", encoding="utf-8") as handle:
                file_content.append(handle.read())
                logger.info("Loaded file: %s", path)
        except Exception as exc:
            logger.error("Error reading file %s: %s", path, exc)
    return file_content


def build_grouped_jobs(
    in_filepath: str,
    project_config: TriccProjectConfig,
    input_strategy: str,
    precollected_files: Optional[List[str]] = None,
    dest_dir: Optional[str] = None,
) -> List[GroupedJob]:
    """One job per intervention, its files grouped by input strategy.

    A list-form ``activity`` (and a project without interventions) gives a single group
    read with ``input_strategy``; a mapping gives one group per strategy, each glob
    filtered by that strategy's file extensions.
    """
    if project_config.interventions:
        project_root = find_project_root(in_filepath)
        if not project_root:
            raise ValueError(
                "tricc.yaml interventions require a local -i directory (or file) as the project root"
            )
        jobs: List[GroupedJob] = []
        for intervention in project_config.interventions:
            groups: List[InputGroup] = []
            for strategy_name, globs in intervention.activity_groups(input_strategy):
                # with segments: the activity list may be empty (the segments' activities are found by id)
                files = resolve_segment_globs(
                    project_root,
                    globs,
                    valid_exts_for_strategy(strategy_name),
                    dest_dir=dest_dir,
                    input_strategy=strategy_name,
                ) if globs else []
                groups.append((strategy_name, files))
            _add_block_files(project_root, project_config, groups, dest_dir)
            logger.info(
                "Intervention %s: %s",
                intervention.id,
                ", ".join(f"{len(files)} {name} file(s)" for name, files in groups),
            )
            jobs.append((intervention, groups))
        return jobs
    files = precollected_files if precollected_files is not None else collect_local_files(in_filepath)
    files = select_input_files(files, input_strategy, project_files(in_filepath, project_config))
    return [(None, [(input_strategy, files)])]


def project_files(in_filepath: str, project_config: TriccProjectConfig) -> Set[str]:
    """Absolute paths of the local ``decision_tables`` files of ``tricc.yaml``: project files read
    as tables, never as activities (fix/20261203-drawio-folder-tricc-yaml.md)."""
    project_root = find_project_root(in_filepath)
    patterns = [p for p in project_config.decision_tables if not (p or "").strip().startswith("https://")]
    if not project_root or not patterns:
        return set()
    try:
        return set(resolve_segment_globs(project_root, patterns, (".yaml", ".yml")))
    except ValueError:  # a glob that matches nothing is reported when the tables are read
        return set()


def select_input_files(files: Sequence[str], input_strategy: str, skip: Set[str] = frozenset()) -> List[str]:
    """The collected ``-i`` files the input strategy reads (a project without interventions).

    ``tricc.yaml`` / ``tricc.yml`` and the files in ``skip`` (the decision tables) are project files
    and are left out. A file with an extension the strategy does not read is left out with a
    warning: mixing input strategies needs a tricc.yaml intervention with an ``activity`` mapping.
    A strategy that declares no ``file_extensions`` gets every other file.

    Args:
        files: The collected files, in order.
        input_strategy: The input strategy name.
        skip: Absolute paths of project files that are not activities.

    Returns:
        The files to give ``input_strategy``, in order.
    """
    exts = tuple(e.lower() for e in valid_exts_for_strategy(input_strategy))
    selected: List[str] = []
    for path in files:
        if os.path.basename(path).lower() in CONFIG_FILENAMES or os.path.abspath(path) in skip:
            logger.debug("Project file, not an activity: %s", path)
        elif exts and not path.lower().endswith(exts):
            logger.warning(
                "Skipping %s: %s reads %s files only (to mix input strategies, list the files per "
                "strategy in a tricc.yaml intervention activity: {DrawioStrategy: [...], YamlStrategy: [...]})",
                path,
                input_strategy,
                ", ".join(exts),
            )
        else:
            selected.append(path)
    return selected


def _add_block_files(project_root, project_config, groups, dest_dir) -> None:
    """Read the tricc.yaml ``blocks`` with every intervention: each block file joins the
    first group whose strategy reads its extension (blocks are never listed on one)."""
    for block in project_config.blocks:
        for i, (strategy_name, files) in enumerate(groups):
            exts = valid_exts_for_strategy(strategy_name)
            if not block.path.lower().endswith(exts):
                continue
            for path in resolve_segment_globs(project_root, [block.path], exts, dest_dir=dest_dir):
                if path not in files:
                    groups[i] = (strategy_name, files + [path])
                    files = groups[i][1]
            break
        else:
            raise ValueError(f"block {block.id!r}: no input strategy of the intervention reads {block.path}")


def build_jobs(
    in_filepath: str,
    project_config: TriccProjectConfig,
    input_strategy: str,
    precollected_files: Optional[List[str]] = None,
    dest_dir: Optional[str] = None,
) -> List[Job]:
    """One job per intervention (globbed files), or a single job of collected files.

    Flat view of ``build_grouped_jobs`` (all groups' files, in order).
    """
    return [
        (intervention, [f for _, files in groups for f in files])
        for intervention, groups in build_grouped_jobs(
            in_filepath, project_config, input_strategy, precollected_files, dest_dir
        )
    ]


Sources = Sequence[Tuple[str, str]]  # (path, text)


def resolve_project_sources(
    in_filepath: str, project_config: TriccProjectConfig
) -> Tuple[List[Tuple[str, str]], List[Tuple[str, str]]]:
    """Read the tricc.yaml ``terminology`` (.json) and ``libraries`` (.cql) files."""
    if not project_config.terminology and not project_config.libraries:
        return [], []
    project_root = find_project_root(in_filepath)
    if not project_root:
        raise ValueError("tricc.yaml terminology / libraries require a local -i directory as the project root")

    def read(globs, exts):
        if not globs:
            return []
        files = resolve_segment_globs(project_root, globs, exts)
        return list(zip(files, read_input_file_contents(files)))

    return read(project_config.terminology, (".json",)), read(project_config.libraries, (".cql",))


def resolve_decision_table_sources(in_filepath: str, project_config: TriccProjectConfig) -> List[Tuple[str, str]]:
    """Read the tricc.yaml ``decision_tables`` files (``tables/<id>.yaml``)."""
    if not project_config.decision_tables:
        return []
    project_root = find_project_root(in_filepath)
    if not project_root:
        raise ValueError("tricc.yaml decision_tables require a local -i directory as the project root")
    files = resolve_segment_globs(project_root, project_config.decision_tables, (".yaml", ".yml"))
    return list(zip(files, read_input_file_contents(files)))


def resolve_capability_statements(in_filepath: str, project_config: TriccProjectConfig) -> List[ResolvedStatement]:
    """The active capability statements of ``tricc.yaml`` ``capabilities``, resolved (read from the
    project's copies, never from the network).

    Raises:
        TriccCapabilityError: ``E_CAPABILITY_FILE`` / ``E_CAPABILITY_EXTENDS``.
    """
    if not project_config.capabilities:
        return []
    project_root = find_project_root(in_filepath)
    if not project_root:
        from tricc_oo.converters.capabilities import file_error

        raise file_error("tricc.yaml", "its capabilities require a local project folder")
    return load_project_statements(project_root, project_config.capabilities)


def load_input_project(
    groups: Sequence[Tuple[str, Sequence[str], Sequence[str]]],
    media_path: str,
    project_config: TriccProjectConfig,
    intervention: Optional[TriccInterventionConfig],
    terminology: Sources = (),
    libraries: Sources = (),
    decision_tables: Sources = (),
    decision_table_calls: bool = False,
    required_concepts: Sequence[str] = (),
    function_bodies: bool = False,
    capability_statements: Sequence[ResolvedStatement] = (),
    required_derived: Optional[Dict[str, List[Any]]] = None,
    required_option_codes: Optional[Dict[str, Dict[str, str]]] = None,
    static_context: Optional[StaticContext] = None,
):
    """Build the TriccIntervention from ``(strategy name, files, contents)`` groups.

    Terminology and libraries are loaded first, so every activity sees the project
    CodeSystems and library calculates. A single group is finalised by its own strategy
    (same as its ``execute``); several groups are loaded into one project, then linked
    once, so a goto in one format can target an activity defined in the other.
    """
    strategies = [(get_input_strategy(name)(list(files)), contents) for name, files, contents in groups]
    project = strategies[0][0].new_project(project_config, intervention)
    # the output strategy evaluates the decision tables itself (CHT dmn-<project>.js)
    project.decision_table_calls = decision_table_calls
    # concepts the required interventions record (feature/20261125-requires-and-implied-retrievals.md §1)
    project.required_concepts = set(required_concepts)
    # calculates they compute without persisting (feature/20261204-requires-derived-calculates.md)
    project.required_derived = dict(required_derived or {})
    project.required_option_codes = dict(required_option_codes or {})
    # Feature.FUNCTION_BODIES: the output writes each calculate function once (FHIR Helper library);
    # otherwise each distinct call is a hidden calculate (feature/20261227-function-bodies.md)
    project.function_bodies = function_bodies
    BaseInputStrategy.load_terminology(project, terminology)
    BaseInputStrategy.load_libraries(project, libraries)
    BaseInputStrategy.load_decision_tables(project, decision_tables)
    for strategy, contents in strategies:
        logger.info("build the graph from strategy %s", type(strategy).__name__)
        strategy.load(list(contents), media_path, project)
    # OutputStrategy(), HasCapability(), OutputOption(): one value per output (feature/20261224-dmn-dispatch.md §1.3)
    fold_project(project, static_context)
    # every expression is checked before the walk (and the decision-table expansion)
    check_unknown_functions(project)
    # against the project's active output capability statements (raises on E_OUTPUT_UNSUPPORTED)
    report_issues(check_project(project, capability_statements))
    if len(strategies) == 1:
        return strategies[0][0].finalize(project, media_path)
    from tricc_oo.strategies.input.drawio import DrawioStrategy

    linker = DrawioStrategy([f for _, files, _ in groups for f in files])
    linker.write_terminology(project, media_path)
    return linker.link_project(project)


def required_intervention_concepts(
    project_config: TriccProjectConfig,
    jobs: Sequence[GroupedJob],
    intervention: Optional[TriccInterventionConfig],
    terminology: Sources = (),
    libraries: Sources = (),
    cache: Optional[Dict[str, Set[str]]] = None,
    derived: Optional[Dict[str, Dict[str, List[Any]]]] = None,
    decision_tables: Sources = (),
    option_codes: Optional[Dict[str, Dict[str, Dict[str, str]]]] = None,
) -> Set[str]:
    """Concepts recorded by the interventions ``intervention`` requires.

    Each required intervention's activities are loaded (not linked) and their inputs and
    persisted calculates collected (``requires.provided_concepts``).
    feature/20261125-requires-and-implied-retrievals.md §1.

    Args:
        project_config: The tricc.yaml configuration.
        jobs: The build jobs, ``[(intervention, [(strategy name, files)])]``.
        intervention: The intervention being built (None: no requires).
        terminology: Project CodeSystems, ``[(path, json text)]``.
        libraries: Project CQL libraries, ``[(path, cql text)]``.
        cache: Concepts already collected, by intervention id (filled).
        derived: Calculates they compute without persisting, by intervention id then name
            (filled; feature/20261204-requires-derived-calculates.md). A calculate drawn without an
            expression is rebuilt from the walked intervention as a derived populate.
        decision_tables: Project decision tables, for that walk.
        option_codes: The option label -> code of their selects, by intervention id then name (filled).

    Returns:
        The union of the concepts the required interventions record.
    """
    from tricc_oo.converters.requires import (
        derived_calculates,
        flow_calculate_names,
        generated_calculates,
        provided_concepts,
        rebuild_flow_calculates,
        select_option_codes,
        walked_provided_concepts,
    )

    if intervention is None or not intervention.requires:
        return set()
    cache = {} if cache is None else cache
    derived = {} if derived is None else derived
    option_codes = {} if option_codes is None else option_codes
    by_id = {item.id: (item, groups) for item, groups in jobs if item is not None}
    found: Set[str] = set()
    for required in intervention.requires:
        if required not in cache:
            config, groups = by_id[required]
            project = BaseInputStrategy.new_project(project_config, config)
            BaseInputStrategy.load_terminology(project, terminology)
            BaseInputStrategy.load_libraries(project, libraries)
            with tempfile.TemporaryDirectory() as media_path:
                for name, files in groups:
                    get_input_strategy(name)(list(files)).load(read_input_file_contents(files), media_path, project)
            cache[required] = provided_concepts(project)
            derived[required] = derived_calculates(project)
            option_codes[required] = select_option_codes(project)
            # what the walk generates and what the flow computes (feature/20261204-requires-derived-calculates.md)
            walked = _walk_required(project_config, config, groups, terminology, libraries, decision_tables)
            if walked is not None:
                cache[required] |= walked_provided_concepts(walked)
                derived[required].update(generated_calculates(walked, set(derived[required]) | cache[required]))
                flow = flow_calculate_names(derived[required])
                derived[required].update(
                    {name: [node] for name, node in rebuild_flow_calculates(walked, flow).items()}
                )
        found |= cache[required]
    return found


def project_option_codes(
    project_config: TriccProjectConfig,
    jobs: Sequence[GroupedJob],
    terminology: Sources = (),
    libraries: Sources = (),
    option_codes: Optional[Dict[str, Dict[str, Dict[str, str]]]] = None,
) -> Dict[str, Dict[str, str]]:
    """Option label -> code of the selects every intervention of the project asks, by name.

    Each intervention's activities are loaded (not linked) once; ``option_codes`` (by intervention id,
    as ``required_intervention_concepts`` fills it) is reused and filled. An ODK form asks a facility
    retrieval with the answers of the select that records it, e.g. in the facility intervention
    (feature/20261227-odk-facility-questions.md).
    """
    from tricc_oo.converters.requires import select_option_codes

    option_codes = {} if option_codes is None else option_codes
    found: Dict[str, Dict[str, str]] = {}
    for config, groups in jobs:
        if config is None:
            continue
        if config.id not in option_codes:
            project = BaseInputStrategy.new_project(project_config, config)
            BaseInputStrategy.load_terminology(project, terminology)
            BaseInputStrategy.load_libraries(project, libraries)
            try:
                with tempfile.TemporaryDirectory() as media_path:
                    for name, files in groups:
                        get_input_strategy(name)(list(files)).load(
                            read_input_file_contents(files), media_path, project
                        )
            except Exception as exc:  # an intervention that does not load gives no answers
                logger.warning(f"intervention {config.id}: not read for its select answers ({exc})")
                option_codes[config.id] = {}
                continue
            option_codes[config.id] = select_option_codes(project)
        for name, codes in option_codes[config.id].items():
            merged = found.setdefault(name, {})
            for label, code in codes.items():
                merged.setdefault(label, code)
    return found


def _walk_required(project_config, config, groups, terminology, libraries, decision_tables):
    """The required intervention, linked and walked, or None when it does not build (logged).

    Its walk gives the calculates it generates and the reach expression of those it gets from its
    flow (feature/20261204-requires-derived-calculates.md).
    """
    logger.info("walk the required intervention %s", config.id)
    try:
        with tempfile.TemporaryDirectory() as media_path:
            walked = load_input_project(
                [(name, files, read_input_file_contents(files)) for name, files in groups],
                media_path,
                project_config,
                config,
                terminology=terminology,
                libraries=libraries,
                decision_tables=decision_tables,
            )
    except (Exception, SystemExit) as exc:  # the walk exits on a stall
        logger.warning(
            f"{config.id} does not build ({exc!r}): what it generates or gets from its flow is not carried over"
        )
        return None
    return walked


def required_intervention_derived(
    intervention: Optional[TriccInterventionConfig], derived: Dict[str, Dict[str, List[Any]]]
) -> Dict[str, List[Any]]:
    """Calculates the interventions ``intervention`` requires compute without persisting, by name.

    Read from ``derived`` as filled by ``required_intervention_concepts``; for a name computed by
    several required interventions, their drawings in ``requires`` order
    (feature/20261204-requires-derived-calculates.md).
    """
    found: Dict[str, List[Any]] = {}
    for required in (intervention.requires or []) if intervention is not None else []:
        for name, versions in (derived.get(required) or {}).items():
            found.setdefault(name, []).extend(versions)
    return found


def required_intervention_option_codes(
    intervention: Optional[TriccInterventionConfig], option_codes: Dict[str, Dict[str, Dict[str, str]]]
) -> Dict[str, Dict[str, str]]:
    """Option label -> code of the selects the interventions ``intervention`` requires ask, by name.

    Read from ``option_codes`` as filled by ``required_intervention_concepts``
    (feature/20261204-requires-derived-calculates.md).
    """
    found: Dict[str, Dict[str, str]] = {}
    for required in (intervention.requires or []) if intervention is not None else []:
        for name, codes in (option_codes.get(required) or {}).items():
            merged = found.setdefault(name, {})
            for label, code in codes.items():
                merged.setdefault(label, code)
    return found


def run_one_export(
    files: Sequence[str],
    file_content: Sequence[str],
    out_dir: str,
    input_strategy_name: str,
    output_strategy_name: str,
    project_config: TriccProjectConfig,
    intervention: Optional[TriccInterventionConfig],
    test_strategy_name: Optional[str] = None,
    terminology: Sources = (),
    libraries: Sources = (),
    decision_tables: Sources = (),
    capability_statements: Sequence[ResolvedStatement] = (),
) -> None:
    return run_grouped_export(
        [(input_strategy_name, files, file_content)],
        out_dir,
        output_strategy_name,
        project_config,
        intervention,
        test_strategy_name=test_strategy_name,
        terminology=terminology,
        libraries=libraries,
        decision_tables=decision_tables,
        capability_statements=capability_statements,
    )


def run_grouped_export(
    groups: Sequence[Tuple[str, Sequence[str], Sequence[str]]],
    out_dir: str,
    output_strategy_name: str,
    project_config: TriccProjectConfig,
    intervention: Optional[TriccInterventionConfig],
    test_strategy_name: Optional[str] = None,
    terminology: Sources = (),
    libraries: Sources = (),
    decision_tables: Sources = (),
    required_concepts: Sequence[str] = (),
    capability_statements: Sequence[ResolvedStatement] = (),
    required_derived: Optional[Dict[str, List[Any]]] = None,
    required_option_codes: Optional[Dict[str, Dict[str, str]]] = None,
    static_context: Optional[StaticContext] = None,
    retrieval_answers: Optional[Callable[[], Dict[str, Dict[str, str]]]] = None,
):
    os.makedirs(out_dir, exist_ok=True)
    media_path = os.path.join(out_dir, "media-tmp")
    OutputStrategyCls = get_output_strategy(output_strategy_name)
    project = load_input_project(
        groups,
        media_path,
        project_config,
        intervention,
        terminology=terminology,
        libraries=libraries,
        decision_tables=decision_tables,
        decision_table_calls=declares_feature(OutputStrategyCls, Feature.DECISION_TABLE_CALLS),
        required_concepts=required_concepts,
        function_bodies=declares_feature(OutputStrategyCls, Feature.FUNCTION_BODIES),
        capability_statements=capability_statements,
        required_derived=required_derived,
        required_option_codes=required_option_codes,
        static_context=static_context,
    )
    # the select answers of the whole project, read on first use (feature/20261227-odk-facility-questions.md)
    project.retrieval_answers = retrieval_answers
    output_strategy = OutputStrategyCls(project, out_dir)
    logger.info("Using strategy %s", OutputStrategyCls.__name__)
    output_strategy.check_retrievals()
    output_strategy.execute()
    # every call and where each argument came from (feature/20261125-calculate-functions.md §4)
    write_data_needs(project, out_dir)
    if test_strategy_name:
        TestStrategyCls = get_test_strategy(test_strategy_name)
        logger.info("Running test strategy %s", TestStrategyCls.__name__)
        try:
            TestStrategyCls(project, out_dir, output_strategy).execute()
        except Exception as exc:
            logger.error("Test strategy %s failed: %s", TestStrategyCls.__name__, exc)
    return output_strategy


def apply_cli_app_ids(project_config: TriccProjectConfig, cli_app_ids: Optional[Sequence[str]]) -> None:
    """Replace ``outputs.opensrp.app_id`` with the ``--app-id`` values, when there are any.

    The values are passed as given; ``OpenSRPStrategy`` checks them when it is created.
    """
    if cli_app_ids:
        project_config.outputs.setdefault("opensrp", {})["app_id"] = list(cli_app_ids)


def run_project_build(
    in_filepath: str,
    out_path: str,
    *,
    cli_input_strategy: Optional[str] = None,
    cli_output_strategy: Optional[str] = None,
    test_strategy_name: Optional[str] = None,
    precollected_files: Optional[List[str]] = None,
    cli_app_ids: Optional[Sequence[str]] = None,
) -> int:
    """Load ``tricc.yaml`` from ``in_filepath`` and convert. Returns a process exit code.

    ``cli_app_ids`` (``--app-id``) replaces ``tricc.yaml`` ``outputs.opensrp.app_id``
    (feature/20261216-opensrp-app-id.md).
    """
    try:
        project_config = load_project_config_for_input(in_filepath)
        enforce_tricc_version(project_config)
        apply_cli_app_ids(project_config, cli_app_ids)
    except Exception as exc:
        logger.critical("%s", exc)
        return 1
    input_strategy = resolve_input_strategy(cli_input_strategy, project_config)
    try:
        output_strategies = resolve_output_strategies(cli_output_strategy, project_config)
    except ValueError as exc:  # E_OUTPUT_NONE
        logger.critical("%s", exc)
        return 1
    try:
        jobs = build_grouped_jobs(
            in_filepath,
            project_config,
            input_strategy,
            precollected_files=precollected_files,
            dest_dir=os.path.join(out_path, ".tricc-drive-cache"),
        )
        terminology, libraries = resolve_project_sources(in_filepath, project_config)
        decision_tables = resolve_decision_table_sources(in_filepath, project_config)
        statements = resolve_capability_statements(in_filepath, project_config)
    except ValueError as exc:  # TriccCapabilityError included
        logger.critical("%s", exc)
        return 1
    check_output_statements(output_strategies, statements)
    try:
        # the outputs.<key> blocks against the statements' options (feature/20261217-output-options.md)
        report_issues(
            check_output_options(
                project_config.outputs,
                output_strategies,
                statements,
                [i.id for i in project_config.interventions],
            ),
            code="E_OUTPUT_OPTIONS",
        )
    except TriccCapabilityError as exc:
        logger.critical("%s", exc)
        return 1

    n_strategies = len(output_strategies)
    has_interventions = bool(project_config.interventions)
    any_loaded = False
    provided: Dict[str, Set[str]] = {}
    derived: Dict[str, Dict[str, List[Any]]] = {}
    option_codes: Dict[str, Dict[str, Dict[str, str]]] = {}
    answers: Dict[str, Dict[str, Dict[str, str]]] = {}
    checked: Set[Optional[str]] = set()
    pool: Optional[List[InputGroup]] = None
    for strategy_name in output_strategies:
        built = {}
        covered = output_interventions(project_config, strategy_name, statements)
        skipped: Set[str] = set()
        static_context = StaticContext.for_output(strategy_name, statements, project_config.outputs)
        # the segments are planned only for the interventions this output builds, and those they require
        # (read for their concepts): outputs.<key>.interventions leaves the others out
        planned = interventions_read(project_config, covered)
        try:
            if pool is None and any(i is not None and i.has_segments() and i.id in planned for i, _ in jobs):
                pool = project_activity_pool(
                    in_filepath, project_config, input_strategy, dest_dir=os.path.join(out_path, ".tricc-drive-cache")
                )
            output_jobs = [
                (
                    intervention,
                    segment_job_groups(
                        intervention, job_groups, pool or [], decision_tables, static_context,
                        runtime_segment_dispatch(strategy_name, static_context),
                        os.path.join(out_path, ".tricc-segments", strategy_name), strategy_name,
                        custom=project_config.process_numbers(),
                    )
                    if intervention is not None and intervention.has_segments() and intervention.id in planned
                    else job_groups,
                )
                for intervention, job_groups in jobs
            ]
        except (TriccSegmentError, TriccStaticError, ValueError) as exc:
            logger.critical("%s", exc)
            return 1
        for intervention, job_groups in output_jobs:
            if covered is not None and intervention is not None and intervention.id not in covered:
                logger.info(
                    "%s: skips %s (outputs.%s.interventions)",
                    strategy_name, intervention.id, output_key(strategy_name, statements),
                )
                skipped.add(intervention.id)
                continue
            groups = [(name, files, read_input_file_contents(files)) for name, files in job_groups]
            if not any(contents for _, _, contents in groups):
                logger.critical("No valid input files found or loaded")
                return 1
            any_loaded = True
            intervention_id = intervention.id if intervention is not None else None
            out_dir = resolve_output_dir(
                out_path,
                strategy_name,
                intervention_id,
                has_interventions=has_interventions,
                n_strategies=n_strategies,
            )
            try:
                output_strategy = run_grouped_export(
                    groups,
                    out_dir,
                    strategy_name,
                    project_config,
                    intervention,
                    test_strategy_name=test_strategy_name,
                    terminology=terminology,
                    libraries=libraries,
                    decision_tables=decision_tables,
                    required_concepts=required_intervention_concepts(
                        project_config, output_jobs, intervention, terminology, libraries, provided, derived,
                        decision_tables, option_codes,
                    ),
                    required_derived=required_intervention_derived(intervention, derived),
                    required_option_codes=required_intervention_option_codes(intervention, option_codes),
                    retrieval_answers=lambda: answers.setdefault(
                        "all", project_option_codes(project_config, jobs, terminology, libraries, option_codes)
                    ),
                    # the project is the same for every output: check it once per intervention,
                    # with the first output that builds it
                    capability_statements=statements if intervention_id not in checked else (),
                    static_context=static_context,
                )
            except (TriccCapabilityError, TriccOutputSettingError, TriccStaticError) as exc:
                logger.critical("%s", exc)
                return 1
            checked.add(intervention_id)
            if intervention is not None:
                built[intervention.id] = output_strategy
        try:
            _link_follow_ups(project_config, built, skipped, strategy_name)
        except Exception as exc:
            logger.critical("%s", exc)
            return 1
    if not any_loaded:
        logger.critical("No valid drawio files found or loaded")
        return 1
    logger.info("Conversion completed successfully")
    return 0


def interventions_read(project_config: TriccProjectConfig, covered: Optional[Set[str]]) -> Set[str]:
    """The ids of the interventions an output reads: those it builds (``covered``; None: all of them) and,
    transitively, the interventions they require (read for their concepts)."""
    by_id = {i.id: i for i in project_config.interventions}
    todo = list(by_id) if covered is None else [i for i in covered if i in by_id]
    seen: Set[str] = set()
    while todo:
        current = todo.pop()
        if current in seen:
            continue
        seen.add(current)
        todo.extend(r for r in by_id[current].requires or [] if r in by_id)
    return seen


def runtime_segment_dispatch(strategy_name: str, static_context: StaticContext) -> bool:
    """Whether the output chooses between segments at run time: the feature ``runtime_segment_dispatch``
    of its active statement, else of its strategy's declaration (feature/20261224-dmn-dispatch.md §2.2)."""
    if static_context.statement is not None:
        return RUNTIME_SEGMENT_DISPATCH in static_context.statement.features
    return declares_feature(get_output_strategy(strategy_name), RUNTIME_SEGMENT_DISPATCH)


def _strategy_for_path(path: str, candidates: Sequence[str]) -> Optional[str]:
    for name in candidates:
        exts = tuple(e.lower() for e in valid_exts_for_strategy(name))
        if exts and path.lower().endswith(exts):
            return name
    return None


def project_activity_pool(
    in_filepath: str, project_config: TriccProjectConfig, input_strategy: str, dest_dir: Optional[str] = None
) -> List[InputGroup]:
    """Every activity file of the project, where a segment's activity is looked up by id: the ``activity:``
    lists of all interventions, then the files of the ``activities/`` folder (the editor's layout).

    Returns:
        ``[(input strategy name, files)]``.
    """
    project_root = find_project_root(in_filepath)
    groups: Dict[str, List[str]] = {}
    seen: Set[str] = set()

    def add(strategy_name: str, files: Sequence[str]) -> None:
        for path in files:
            if os.path.abspath(path) not in seen:
                seen.add(os.path.abspath(path))
                groups.setdefault(strategy_name, []).append(path)

    for intervention in project_config.interventions:
        for strategy_name, globs in intervention.activity_groups(input_strategy):
            if not globs:
                continue
            try:
                add(strategy_name, resolve_segment_globs(
                    project_root, globs, valid_exts_for_strategy(strategy_name),
                    dest_dir=dest_dir, input_strategy=strategy_name,
                ))
            except ValueError:  # reported by the intervention that lists it
                continue
    folder = os.path.join(project_root or ".", "activities")
    candidates = list(dict.fromkeys([input_strategy, "YamlStrategy", "DrawioStrategy"]))
    if os.path.isdir(folder):
        for name in sorted(os.listdir(folder)):
            path = os.path.join(folder, name)
            strategy_name = _strategy_for_path(path, candidates) if os.path.isfile(path) else None
            if strategy_name:
                add(strategy_name, [path])
    return list(groups.items())


def segment_job_groups(
    intervention: TriccInterventionConfig,
    job_groups: Sequence[InputGroup],
    pool: Sequence[InputGroup],
    decision_tables: Sources,
    static_context: StaticContext,
    runtime_dispatch: bool,
    segments_dir: str,
    output: str = "",
    custom: Optional[Dict[str, int]] = None,
) -> List[InputGroup]:
    """The files one output reads for an intervention with ``segments:`` (feature/20261224-dmn-dispatch.md §2.1).

    The segment pages are planned for the output (dispatch entries resolved), written to
    ``segments_dir/<intervention>.segments.yaml`` and read first with ``YamlStrategy``; then come the
    intervention's own files (its ``activity:`` list and the blocks) and the files of the activities the
    segments reach.

    Raises:
        TriccSegmentError: ``E_SEGMENT_*``, ``E_DISPATCH_*``, ``E_CALL_ARG_UNKNOWN``, ``E_STATIC_UNRESOLVED``.
    """
    from tricc_oo.models.decision_table import read_table

    tables = {}
    for path, text in decision_tables:
        table = read_table(text, path)
        tables[table.id] = table
    duplicates: List[DuplicateActivity] = []
    explicit = scan_activity_files(job_groups, duplicates)
    activities = merge_activities(explicit, scan_activity_files(pool, duplicates), duplicates)
    for duplicate in duplicates:
        logger.warning("W_ACTIVITY_ID_DUPLICATE: %s", duplicate.message())
    explicit_ids = [a.id for a in explicit.values() if a.root_type != "block_start"]
    plan = plan_segments(
        intervention, activities, tables, static_context, runtime_dispatch, explicit=explicit_ids, output=output,
        custom=custom,
    )
    groups: List[InputGroup] = [(name, list(files)) for name, files in job_groups]
    present = {os.path.abspath(f) for _, files in groups for f in files}
    for activity_id in plan.activities:
        activity = activities[activity_id]
        if os.path.abspath(activity.path) in present:
            continue
        present.add(os.path.abspath(activity.path))
        at = next((i for i, (name, _) in enumerate(groups) if name == activity.strategy), None)
        if at is None:
            groups.append((activity.strategy, [activity.path]))
        else:
            groups[at][1].append(activity.path)
    text = plan.yaml_text()
    if text:
        os.makedirs(segments_dir, exist_ok=True)
        path = os.path.join(segments_dir, f"{intervention.id}.segments.yaml")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        at = next((i for i, (name, _) in enumerate(groups) if name == "YamlStrategy"), None)
        if at is None:
            groups.append(("YamlStrategy", [path]))
        else:
            groups[at][1].insert(0, path)
    groups = [(name, files) for name, files in groups if files]
    logger.info(
        "Intervention %s (%s): %s segment page(s); reads %s",
        intervention.id, output, len(plan.pages), ", ".join(f"{len(files)} {name} file(s)" for name, files in groups),
    )
    return groups


def output_interventions(
    project_config: TriccProjectConfig, strategy_name: str, statements: Sequence[ResolvedStatement]
) -> Optional[Set[str]]:
    """The interventions an output builds: ``outputs.<key>.interventions`` (feature/20261217-output-options.md
    §1.5), the key coming from the strategy's active statement; None (all of them) when it is not
    set or the strategy has no statement. The block is read through the strategy's options model
    (feature/20261226-statements-from-code.md §1), the model its statement's schema comes from."""
    from pydantic import ValidationError

    from tricc_oo.strategies.output.capabilities import options_model

    key = output_key(strategy_name, statements)
    block = project_config.outputs.get(key) if key else None
    if not isinstance(block, dict):
        return None
    try:
        strategy = get_output_strategy(strategy_name)
    except ValueError:  # not registered: no model to read through
        strategy = None
    try:
        chosen = options_model(strategy).read(block).interventions if strategy else block.get("interventions")
    except ValidationError:  # reported by check_output_options; read what is there
        chosen = block.get("interventions")
    return set(chosen) if isinstance(chosen, list) else None


def _link_follow_ups(
    project_config: TriccProjectConfig, built, skipped: Set[str] = frozenset(), strategy_name: str = ""
) -> None:
    """Link each follow-up intervention built to its parent; a parent this output skips
    (``outputs.<key>.interventions``) is not linked, with a warning."""
    if not project_config.interventions:
        return
    for intervention in project_config.interventions:
        child = built.get(intervention.id)
        if child is None:
            continue
        for start in intervention.follow_up_starts():
            parent = built.get(start.intervention)
            if parent is None and start.intervention in skipped:
                logger.warning(
                    "%s: follow-up %r is built without its parent %r, which this output skips "
                    "(its interventions option): they are not linked",
                    strategy_name, intervention.id, start.intervention,
                )
                continue
            if parent is None:
                raise ValueError(
                    f"follow-up {intervention.id!r} parent {start.intervention!r} was not built"
                )
            if start.on == "task" and hasattr(parent, "link_create_tasks"):
                # raised by its create_task nodes in this output, not by a rule
                continue
            parent.link_follow_up(child, start)
    _link_create_tasks(project_config, built)


def _link_create_tasks(project_config: TriccProjectConfig, built) -> None:
    """Task actions of the create_task nodes, in the outputs that build them (FHIR / OpenSRP);
    ``W_TASK_START_UNUSED`` for an ``on: task`` intervention no node targets
    (feature/20261208-create-task-fhir.md)."""
    builders = [s for s in built.values() if hasattr(s, "link_create_tasks")]
    if not builders:
        return
    targeted = set()
    for strategy in builders:
        strategy.link_create_tasks(built, project_config)
        targeted.update(getattr(strategy, "create_tasks", {}))
    for intervention in project_config.interventions:
        if intervention.id in built and intervention.task_start() is not None and intervention.id not in targeted:
            logger.warning(
                "W_TASK_START_UNUSED: intervention %r starts on: task but no create_task node targets it",
                intervention.id,
            )
