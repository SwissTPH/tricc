"""
OpenSRPStrategy: openSRP / fhircore-specific FHIR export strategy for TRICC.

Extends ``FHIRStrategy`` with:
- One **Intervention PlanDefinition** for the whole project (today: one project = one
  Intervention) — one nested ``action`` per non-empty process, ``definitionCanonical``
  → **Questionnaire** for Start care (**due now**). Each action's ``trigger`` carries
  *both* the process-name named-event *and* the ``available-care`` named-event, so
  fhircore's ``NamedEventInterventionService`` discovers this single PlanDefinition
  directly (no wrapping catalog PD — see ``feature/careplan-intervention-plandefinition.md``).
- Optional Task StructureMaps for the **upcoming planning** feature only
  (Questionnaire **not due now** → Task with ``reasonReference`` → form later)
- RelatedPerson client-register contract (patient always = child; PI identifier)
- Top-level Composition (JSON only — no FSH dual-write)

**Do not** use Task / ActivityDefinition as the Start-care launch target. Task wrapping
is reserved for planning when the questionnaire is not due now. See
``feature/opensrp-register.md`` §2.1 and ``feature/opensrp-export-hygiene.md`` §4.

Output folder structure (matches fhircore expected layout)::

    output/<form_id>/
    ├── Composition.json
    ├── plan-definition/   # Intervention PD (on-demand + follow-up actions)
    ├── activity-definition/  # follow-up Task ActivityDefinitions (start.on: follow_up)
    ├── structure-map/     # extraction maps (QR → Observation/Condition) + optional Task maps
    ├── binary/
    ├── contract/          # related-person-contract.json
    └── …                  # Questionnaire / Library JSON from FHIRStrategy

Usage::

    tricc -i input.drawio -o output/ -O OpenSRPStrategy
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import stat
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from pydantic import Field, StringConstraints, ValidationError
from typing_extensions import Annotated

from tricc_oo.converters.duration import to_fhir_duration
from tricc_oo.converters.fhir.ids import (
    fhir_resource_id,
    readable_resource_filename,
    to_fhir_id,
)
from tricc_oo.converters.fhir.related_person import (
    AVAILABLE_CARE_NAMED_EVENT,
    RELATED_PERSON_CONTRACT,
    structure_map_related_person_hints,
)
from tricc_oo.converters.fhir.questionnaire_item_mapper import (
    build_choice_orientation_extension,
)
from tricc_oo.converters.fhir.session_helper import not_skipped_condition
from tricc_oo.converters.fhir.structuremap import target_structuremap_extension
from tricc_oo.converters.fhir.text_format import TEXT_FORMAT_MARKDOWN
from tricc_oo.strategies.output.base_output_strategy import TriccOutputSettingError
from tricc_oo.strategies.output.capabilities import Capabilities, OutputOptions
from tricc_oo.strategies.output.fhir_form import (
    DEFAULT_BASE_URL,
    FHIRStrategy,
)
from tricc_oo.strategies.registry import register_output_strategy
from tricc_oo.visitors.tricc import get_process
from tricc_oo.visitors.utils import PROCESSES

logger = logging.getLogger("default")

# ---------------------------------------------------------------------------
# openSRP / fhircore profile URLs
# ---------------------------------------------------------------------------
OPENSRP_QUESTIONNAIRE_PROFILE = (
    "http://hl7.org/fhir/uv/sdc/StructureDefinition/sdc-questionnaire"
)
OPENSRP_PLANDEFINITION_PROFILE = (
    "http://hl7.org/fhir/StructureDefinition/PlanDefinition"
)
OPENSRP_COMPOSITION_PROFILE = (
    "http://hl7.org/fhir/StructureDefinition/Composition"
)

# cpg-common-process trigger system
CPG_COMMON_PROCESS_SYSTEM = "http://hl7.org/fhir/uv/cpg/CodeSystem/cpg-common-process"

# Extension URLs used by fhircore
FHIRCORE_EXT_CQL_INPUT = (
    "http://hl7.org/fhir/uv/sdc/StructureDefinition/sdc-questionnaire-cqlInputResources"
)
FHIRCORE_EXT_PLAN_DEFINITIONS = (
    "http://hl7.org/fhir/uv/sdc/StructureDefinition/sdc-questionnaire-planDefinitions"
)
# The only extension fhircore reads to evaluate CQL initialExpressions
# (feature/20260929-cql-populate-wiring.md §1).
CQF_EXT_LIBRARY = "http://hl7.org/fhir/StructureDefinition/cqf-library"

# App package tag — Android/cdss shell sync pulls content with:
#   ResourceType?_tag=https://smartregister.org/app-id|{app_id}
# Set by --app-id, tricc.yaml outputs.opensrp.app_id, OPENSRP_APP_ID or FHIR_APP_ID, in that
# order; ``cdss`` with a warning otherwise (feature/20261216-opensrp-app-id.md).
APP_ID_TAG_SYSTEM = "https://smartregister.org/app-id"
DEFAULT_OPENSRP_APP_ID = "cdss"
APP_ID_ENV_VARS = ("OPENSRP_APP_ID", "FHIR_APP_ID")
APP_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]+$")


#: one ``app_id`` text: an id or a comma-separated list of ids
APP_ID_TEXT_PATTERN = r"^[A-Za-z0-9._-]+( *, *[A-Za-z0-9._-]+)*$"
AppIdText = Annotated[str, StringConstraints(pattern=APP_ID_TEXT_PATTERN)]


class OpenSRPOptions(OutputOptions):
    """``tricc.yaml`` ``outputs.opensrp`` (feature/20261216-opensrp-app-id.md); its JSON Schema is the
    statement's ``options.schema`` (feature/20261226-statements-from-code.md §1)."""

    app_id: Union[AppIdText, Annotated[List[AppIdText], Field(min_length=1)]] = Field(
        DEFAULT_OPENSRP_APP_ID,
        description="The app id(s) the bundles are tagged for: one id, a comma-separated list, or a list (letters, "
                    "digits, '.', '_', '-').",
    )


def parse_app_ids(value: Any, where: str) -> List[str]:
    """Read app ids from a string (comma-separated) or a list, in order, without duplicates.

    Args:
        value: ``"bkm"``, ``"bkm,cdss"``, ``["bkm", "cdss"]`` or ``None``.
        where: Where the value comes from, for the error message.

    Returns:
        The ids; ``[]`` when ``value`` is empty.

    Raises:
        TriccOutputSettingError: ``E_OPENSRP_APP_ID`` when an id is not a ``[A-Za-z0-9._-]+`` token.
    """
    if value is None:
        return []
    items = value if isinstance(value, (list, tuple)) else [value]
    ids: List[str] = []
    for item in items:
        if not isinstance(item, (str, int)) or isinstance(item, bool):
            raise TriccOutputSettingError(
                f"E_OPENSRP_APP_ID: {where} must be a text or a list of texts, got {item!r}"
            )
        for part in str(item).split(","):
            app_id = part.strip()
            if not app_id:
                continue
            if not APP_ID_PATTERN.match(app_id):
                raise TriccOutputSettingError(
                    f"E_OPENSRP_APP_ID: {where} {app_id!r} is not a valid app id (letters, digits, '.', '_', '-')"
                )
            if app_id not in ids:
                ids.append(app_id)
    return ids


def resolve_app_ids(project: Any) -> Tuple[List[str], Optional[str]]:
    """The app ids an OpenSRP package is tagged for, and where they come from.

    ``project.outputs["opensrp"]["app_id"]`` (``tricc.yaml``, replaced by ``--app-id``) wins over
    the ``OPENSRP_APP_ID`` / ``FHIR_APP_ID`` environment variables. Checked here, when the strategy
    is created: the project model does not know the output settings.

    Args:
        project: The TriccIntervention being exported.

    Returns:
        ``(ids, source)``; ``([DEFAULT_OPENSRP_APP_ID], None)`` when nothing is set.

    Raises:
        TriccOutputSettingError: ``E_OPENSRP_APP_ID`` for an invalid id.
    """
    outputs = getattr(project, "outputs", None)
    opensrp = outputs.get("opensrp") if isinstance(outputs, dict) else None
    try:  # read through the options model, whose schema the statement publishes
        options = OpenSRPOptions.read(opensrp if isinstance(opensrp, dict) else None)
    except ValidationError:
        raw = opensrp.get("app_id") if isinstance(opensrp, dict) else None
        parse_app_ids(raw, "outputs.opensrp.app_id")  # raises with the offending id
        raise TriccOutputSettingError(f"E_OPENSRP_APP_ID: outputs.opensrp.app_id {raw!r} is not a valid app id")
    configured = options.app_id if "app_id" in options.model_fields_set else None
    ids = parse_app_ids(configured, "outputs.opensrp.app_id")
    if ids:
        return ids, "outputs.opensrp.app_id"
    for var in APP_ID_ENV_VARS:
        ids = parse_app_ids(os.environ.get(var), var)
        if ids:
            return ids, var
    return [DEFAULT_OPENSRP_APP_ID], None


# Questionnaire.item types that hold no answer. A tree built only from these renders
# nothing, so it does not make a questionnaire worth emitting.
STRUCTURAL_ITEM_TYPES = frozenset({"group", "display"})

# A PlanDefinition condition names a Helper define: no CQL in the JSON, and $apply resolves it in the
# primary library (PD.library[0], the Helper) instead of compiling an inline expression against every
# library (fix/20261208-pd-condition-identifier.md)
CQL_IDENTIFIER_LANGUAGE = "text/cql-identifier"
# PlanDefinition.subjectCodeableConcept coding system: the FHIR resource types
RESOURCE_TYPES_SYSTEM = "http://hl7.org/fhir/resource-types"
# Helper define holding the intervention's on: demand start condition
AVAILABLE_CARE_DEFINE = "available-care"
# Helper define "no End of the visit skips <process>", the applicability of its action
# (feature/20261210-fhir-session-cql-and-intervention-skip.md)
NOT_SKIPPED_DEFINE = "not-skipped-{process}"


@register_output_strategy("OpenSRPStrategy")
class OpenSRPStrategy(FHIRStrategy):
    """openSRP / fhircore output strategy.

    Inherits all standard FHIR SDC generation from ``FHIRStrategy`` and adds
    openSRP-specific resources: PlanDefinition (Questionnaire launch for Start
    care), optional Task StructureMaps for **planning / not-due-now**, and
    Composition.

    Artifact mode is **JSON only** (no FSH dual-write).

    Start care uses ``definitionCanonical`` → Questionnaire. Task-wrapped
    Questionnaires are only for the upcoming planning feature when the form is
    not due now.

    Attributes:
        plan_definitions: Dict with a single ``"intervention"`` key → the Intervention
            PlanDefinition resource dict (one action per process, each action also
            carrying the ``available-care`` named-event trigger for Start-care discovery).
        composition: The top-level Composition resource dict (built at export time).
        process_chain: Ordered non-empty process names (graph discovery order).
    """

    capabilities = Capabilities(key="opensrp", description="OpenSRP / FHIR-Core bundles.", options=OpenSRPOptions)

    processes = ["main"]

    def __init__(
        self, project, output_path: str, base_url: str = DEFAULT_BASE_URL, text_format: str = TEXT_FORMAT_MARKDOWN
    ):
        """Initialise the OpenSRPStrategy.

        Args:
            project: The TRICC project object.
            output_path: Directory path for output files.
            base_url: Canonical base URL for FHIR resources.
            text_format: ``"markdown"`` (default) or ``"html"``; see FHIRStrategy.
        """
        super().__init__(project, output_path, base_url, text_format=text_format)
        self.plan_definitions: Dict[str, dict] = {}
        self.activity_definitions: Dict[str, dict] = {}
        self.composition: Optional[dict] = None
        self.process_chain: List[str] = []
        # App ids for meta.tag (content delivery) — not the package Composition identifier.
        self.app_ids, self.app_id_source = resolve_app_ids(project)
        self.app_id: str = self.app_ids[0]

    def _boolean_choice_orientation_extension(self) -> Optional[dict]:
        """Yes/No sit side by side in the openSRP questionnaire UI."""
        return build_choice_orientation_extension("horizontal")

    # ── Lifecycle override ────────────────────────────────────────────────────

    def execute(self):
        """Run the full openSRP export pipeline.

        Calls the parent FHIR pipeline then adds openSRP-specific resources.
        """
        super().execute()

    def _assemble_cql_libraries(self):
        """Add the start condition to the Helper defines before the libraries are written, so the
        Intervention PlanDefinition can name it (fix/20261208-pd-condition-identifier.md)."""
        demand_cql = self._demand_condition()
        if demand_cql:
            self._helper_defines[AVAILABLE_CARE_DEFINE] = demand_cql
        for process, define in self._skippable_processes().items():
            self._helper_defines[define] = not_skipped_condition(process)
        super()._assemble_cql_libraries()

    def _skippable_processes(self) -> Dict[str, str]:
        """{process: Helper define} for every process an End of an earlier process can skip.

        An End holds the order of the process it sends to; the form of a process P is not
        proposed once an End of an earlier process with a value above P was reached
        (feature/20261210-fhir-session-cql-and-intervention-skip.md). A process no End can skip
        gets no condition.
        """
        skippable: Dict[str, str] = {}
        ends = [end for end in self._end_nodes() if end.id is not None]
        for process, q in (self.questionnaires or {}).items():
            if self.is_questionnaire_empty(q):
                # dropped at export: no action to condition
                continue
            rank = self._process_rank(process)
            if any(
                self._process_rank(get_process(end)) < rank < self._end_value(end)
                for end in ends
                if get_process(end) is not None
            ):
                skippable[process] = NOT_SKIPPED_DEFINE.format(process=process)
        return skippable

    def _demand_condition(self) -> Optional[str]:
        """The intervention's ``on: demand`` start condition (CQL), or None."""
        intervention = getattr(self.project, "config", None)
        return intervention.demand_condition() if intervention is not None else None

    def _available_on_demand(self) -> bool:
        """True when the intervention is offered by Start care (``available-care``): it has an
        ``on: demand`` start, or no ``tricc.yaml`` start at all. An intervention started only from
        a task or an event is not."""
        intervention = getattr(self.project, "config", None)
        starts = getattr(intervention, "start", None) if intervention is not None else None
        return not starts or bool(intervention.demand_starts())

    def _helper_library_url(self) -> Optional[str]:
        """Canonical of the Helper library, or None when no CQL library was built."""
        helper = (getattr(self, "libraries", None) or {}).get("Helper")
        if not isinstance(helper, dict) or not helper.get("id"):
            return None
        return helper.get("url") or f"{self.base_url}/Library/{helper['id']}"

    @staticmethod
    def _identifier_condition(define: str) -> List[dict]:
        """An applicability condition naming a define of the PlanDefinition's primary library."""
        return [
            {
                "kind": "applicability",
                "expression": {
                    "language": CQL_IDENTIFIER_LANGUAGE,
                    "expression": define,
                },
            }
        ]

    def export(self, start_pages, version: str = ""):
        """Write all generated resources to the output directory.

        Extends the parent export with PlanDefinition, Task StructureMaps,
        and Composition (JSON only).

        Args:
            start_pages: Dict of start pages from the project.
            version: Build version string.
        """
        form_id = self.resolve_form_id(start_pages)
        base = Path(self.output_path) / form_id
        # the follow-up actions are linked after every intervention is built: same package
        self._package_base = base

        # Drop empty questionnaires before PD / Task / catalog generation
        self._prune_empty_questionnaires()
        # Care process order (FHIRStrategy._sort_questionnaires)
        self.process_chain = list(self.questionnaires.keys())

        # Build openSRP-specific resources before writing.
        # One Intervention PlanDefinition for the whole project (1 process = 1 action =
        # 1 Questionnaire), shared by every process — see
        # feature/careplan-intervention-plandefinition.md.
        if self.process_chain:
            intervention_pd = self.generate_intervention_plandefinition(version)
            self.plan_definitions["intervention"] = intervention_pd
            for process in self.process_chain:
                sm = self.generate_task_structuremap(process, version)
                if sm is not None:
                    # Key by process for stable lookup; id inside JSON remains UUID
                    self.structuremaps[process] = sm
                # Wire planDefinitions + cqlInputResources onto the Questionnaire
                self._wire_questionnaire_extensions(process, intervention_pd, version)

        self.composition = self.generate_composition(version)

        # Tag all clinical resources for shell app-id sync before any write
        self._stamp_package_app_id_tags()

        # Remove stale UUID-named files from prior exports (filename ≠ REST id)
        self._clean_stale_package_files(base)

        # Write standard FHIR resources (questionnaire, library, FML stubs, …)
        super().export(start_pages, version)

        # Write openSRP-specific resources (JSON only — no FSH)
        self._write_plan_definitions(base, version)
        self._write_activity_definitions(base)
        self._write_structure_maps(base)
        self._write_composition(base)
        self._write_image_binaries(base)
        self._write_related_person_contract(base)
        self._copy_push_scripts(base)

        logger.info(
            "OpenSRPStrategy: exported openSRP package to %s (app_id tag=%s)",
            base,
            ",".join(self.app_ids),
        )

    def validate(self):
        """Validate the generated openSRP resources (calls parent FHIR validation first).

        Emits warnings (never raises) for detected issues.
        """
        super().validate()
        for process, q in (self.questionnaires or {}).items():
            if self.is_questionnaire_empty(q):
                logger.warning(
                    "OpenSRPStrategy: empty Questionnaire still present for process '%s'",
                    process,
                )
        # Intervention PD: one wrapper action carrying available-care once, nested with
        # one child action per process — each child must launch its Questionnaire and
        # carry its own process trigger + the tricc-process/tricc-process-order extensions.
        intervention_pd = self.plan_definitions.get("intervention")
        if intervention_pd is not None:
            top_actions = intervention_pd.get("action") or []
            if not top_actions:
                logger.warning("Intervention PlanDefinition has no actions")
            wrapper = top_actions[0] if top_actions else {}
            wrapper_trigger_names = [
                t.get("name")
                for t in wrapper.get("trigger", [])
                if t.get("type") == "named-event"
            ]
            if AVAILABLE_CARE_NAMED_EVENT not in wrapper_trigger_names and self._available_on_demand():
                logger.warning(
                    "Intervention PlanDefinition wrapper action missing named-event "
                    f"'{AVAILABLE_CARE_NAMED_EVENT}'"
                )
            child_actions = wrapper.get("action") or []
            if not child_actions:
                logger.warning("Intervention PlanDefinition wrapper action has no child actions")
            for action in child_actions:
                process = action.get("id") or "?"
                def_can = action.get("definitionCanonical") or ""
                is_follow_up = bool(action.get("relatedAction"))
                if is_follow_up:
                    if "ActivityDefinition/" not in def_can:
                        logger.warning(
                            "Intervention PlanDefinition follow-up action '%s' "
                            "definitionCanonical should reference an ActivityDefinition (got %r)",
                            process,
                            def_can,
                        )
                    continue
                # Start care / openSRP: launch Questionnaire directly
                if "Questionnaire/" not in def_can:
                    logger.warning(
                        "Intervention PlanDefinition action '%s' definitionCanonical "
                        "should reference a Questionnaire (got %r)",
                        process,
                        def_can,
                    )
                if def_can.startswith("#") or "ActivityDefinition" in def_can:
                    logger.warning(
                        "Intervention PlanDefinition action '%s' still uses Task "
                        "ActivityDefinition; prefer Questionnaire canonical",
                        process,
                    )
                trigger_names = [
                    t.get("name")
                    for t in action.get("trigger", [])
                    if t.get("type") == "named-event"
                ]
                if not trigger_names:
                    logger.warning(
                        "Intervention PlanDefinition action '%s' missing its process "
                        "named-event trigger",
                        process,
                    )
                extension_urls = [e.get("url") for e in action.get("extension", [])]
                if not extension_urls or not any(
                    url and url.endswith("tricc-process-order") for url in extension_urls
                ):
                    logger.warning(
                        "Intervention PlanDefinition action '%s' missing "
                        "tricc-process-order extension",
                        process,
                    )

        if self.composition is None:
            logger.warning("Composition resource was not generated")
        logger.info("OpenSRPStrategy: openSRP validation complete")

    # ── openSRP resource generators ───────────────────────────────────────────

    @staticmethod
    def is_questionnaire_empty(q: Optional[dict]) -> bool:
        """Return True when the questionnaire holds no answerable item at any depth.

        ``group`` and ``display`` items are structural — they carry no answer — so a tree
        built only from them has nothing to render. A single childless ``group`` also
        violates FHIR invariant ``que-1`` ("Group items must have nested items"), so such
        a questionnaire must never be emitted. See
        ``fix/20260909-opensrp-empty-main-questionnaire-dangling-library.md``.

        Args:
            q: Questionnaire resource dict, or None.

        Returns:
            True if missing / itemless / structural-only; False as soon as one item of an
            answerable type is found anywhere in the tree.
        """
        if not isinstance(q, dict):
            return True

        def has_answerable(items) -> bool:
            for item in items or []:
                if not isinstance(item, dict):
                    continue
                if item.get("type") not in STRUCTURAL_ITEM_TYPES:
                    return True
                if has_answerable(item.get("item")):
                    return True
            return False

        return not has_answerable(q.get("item"))

    def _prune_empty_questionnaires(self) -> None:
        """Drop questionnaires with no answerable item, plus their per-process assets."""
        empty_processes = [
            process
            for process, q in list(self.questionnaires.items())
            if self.is_questionnaire_empty(q)
        ]
        for process in empty_processes:
            logger.warning(
                "OpenSRPStrategy: dropping Questionnaire for process '%s' "
                "(no answerable item — only groups/displays or item: [])",
                process,
            )
            del self.questionnaires[process]
            # Drop process-scoped CQL / libraries if present (keys may be segment names)
            self.cql_defines.pop(process, None)
            self.cql_libraries.pop(process, None)
            self.libraries.pop(process, None)
            self.extraction_maps.pop(process, None)
            self.extraction_rules.pop(process, None)
            self.fml_mappings.pop(process, None)
            # StructureMaps keyed by process id if any
            for sm_id in list(self.structuremaps.keys()):
                if process in sm_id:
                    del self.structuremaps[sm_id]

    def _next_process(self, process: str) -> Optional[str]:
        """Return the next non-empty process in graph discovery order, if any.

        Args:
            process: Current process name.

        Returns:
            Next process name or None when this is the last in the chain.
        """
        chain = self.process_chain or list(self.questionnaires.keys())
        try:
            idx = chain.index(process)
        except ValueError:
            return None
        if idx + 1 < len(chain):
            return chain[idx + 1]
        return None

    def _questionnaire_ref(self, process: str) -> tuple[str, str]:
        """Return (questionnaire_id, questionnaire_canonical_url) for a process.

        Args:
            process: Process name key in ``self.questionnaires``.

        Returns:
            Tuple of id and absolute Questionnaire URL.
        """
        q = (self.questionnaires or {}).get(process) or {}
        form_key = getattr(self, "_form_id", None) or self.fhir_form_id
        q_id = q.get("id") or fhir_resource_id(form_key, "Questionnaire", process)
        q_url = q.get("url") or f"{self.base_url}/Questionnaire/{q_id}"
        # Prefer base_url canonical when export used a placeholder example.com URL
        if "example.com" in q_url or not q_url.startswith("http"):
            q_url = f"{self.base_url}/Questionnaire/{q_id}"
        return q_id, q_url

    def _process_library_url(self, process: str) -> Optional[str]:
        """Return the canonical Library URL for a process, or None when none exists.

        Deliberately has **no** uuid5 fallback: the per-process CQL Library is only
        generated when the process has calculates, and a computed id for a Library that
        was never generated is exactly the dangling reference this guards against — it is
        absent from disk, from ``Composition``, and from anything ``push-to-fhir.sh``
        uploads. See ``fix/20260909-opensrp-empty-main-questionnaire-dangling-library.md``.

        Args:
            process: Process name from the graph.

        Returns:
            Absolute Library URL, or None when this process has no generated Library.
        """
        libs = getattr(self, "libraries", None) or {}
        lib = libs.get(process) or libs.get(to_fhir_id(process))
        if not isinstance(lib, dict) or not lib.get("id"):
            return None
        # The Library's own canonical (ends in its CQL name), never rebuilt from the id:
        # CQL engines resolve the library from the last URL segment.
        return lib.get("url") or f"{self.base_url}/Library/{lib['id']}"

    def _process_resource_ids(self, process: str) -> dict:
        """Return UUID FHIR ids for a process's openSRP resources (stable uuid5).

        Args:
            process: Process name from the graph.

        Returns:
            Dict with keys pd_id, ad_id, sm_id, lib_id, logical names (all REST ids are UUIDs).
        """
        form_key = getattr(self, "_form_id", None) or self.fhir_form_id
        proc = to_fhir_id(process)
        return {
            "pd_id": fhir_resource_id(form_key, "PlanDefinition", process),
            "ad_id": fhir_resource_id(form_key, "ActivityDefinition", process, "task"),
            "sm_id": fhir_resource_id(form_key, "StructureMap", process, "task"),
            "lib_id": fhir_resource_id(form_key, "Library", process),
            "pd_name": to_fhir_id(self.fhir_form_id, proc, "PD"),
            "ad_name": to_fhir_id(self.fhir_form_id, proc, "task-activity"),
            "sm_name": to_fhir_id(self.fhir_form_id, proc, "task"),
            "lib_name": to_fhir_id(self.fhir_form_id, proc),
        }

    def _intervention_resource_ids(self) -> dict:
        """Return stable ids/names for the single project-wide Intervention PlanDefinition.

        Returns:
            Dict with keys ``pd_id`` (UUID) and ``pd_name`` (human-readable).
        """
        form_key = getattr(self, "_form_id", None) or self.fhir_form_id
        return {
            "pd_id": fhir_resource_id(form_key, "PlanDefinition", "intervention"),
            "pd_name": to_fhir_id(self.fhir_form_id, "intervention", "PD"),
        }

    def _process_order(self, process: str, assigned: Optional[Dict[str, int]] = None) -> int:
        """Return the canonical order value for *process* (100, 200, 300… by PROCESSES rank).

        Process names not in the canonical ``PROCESSES`` list get the next free slot
        after the highest known order, assigned in discovery order. The cache is the
        strategy's own (``_process_rank``), so the PlanDefinition, the End values and the
        gates give a process the same order.

        Args:
            process: Process name.
            assigned: Unused, kept for callers passing their own cache.

        Returns:
            Integer order value.
        """
        return self._process_rank(process)

    def generate_intervention_plandefinition(self, version: str) -> dict:
        """Build the single Intervention PlanDefinition for this project.

        Today one project is one Intervention (see
        ``feature/careplan-intervention-plandefinition.md``): one wrapper action
        carrying the ``available-care`` named-event **once** (not repeated on every
        child — see ``feature/20260812-intervention-order-and-dedup.md``), nested with
        one child ``action`` per non-empty process, in graph discovery order, each
        ``definitionCanonical`` → that process's Questionnaire
        (**1 process = 1 action = 1 Questionnaire**).

        Each child action keeps its own process-name named-event trigger (for possible
        direct per-process invocation) and carries two new extensions: ``tricc-process``
        (the process name) and ``tricc-process-order`` (the canonical cpg-common-process
        order, 10/20/30…) — the latter lets the openSRP client compare "which unlocked
        action is earliest" across several selected Interventions/PlanDefinitions.

        This is deliberately same-resource nesting (``action.action``), not a second
        linked PlanDefinition: fhircore's ``NamedEventInterventionService`` still
        evaluates each same-resource child action's own applicability individually,
        unlike the old wrapping catalog PD (removed 2026-08-12) whose cross-resource
        ``definitionCanonical`` link caused every child to be resolved unconditionally.

        No applicability/eligibility ``condition`` is emitted unless the project
        was built from ``tricc.yaml`` with an intervention ``start.condition``
        (``on: demand``). See ``feature/20260915-intervention-start.md``. The condition is
        the Helper define ``available-care``, named with ``text/cql-identifier``; the Helper is
        the first (primary) library. An intervention without an ``on: demand`` start gets no
        ``available-care`` trigger (fix/20261208-pd-condition-identifier.md).

        Args:
            version: Build version string.

        Returns:
            PlanDefinition resource dict.
        """
        ids = self._intervention_resource_ids()
        pd_id = ids["pd_id"]
        form_label = getattr(self, "_form_id", None) or self.fhir_form_id

        child_actions: List[dict] = []
        lib_urls: List[str] = []
        # the Helper first: the primary library, where the conditions' identifiers resolve
        helper_url = self._helper_library_url()
        if helper_url:
            lib_urls.append(helper_url)
        skippable = self._skippable_processes()
        for process in self.process_chain:
            lib_url = self._process_library_url(process)
            if lib_url and lib_url not in lib_urls:
                lib_urls.append(lib_url)

            q_id, q_url = self._questionnaire_ref(process)
            # Determine trigger code (use process name if it's a known cpg-common-process)
            trigger_code = process if process in PROCESSES else process or "registration"
            process_title = process.replace("-", " ").replace("_", " ").title()
            q = self.questionnaires.get(process) if getattr(self, "questionnaires", None) else None
            q_title = q.get("title") or q.get("name") if isinstance(q, dict) else None
            action_title = q_title or f"Launch {process_title}"

            child_actions.append({
                "id": fhir_resource_id(form_label, "action", process),
                "title": action_title,
                "description": f"Intervention / process: {process}",
                "trigger": [
                    {
                        "type": "named-event",
                        "name": trigger_code,
                    },
                ],
                "extension": [
                    {
                        "url": f"{self.base_url}/StructureDefinition/tricc-process",
                        "valueString": process,
                    },
                    {
                        "url": f"{self.base_url}/StructureDefinition/tricc-process-order",
                        "valueInteger": self._process_order(process),
                    },
                ],
                # openSRP APPLY_NAMED_EVENT → launch Questionnaire by canonical id
                "definitionCanonical": q_url,
            })
            skip_define = skippable.get(process)
            if skip_define and helper_url:
                # not proposed once an End of an earlier form skips this process
                child_actions[-1]["condition"] = self._identifier_condition(skip_define)

        # Wrapper action: carries the available-care named-event once, at "PD level" —
        # fhircore discovers this PlanDefinition via this single trigger, then evaluates
        # each nested child action's own applicability individually. An intervention started
        # only from a task or an event is not offered by Start care: no trigger.
        wrapper_action = {
            "id": "available-care",
            "title": f"{form_label} – Available care",
            "action": child_actions,
        }
        if self._available_on_demand():
            wrapper_action["trigger"] = [
                {
                    "type": "named-event",
                    "name": AVAILABLE_CARE_NAMED_EVENT,
                },
            ]
        demand_cql = self._demand_condition()
        if demand_cql and helper_url:
            wrapper_action["condition"] = self._identifier_condition(AVAILABLE_CARE_DEFINE)
        elif demand_cql:
            # no CQL library was built for this form: nowhere to put the define
            logger.warning(
                "W_PD_CONDITION_INLINE: %s has no Helper library; its start condition stays inline CQL: %s",
                form_label,
                demand_cql,
            )
            wrapper_action["condition"] = [
                {
                    "kind": "applicability",
                    "expression": {"language": "text/cql", "expression": demand_cql},
                }
            ]
        intervention = getattr(self.project, "config", None)
        pd_title = f"{form_label} – Intervention"
        if intervention is not None and getattr(intervention, "title", None):
            pd_title = intervention.title

        return {
            "resourceType": "PlanDefinition",
            "id": pd_id,
            "meta": {"profile": [OPENSRP_PLANDEFINITION_PROFILE]},
            "url": f"{self.base_url}/PlanDefinition/{pd_id}",
            "name": ids["pd_name"],
            "title": pd_title,
            "version": version or "1.0.0",
            # active: Android named-event discovery loads local PDs after tag-sync
            "status": "active",
            "experimental": False,
            "type": {
                "coding": [
                    {
                        "system": "http://terminology.hl7.org/CodeSystem/plan-definition-type",
                        "code": "clinical-protocol",
                    }
                ]
            },
            # what the intervention is about: a client lists it only for that subject
            # (feature/20261208-intervention-subject.md)
            "subjectCodeableConcept": {
                "coding": [{"system": RESOURCE_TYPES_SYSTEM, "code": self.intervention_subject()}]
            },
            "library": lib_urls,
            "action": [wrapper_action],
        }

    def link_follow_up(self, child_strategy, start) -> None:
        """Attach a follow-up action + ActivityDefinition to this parent PlanDefinition (the rule
        of an ``on: event`` start, or of an ``on: task`` start with a source)."""
        window = start.window_or_default()
        self._add_task_action(
            child_strategy,
            due=start.due or 0,
            window=window,
            condition=start.condition,
            key="",
        )

    def link_create_tasks(self, built: Dict[str, object], config) -> None:
        """One Task action per intervention the Create task nodes of this form target
        (feature/20261208-create-task-fhir.md).

        Raises:
            ValueError: ``E_CREATE_TASK_INTERVENTION``, a target that is not a built intervention.
        """
        source = getattr(getattr(self, "project", None), "config", None)
        source_id = getattr(source, "id", None)
        for target, nodes in sorted(getattr(self, "create_tasks", {}).items()):
            child = built.get(target)
            target_config = next((i for i in config.interventions if i.id == target), None)
            if child is None or target_config is None:
                raise ValueError(
                    f"E_CREATE_TASK_INTERVENTION: intervention {source_id!r}: create_task targets "
                    f"{target!r}, which is not a built intervention"
                )
            if any(s.on == "event" and s.intervention == source_id for s in target_config.start):
                logger.warning(
                    "W_CREATE_TASK_ALSO_STATIC: %s raises a task for %s, which also starts on an event of "
                    "%s: both are built",
                    source_id,
                    target,
                    source_id,
                )
            task_start = target_config.task_start()
            window = task_start.window_or_default() if task_start else None
            delays = sorted({getattr(n, "delay", 0) or 0 for n in nodes})
            if len(delays) > 1:
                logger.warning(
                    "W_CREATE_TASK_DELAYS: %s raises %s with several delays %s: the shortest is used",
                    source_id,
                    target,
                    delays,
                )
            self._add_task_action(
                child,
                due=delays[0],
                window=window,
                condition=self.create_task_define(target),
                key="create-task",
                identifier=True,
            )

    def _add_task_action(
        self, child_strategy, due: int, window, condition: Optional[str], key: str, identifier: bool = False
    ) -> None:
        """A PlanDefinition action raising the Task of ``child_strategy``'s intervention.

        The action runs after this form (``relatedAction`` ``after-end``, offset ``due``), under
        ``condition`` (a Helper define when ``identifier``, else CQL), visible for ``window``; its ActivityDefinition (``kind: Task``) names
        the child Intervention PlanDefinition (``instantiatesCanonical``) and opens its first
        Questionnaire (``focus``). ``key`` tells a Create task action from the rule's, so both
        can exist for one child.
        """
        child_intervention = getattr(getattr(child_strategy, "project", None), "config", None)
        child_id = getattr(child_intervention, "id", None)
        if not child_id:
            raise ValueError("follow-up intervention is missing an id")
        pd = self.plan_definitions.get("intervention")
        if not pd:
            logger.warning("No Intervention PlanDefinition to attach follow-up %s", child_id)
            return
        wrapper = (pd.get("action") or [{}])[0]
        process_actions = wrapper.get("action") or []
        parent_action_id = process_actions[-1]["id"] if process_actions else "available-care"
        parent_form = getattr(self, "_form_id", None) or self.fhir_form_id
        id_parts = (child_id, key) if key else (child_id,)
        ad_id = fhir_resource_id(parent_form, "ActivityDefinition", *id_parts, "task")
        q_id, q_url = self._first_questionnaire_ref(child_strategy)
        child_pd = (getattr(child_strategy, "plan_definitions", None) or {}).get("intervention") or {}
        window = window or type(self)._default_window()
        follow_action = {
            "id": fhir_resource_id(parent_form, "action", *id_parts),
            "title": getattr(child_intervention, "title", None) or child_id,
            "relatedAction": [
                {
                    "actionId": parent_action_id,
                    "relationship": "after-end",
                    "offsetDuration": to_fhir_duration(due),
                }
            ],
            "timingTiming": {
                "repeat": {
                    "boundsDuration": to_fhir_duration(due + window.after),
                }
            },
            "definitionCanonical": f"{self.base_url}/ActivityDefinition/{ad_id}",
        }
        if window.before:
            follow_action["extension"] = [
                {
                    "url": f"{self.base_url}/StructureDefinition/tricc-window-before",
                    "valueDuration": to_fhir_duration(window.before),
                }
            ]
        if condition and identifier:
            follow_action["condition"] = self._identifier_condition(condition)
        elif condition:
            # the rule of an on: event start, read from tricc.yaml after this Helper was written
            logger.warning(
                "W_PD_CONDITION_INLINE: the follow-up of %s keeps its condition as inline CQL: %s",
                child_id,
                condition,
            )
            follow_action["condition"] = [
                {
                    "kind": "applicability",
                    "expression": {
                        "language": "text/cql",
                        "expression": condition,
                    },
                }
            ]
        process_actions.append(follow_action)
        wrapper["action"] = process_actions
        dynamic_values = []
        if child_pd.get("url"):
            dynamic_values.append(
                {
                    "path": "instantiatesCanonical",
                    "expression": {
                        "language": "text/fhirpath",
                        "expression": f"'{child_pd['url']}'",
                    },
                }
            )
        dynamic_values += [
            {
                "path": "focus",
                "expression": {
                    "language": "text/fhirpath",
                    "expression": f"'{q_url}'",
                },
            },
            {
                "path": "reasonReference",
                "expression": {
                    "language": "text/fhirpath",
                    "expression": "%questionnaire-response",
                },
            },
        ]
        ad = {
            "resourceType": "ActivityDefinition",
            "id": ad_id,
            "url": f"{self.base_url}/ActivityDefinition/{ad_id}",
            "name": to_fhir_id(self.fhir_form_id, *id_parts, "task-activity"),
            "title": getattr(child_intervention, "title", None) or child_id,
            "status": "active",
            "kind": "Task",
            "code": {"text": child_id},
            "dynamicValue": dynamic_values,
        }
        # built after the package was stamped: tag it, or the app-id sync misses it
        self.stamp_app_id_tag(ad)
        self.activity_definitions["-".join(id_parts)] = ad
        self._rewrite_follow_up_artifacts()

    @staticmethod
    def _default_window():
        from tricc_oo.models.project_config import TriccStartWindow

        return TriccStartWindow()

    def _first_questionnaire_ref(self, child_strategy) -> tuple:
        questionnaires = getattr(child_strategy, "questionnaires", None) or {}
        for process in getattr(child_strategy, "process_chain", None) or list(questionnaires):
            q = questionnaires.get(process) or {}
            q_id = q.get("id")
            if q_id:
                q_url = q.get("url") or f"{self.base_url}/Questionnaire/{q_id}"
                return q_id, q_url
        child_form = getattr(child_strategy, "_form_id", None) or getattr(child_strategy, "fhir_form_id", "form")
        q_id = fhir_resource_id(child_form, "Questionnaire", "main")
        return q_id, f"{self.base_url}/Questionnaire/{q_id}"

    def _rewrite_follow_up_artifacts(self) -> None:
        # into the package, next to the PlanDefinition it rewrites (it went one folder up: the
        # package kept the PlanDefinition without its follow-up actions)
        base = getattr(self, "_package_base", None) or Path(self.output_path)
        self._write_plan_definitions(base, "")
        self._write_activity_definitions(base)
        if self.composition is not None:
            ad_entries = [
                {"reference": f"ActivityDefinition/{ad['id']}"}
                for ad in self.activity_definitions.values()
                if isinstance(ad, dict) and ad.get("id")
            ]
            if ad_entries:
                sections = self.composition.setdefault("section", [])
                existing = next((s for s in sections if s.get("title") == "ActivityDefinitions"), None)
                if existing is None:
                    sections.append(
                        {
                            "title": "ActivityDefinitions",
                            "code": {
                                "coding": [
                                    {
                                        "system": "http://hl7.org/fhir/resource-types",
                                        "code": "ActivityDefinition",
                                    }
                                ]
                            },
                            "entry": ad_entries,
                        }
                    )
                else:
                    existing["entry"] = ad_entries
                self._write_composition(base)

    def generate_task_structuremap(self, process: str, version: str) -> Optional[dict]:
        """Build a StructureMap that creates Tasks wrapping Questionnaires.

        **Planning / not-due-now only (upcoming feature).** Start care does **not**
        use these maps: openSRP launches Questionnaire via PD
        ``definitionCanonical`` when the form is due now.

        When planning is implemented, Task + ``reasonReference`` → Questionnaire
        is used to schedule work that is **not due now** (task register / worklist).
        Optional multi-process chaining (``extractNextTaskOnDone``) may still apply
        after a form is completed.

        * **This process Task**: ``reasonReference`` → this process Questionnaire.
        * **Next process Task** (when this questionnaire is done): if a successor
          process exists in graph order, emit a second Task with
          ``reasonReference`` → next Questionnaire.

        Args:
            process: Current process name.
            version: Build version string.

        Returns:
            StructureMap resource dict, or None if no questionnaire for process.
        """
        if process not in (self.questionnaires or {}):
            return None

        ids = self._process_resource_ids(process)
        sm_id = ids["sm_id"]
        # Reference the shared Intervention PD (not a per-process leaf PD — see
        # feature/careplan-intervention-plandefinition.md); fall back to the uuid5
        # leaf id only if the Intervention PD hasn't been built yet (unit tests).
        intervention_pd = next(iter(self.plan_definitions.values()), None)
        pd_id = intervention_pd["id"] if intervention_pd else ids["pd_id"]
        q_id, q_url = self._questionnaire_ref(process)
        process_title = process.replace("-", " ").replace("_", " ").title()

        next_process = self._next_process(process)
        next_q_id = next_q_url = None
        if next_process:
            next_q_id, next_q_url = self._questionnaire_ref(next_process)

        # FML for planning (not due now). Not wired as Start-care definitionCanonical.
        fml_lines = [
            f"map \"{self.base_url}/StructureMap/{sm_id}\" = '{sm_id}'",
            "",
            'uses "http://hl7.org/fhir/StructureDefinition/Parameters" as source',
            'uses "http://hl7.org/fhir/StructureDefinition/Task" as target',
            "",
            f"// Planning only (not due now): Task.reasonReference → Questionnaire/{q_id}",
            "group extractThisTask(source src : Parameters, target task : Task) {",
            "  src -> task.status = 'ready',",
            "         task.intent = 'plan',",
            f"         task.description = 'Complete {process_title}',",
            f"         task.reasonReference = create('Reference') as ref,",
            f"           ref.reference = 'Questionnaire/{q_id}',",
            f"           ref.display = '{q_url}' \"r_this_task\";",
            "}",
        ]
        if next_process and next_q_id:
            next_title = next_process.replace("-", " ").replace("_", " ").title()
            fml_lines += [
                "",
                f"// On questionnaire done → next process '{next_process}' Task",
                "group extractNextTaskOnDone(source src : Parameters, target task : Task) {",
                "  src -> task.status = 'ready',",
                "         task.intent = 'plan',",
                f"         task.description = 'Complete {next_title} (after {process})',",
                f"         task.reasonReference = create('Reference') as ref,",
                f"           ref.reference = 'Questionnaire/{next_q_id}',",
                f"           ref.display = '{next_q_url}' \"r_next_task\";",
                "}",
            ]

        fml_text = "\n".join(fml_lines) + "\n"

        structuremap: dict = {
            "resourceType": "StructureMap",
            "id": sm_id,
            "url": f"{self.base_url}/StructureMap/{sm_id}",
            "name": ids["sm_name"].replace("-", "_"),
            "title": f"Task map for {process}",
            "version": version or "1.0.0",
            "status": "draft",
            "description": (
                f"Planning / not-due-now: Task.reasonReference → Questionnaire/{q_id}. "
                "Not used for Start care (due now launches Questionnaire directly). "
                + (
                    f"When done, may create Task for next process '{next_process}' "
                    f"(Questionnaire/{next_q_id})."
                    if next_process
                    else "No successor process in graph order."
                )
            ),
            "structure": [
                {
                    "url": "http://hl7.org/fhir/StructureDefinition/Parameters",
                    "mode": "source",
                },
                {
                    "url": "http://hl7.org/fhir/StructureDefinition/Task",
                    "mode": "target",
                },
            ],
            # Machine-readable chain metadata for tooling / tests
            "extension": [
                {
                    "url": f"{self.base_url}/StructureDefinition/tricc-task-questionnaire",
                    "valueReference": {"reference": f"Questionnaire/{q_id}"},
                },
                {
                    "url": f"{self.base_url}/StructureDefinition/tricc-task-plandefinition",
                    "valueReference": {"reference": f"PlanDefinition/{pd_id}"},
                },
            ],
            "group": [
                {
                    "name": "extractThisTask",
                    "typeMode": "none",
                    "input": [
                        {"name": "src", "type": "Parameters", "mode": "source"},
                        {"name": "task", "type": "Task", "mode": "target"},
                    ],
                    "rule": [
                        {
                            "name": "setReasonReference",
                            "source": [{"context": "src"}],
                            "target": [
                                {
                                    "context": "task",
                                    "contextType": "variable",
                                    "element": "reasonReference",
                                    "transform": "copy",
                                    "parameter": [
                                        {
                                            "valueId": f"Questionnaire/{q_id}",
                                        }
                                    ],
                                }
                            ],
                        }
                    ],
                }
            ],
            "text": {
                "status": "generated",
                "div": (
                    f'<div xmlns="http://www.w3.org/1999/xhtml">'
                    f"<pre>{_xml_escape(fml_text)}</pre></div>"
                ),
            },
        }

        if next_process and next_q_id:
            structuremap["extension"].append(
                {
                    "url": f"{self.base_url}/StructureDefinition/tricc-next-task-questionnaire",
                    "valueReference": {"reference": f"Questionnaire/{next_q_id}"},
                }
            )
            structuremap["extension"].append(
                {
                    "url": f"{self.base_url}/StructureDefinition/tricc-next-process",
                    "valueString": next_process,
                }
            )
            structuremap["group"].append(
                {
                    "name": "extractNextTaskOnDone",
                    "typeMode": "none",
                    "documentation": (
                        f"Run when Questionnaire/{q_id} is completed; "
                        f"creates Task for Questionnaire/{next_q_id}."
                    ),
                    "input": [
                        {"name": "src", "type": "Parameters", "mode": "source"},
                        {"name": "task", "type": "Task", "mode": "target"},
                    ],
                    "rule": [
                        {
                            "name": "setNextReasonReference",
                            "source": [{"context": "src"}],
                            "target": [
                                {
                                    "context": "task",
                                    "contextType": "variable",
                                    "element": "reasonReference",
                                    "transform": "copy",
                                    "parameter": [
                                        {
                                            "valueId": f"Questionnaire/{next_q_id}",
                                        }
                                    ],
                                }
                            ],
                        }
                    ],
                }
            )

        # Keep FML text available for writers / debug (non-FHIR key stripped on write if needed)
        structuremap["_fml"] = fml_text
        return structuremap

    def generate_composition(self, version: str) -> dict:
        """Build the top-level Composition resource (fhircore config manifest).

        The Composition references all generated resources as required by the
        fhircore configuration model.

        Args:
            version: Build version string.

        Returns:
            Composition resource dict.
        """
        form_label = getattr(self, "_form_id", None) or self.fhir_form_id
        form_key = getattr(self, "_form_id", None) or self.fhir_form_id
        comp_id = fhir_resource_id(form_key, "Composition", "package")
        sections = []

        # Questionnaires section
        q_entries = [
            {"reference": f"Questionnaire/{q['id']}"}
            for q in (self.questionnaires or {}).values()
        ]
        if q_entries:
            sections.append({
                "title": "Questionnaires",
                "code": {
                    "coding": [{"system": "http://hl7.org/fhir/resource-types", "code": "Questionnaire"}]
                },
                "entry": q_entries,
            })

        # PlanDefinitions section (single Intervention PD)
        pd_entries = [
            {"reference": f"PlanDefinition/{pd['id']}"}
            for pd in self.plan_definitions.values()
        ]
        if pd_entries:
            sections.append({
                "title": "PlanDefinitions",
                "code": {
                    "coding": [{"system": "http://hl7.org/fhir/resource-types", "code": "PlanDefinition"}]
                },
                "entry": pd_entries,
            })

        # Libraries section (use actual Library resource ids / UUIDs)
        lib_entries = []
        for lib in (self.libraries or {}).values():
            if isinstance(lib, dict) and lib.get("id"):
                lib_entries.append({"reference": f"Library/{lib['id']}"})
        if not lib_entries:
            # Fallback when libraries not yet assembled (unit tests)
            helper_id = fhir_resource_id(form_key, "Library", "Helper")
            lib_entries = [{"reference": f"Library/{helper_id}"}] + [
                {
                    "reference": f"Library/{fhir_resource_id(form_key, 'Library', process)}"
                }
                for process in (self.questionnaires or {})
            ]
        if lib_entries:
            sections.append({
                "title": "Libraries",
                "code": {
                    "coding": [{"system": "http://hl7.org/fhir/resource-types", "code": "Library"}]
                },
                "entry": lib_entries,
            })

        # StructureMaps section (extraction first, then optional Task/planning maps)
        sm_entries = [
            {"reference": f"StructureMap/{sm['id']}"}
            for sm in list((self.extraction_maps or {}).values())
            + list((self.structuremaps or {}).values())
            if isinstance(sm, dict) and sm.get("id")
        ]
        if sm_entries:
            sections.append({
                "title": "StructureMaps",
                "code": {
                    "coding": [{"system": "http://hl7.org/fhir/resource-types", "code": "StructureMap"}]
                },
                "entry": sm_entries,
            })

        # ValueSets section
        vs_entries = [
            {"reference": f"ValueSet/{vs_id}"}
            for vs_id in self.valuesets
        ]
        if vs_entries:
            sections.append({
                "title": "ValueSets",
                "code": {
                    "coding": [{"system": "http://hl7.org/fhir/resource-types", "code": "ValueSet"}]
                },
                "entry": vs_entries,
            })

        # Binaries section (images)
        bin_entries = [
            {"reference": f"Binary/{b['id']}"}
            for b in self.binaries
        ]
        if bin_entries:
            sections.append({
                "title": "Binaries",
                "code": {
                    "coding": [{"system": "http://hl7.org/fhir/resource-types", "code": "Binary"}]
                },
                "entry": bin_entries,
            })

        return {
            "resourceType": "Composition",
            "id": comp_id,
            "meta": {"profile": [OPENSRP_COMPOSITION_PROFILE]},
            "url": f"{self.base_url}/Composition/{comp_id}",
            "identifier": {
                "system": self.base_url,
                "value": to_fhir_id(self.fhir_form_id, "composition"),
            },
            "status": "preliminary",
            "type": {
                "coding": [
                    {
                        "system": "http://hl7.org/fhir/ValueSet/doc-typecodes",
                        "code": "57016-8",
                        "display": "Privacy policy acknowledgement Document",
                    }
                ]
            },
            "date": self._today_str(),
            "author": [{"display": "TRICC OpenSRPStrategy"}],
            "title": f"{form_label} Configuration Package",
            "section": sections,
        }

    # ── Questionnaire wiring ──────────────────────────────────────────────────

    def _wire_questionnaire_extensions(self, process: str, pd: dict, version: str):
        """Add cqf-library, cqlInputResources and planDefinitions extensions to a Questionnaire.

        ``cqlInputResources`` is emitted only when this process actually has a generated
        CQL Library — pointing it at a Library that was never generated leaves fhircore
        with an unresolvable reference. ``cqf-library`` follows the same rule and is
        additionally emitted only when an item carries a CQL expression: it is what makes
        fhircore evaluate ``text/cql-identifier`` initialExpressions.

        Args:
            process: The cpg-common-process name.
            pd: The PlanDefinition resource dict for this process.
            version: Build version string.
        """
        q = self.questionnaires.get(process)
        if q is None:
            return

        lib_url = self._process_library_url(process)
        pd_url = f"{self.base_url}/PlanDefinition/{pd['id']}"

        extensions = q.setdefault("extension", [])

        # cqf-library — the canonical fhircore evaluates CQL initialExpressions against
        # cqf-library and targetStructureMap are already set by FHIRStrategy: set, never append.
        # The SDK reads targetStructureMap with singleOrNull, so a second copy reads as none
        # and nothing is extracted (fix/20261209-opensrp-duplicate-questionnaire-extensions.md).
        if lib_url and self._questionnaire_has_cql(q.get("item")):
            self._set_questionnaire_extension(q, {"url": CQF_EXT_LIBRARY, "valueCanonical": lib_url})

        # cqlInputResources — only when the Library exists in this package
        if lib_url:
            extensions.append({
                "url": FHIRCORE_EXT_CQL_INPUT,
                "valueReference": {"reference": lib_url},
            })
        else:
            logger.info(
                "OpenSRPStrategy: no CQL Library for process '%s'; "
                "omitting cqlInputResources on its Questionnaire",
                process,
            )

        # planDefinitions
        extensions.append({
            "url": FHIRCORE_EXT_PLAN_DEFINITIONS,
            "valueReference": {"reference": pd_url},
        })

        extract_sm = (self.extraction_maps or {}).get(process)
        if isinstance(extract_sm, dict) and extract_sm.get("url"):
            self._set_questionnaire_extension(q, target_structuremap_extension(extract_sm["url"]))

    @classmethod
    def _questionnaire_has_cql(cls, items) -> bool:
        """True when any item (at any depth) carries a ``text/cql*`` expression."""
        for item in items or []:
            for ext in item.get("extension") or []:
                language = (ext.get("valueExpression") or {}).get("language") or ""
                if language.startswith("text/cql"):
                    return True
            if cls._questionnaire_has_cql(item.get("item")):
                return True
        return False

    # ── File writers ──────────────────────────────────────────────────────────

    def _clean_stale_package_files(self, base: Path) -> None:
        """Remove prior export artifacts so UUID-named files do not linger.

        Filenames are human-readable; REST ``id`` is only inside JSON. Cleaning
        avoids push scripts uploading obsolete UUID-stem files from older runs.

        Args:
            base: Package root ``output/<form_id>/``.
        """
        for sub in (
            "plan-definition",
            "structure-map",
            "binary",
            "questionnaire",
            "library",
        ):
            d = base / sub
            if not d.is_dir():
                continue
            for f in d.iterdir():
                if f.is_file() and f.suffix in {".json", ".map", ".cql"}:
                    try:
                        f.unlink()
                    except OSError as exc:
                        logger.warning("Could not remove stale file %s: %s", f, exc)
        # Legacy flat layout (pre-subfolder questionnaire/library)
        for pattern in (
            "Library-*.json",
            "Questionnaire-*.json",
            "Composition.json",
            "*.cql",
            "*.map",
        ):
            for f in base.glob(pattern):
                if f.is_file():
                    try:
                        f.unlink()
                    except OSError as exc:
                        logger.warning("Could not remove stale file %s: %s", f, exc)
        # Stale UUID-stem JSON left at package root from earlier builds
        import re

        uuid_stem = re.compile(
            r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.json$",
            re.I,
        )
        for f in base.glob("*.json"):
            if uuid_stem.match(f.name):
                try:
                    f.unlink()
                    logger.info("Removed stale UUID-named export file %s", f.name)
                except OSError as exc:
                    logger.warning("Could not remove stale file %s: %s", f, exc)

    def _write_plan_definitions(self, base: Path, version: str):
        """Write PlanDefinition JSON with readable filenames (UUID stays in ``id``).

        Args:
            base: Base output directory path.
            version: Build version string.
        """
        pd_dir = base / "plan-definition"
        pd_dir.mkdir(parents=True, exist_ok=True)
        for process, pd in self.plan_definitions.items():
            fname = readable_resource_filename(
                pd, prefix="PlanDefinition", fallback=f"{process}-PD"
            )
            path = pd_dir / fname
            path.write_text(json.dumps(pd, indent=2, ensure_ascii=False), encoding="utf-8")
            logger.debug(f"Wrote PlanDefinition: {path} (id={pd.get('id')})")

    def _write_activity_definitions(self, base: Path):
        if not self.activity_definitions:
            return
        ad_dir = base / "activity-definition"
        ad_dir.mkdir(parents=True, exist_ok=True)
        for key, ad in self.activity_definitions.items():
            fname = readable_resource_filename(
                ad, prefix="ActivityDefinition", fallback=f"{key}-AD"
            )
            path = ad_dir / fname
            path.write_text(json.dumps(ad, indent=2, ensure_ascii=False), encoding="utf-8")
            logger.debug("Wrote ActivityDefinition: %s (id=%s)", path, ad.get("id"))

    def _write_structure_maps(self, base: Path):
        """Write Task StructureMap JSON (+ companion .map FML) under structure-map/.

        Filenames are human-readable; JSON ``id`` is the UUID used by push.

        Args:
            base: Base output directory path.
        """
        if not self.structuremaps:
            return
        sm_dir = base / "structure-map"
        sm_dir.mkdir(parents=True, exist_ok=True)
        for process, sm in self.structuremaps.items():
            # Strip private helper keys before JSON serialization
            payload = {k: v for k, v in sm.items() if not k.startswith("_")}
            fname = readable_resource_filename(
                sm, prefix="StructureMap", fallback=f"{process}-task"
            )
            path = sm_dir / fname
            path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
            logger.debug(f"Wrote StructureMap: {path} (id={sm.get('id')})")
            fml = sm.get("_fml")
            if fml:
                map_stem = fname[: -len(".json")] if fname.endswith(".json") else fname
                map_path = sm_dir / f"{map_stem}.map"
                map_path.write_text(fml, encoding="utf-8")
                logger.debug(f"Wrote StructureMap FML: {map_path}")

    def _copy_push_scripts(self, base: Path):
        """Copy FHIR push helper + env template + Postman helpers into the export package root.

        Templates live under ``strategies/output/templates/opensrp/`` and are
        copied next to the generated JSON so deployers can run::

            # .env is created once from env.fhir.example if missing
            ./push-to-fhir.sh

        or import ``push-to-fhir.postman_collection.json`` /
        ``push-to-fhir.postman_environment.json`` into Postman for the same
        auth + PUT calls done manually / one resource at a time.

        ``compile-cql.sh`` / ``CompileCql.java`` let ``push-to-fhir.sh`` compile ``library/*.cql``
        to ELM and upload it next to the CQL (feature/20261208-opensrp-library-elm.md), like
        ``compile-structuremap.sh`` / ``CompileStructureMap.java`` do for the FML maps.

        ``push-to-fhir.sh``, ``env.fhir.example``, and the Postman collection/
        environment are always refreshed from the package templates. ``.env``
        is only written when it does **not** already exist (preserves local
        URL/credentials across re-exports).

        Args:
            base: Base output directory path (``output/<form_id>/``).
        """
        templates = Path(__file__).resolve().parent / "templates" / "opensrp"
        if not templates.is_dir():
            logger.warning("OpenSRP push templates missing at %s", templates)
            return

        # The ids the package is tagged for, as the push helpers read them (APP_ID=bkm,cdss)
        app_ids = getattr(self, "app_ids", None)
        app_id_value = ",".join(app_ids) if isinstance(app_ids, list) and app_ids else DEFAULT_OPENSRP_APP_ID
        # Always refresh the push script, the example template, and the Postman helpers
        for name in (
            "push-to-fhir.sh",
            "compile-structuremap.sh",
            "CompileStructureMap.java",
            "compile-cql.sh",
            "CompileCql.java",
            "env.fhir.example",
            "push-to-fhir.postman_collection.json",
            "push-to-fhir.postman_environment.json",
        ):
            src = templates / name
            if not src.is_file():
                logger.warning("Missing template %s", src)
                continue
            dest = base / name
            shutil.copy2(src, dest)
            if name == "env.fhir.example":
                self._write_app_id_setting(dest, app_id_value)
            elif name == "push-to-fhir.postman_environment.json":
                # Postman sends APP_ID as the App-Id header: one id
                self._write_app_id_setting(dest, app_id_value.split(",")[0])
            if name.endswith(".sh"):
                mode = dest.stat().st_mode
                dest.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            logger.debug("Copied %s → %s", src.name, dest)

        # Seed .env only once — never overwrite existing credentials
        env_example = base / "env.fhir.example"
        env_dest = base / ".env"
        if env_example.is_file() and not env_dest.exists():
            shutil.copy2(env_example, env_dest)
            logger.info("OpenSRPStrategy: created %s from env.fhir.example", env_dest)
        elif env_dest.exists():
            logger.debug("OpenSRPStrategy: leaving existing %s unchanged", env_dest)
            local_app_id = self._read_env_value(env_dest, "APP_ID")
            if local_app_id is not None and local_app_id != app_id_value:
                logger.warning(
                    "OpenSRPStrategy: %s sets APP_ID=%s but the package is tagged for %s; "
                    "push-to-fhir.sh would upload with the old app id. Edit .env, or RETAG=1 to re-tag",
                    env_dest,
                    local_app_id,
                    app_id_value,
                )

        logger.info(
            "OpenSRPStrategy: push helpers at %s/push-to-fhir.sh "
            "(edit .env / .secrets; .env is not overwritten on re-export)",
            base,
        )

    @staticmethod
    def _write_app_id_setting(path: Path, app_id_value: str) -> None:
        """Write ``APP_ID`` into a copied push template (``env.fhir.example`` or a Postman environment).

        Args:
            path: The copied template.
            app_id_value: The app ids, comma-separated.
        """
        if path.suffix == ".json":
            data = json.loads(path.read_text(encoding="utf-8"))
            for item in data.get("values") or []:
                if isinstance(item, dict) and item.get("key") == "APP_ID":
                    item["value"] = app_id_value
            path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            return
        text = path.read_text(encoding="utf-8")
        path.write_text(re.sub(r"(?m)^APP_ID=.*$", f"APP_ID={app_id_value}", text), encoding="utf-8")

    @staticmethod
    def _read_env_value(path: Path, key: str) -> Optional[str]:
        """The last ``KEY=value`` of a ``.env`` file (quotes removed), or None."""
        value = None
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if line.startswith("export "):
                line = line[len("export "):].strip()
            if line.startswith(f"{key}="):
                value = line[len(key) + 1:].split(" #", 1)[0].strip().strip("'\"")
        return value

    def _write_related_person_contract(self, base: Path):
        """Write RelatedPerson contract JSON for registration / StructureMap authors.

        Args:
            base: Base output directory path.
        """
        form_label = getattr(self, "_form_id", None) or self.fhir_form_id
        # Plain JSON only (not pushed to FHIR). Basic was often 403 on openSRP gateways.
        out_dir = base / "contract"
        out_dir.mkdir(parents=True, exist_ok=True)
        plain = {
            **RELATED_PERSON_CONTRACT,
            "form_id": form_label,
            "structure_map_hints": structure_map_related_person_hints(),
            "example": {
                "resourceType": "RelatedPerson",
                "note": "patient always = child; identifier PI = parent Patient URL",
            },
        }
        path = out_dir / "related-person-contract.json"
        path.write_text(json.dumps(plain, indent=2, ensure_ascii=False), encoding="utf-8")
        logger.debug(f"Wrote RelatedPerson contract: {path}")

    def _write_composition(self, base: Path):
        """Write the Composition JSON file (readable name; UUID in ``id``).

        Args:
            base: Base output directory path.
        """
        if self.composition:
            fname = readable_resource_filename(
                self.composition, fallback="composition"
            )
            # Prefer stable package-root name for the manifest
            path = base / "Composition.json"
            path.write_text(
                json.dumps(self.composition, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            logger.debug(
                "Wrote Composition: %s (id=%s, logical=%s)",
                path,
                self.composition.get("id"),
                fname,
            )

    def _write_image_binaries(self, base: Path):
        """Write per-image Binary resources referenced by itemMedia/itemAnswerMedia.

        Populated by ``FHIRStrategy._register_image_binary`` while walking the
        graph (one Binary per distinct image file); already listed in the
        Composition's "Binaries" section via ``self.binaries``.

        Args:
            base: Base output directory path.
        """
        if not self.binaries:
            return
        bin_dir = base / "binary"
        bin_dir.mkdir(parents=True, exist_ok=True)
        for binary in self.binaries:
            fname = readable_resource_filename(
                binary, prefix="Binary", fallback=binary.get("id", "image")
            )
            path = bin_dir / fname
            path.write_text(json.dumps(binary, indent=2, ensure_ascii=False), encoding="utf-8")
            logger.debug("Wrote image Binary: %s (id=%s)", path, binary.get("id"))

    # ── Utilities ─────────────────────────────────────────────────────────────

    def _app_id_coding(self, app_id: Optional[str] = None) -> dict:
        """Return the Coding used as ``meta.tag`` for one app of this package (the first by default)."""
        app_id = app_id or self.app_id
        return {
            "system": APP_ID_TAG_SYSTEM,
            "code": app_id,
            "display": f"{app_id} application package",
        }

    def stamp_app_id_tag(self, resource: Optional[dict]) -> Optional[dict]:
        """Ensure ``resource.meta.tag`` includes one app-id Coding per app id (idempotent).

        Package Compositions keep their own ``identifier`` (tricc system) and
        must **not** use shell app-id as Composition.identifier — only meta.tag.

        Args:
            resource: FHIR resource dict (mutated in place).

        Returns:
            The same resource dict, or ``None`` if input was ``None``.
        """
        if not isinstance(resource, dict) or not resource.get("resourceType"):
            return resource
        meta = resource.setdefault("meta", {})
        if not isinstance(meta, dict):
            meta = resource["meta"] = {}
        tags = meta.setdefault("tag", [])
        if not isinstance(tags, list):
            tags = meta["tag"] = []
        for app_id in self.app_ids:
            coding = self._app_id_coding(app_id)
            if not any(
                isinstance(t, dict) and t.get("system") == coding["system"] and t.get("code") == coding["code"]
                for t in tags
            ):
                tags.append(coding)
        return resource

    def ensure_opensrp_questionnaire_fields(self, q: Optional[dict]) -> Optional[dict]:
        """Make Questionnaire compatible with openSRP QuestionnaireActivity.

        openSRP refuses to open a form without ``Questionnaire.subjectType``
        (toast: "Missing subject type on questionnaire…"). It is what the
        intervention is about, Patient by default
        (feature/20261208-intervention-subject.md).

        Also normalizes ``status`` / ``experimental`` for runtime launch.

        Args:
            q: Questionnaire resource dict.

        Returns:
            The same dict (mutated), or ``None``.
        """
        if not isinstance(q, dict) or q.get("resourceType") != "Questionnaire":
            return q
        # FHIR R4: subjectType is code array, e.g. ["Patient"]
        subject = self.intervention_subject()
        st = q.get("subjectType")
        if not st:
            q["subjectType"] = [subject]
        elif isinstance(st, list) and subject not in st:
            q["subjectType"] = list(st) + [subject]
        elif isinstance(st, str) and st != subject:
            q["subjectType"] = [st, subject]
        # Prefer active for forms launched from Start care
        if q.get("status") in (None, "", "draft", "preliminary"):
            q["status"] = "active"
        if q.get("experimental") is True:
            q["experimental"] = False
        return q

    def _stamp_package_app_id_tags(self) -> None:
        """Stamp app-id meta.tag and openSRP-required Questionnaire fields."""
        for q in (self.questionnaires or {}).values():
            self.ensure_opensrp_questionnaire_fields(q)
            self.stamp_app_id_tag(q)
        for lib in (getattr(self, "libraries", None) or {}).values():
            self.stamp_app_id_tag(lib)
        for sm in list((self.structuremaps or {}).values()) + list((self.extraction_maps or {}).values()):
            # structuremaps may carry private _fml key; still a dict with resourceType
            if isinstance(sm, dict) and sm.get("resourceType") == "StructureMap":
                self.stamp_app_id_tag(sm)
        for vs in (getattr(self, "valuesets", None) or {}).values():
            self.stamp_app_id_tag(vs)
        for pd in (self.plan_definitions or {}).values():
            self.stamp_app_id_tag(pd)
            # Contained ActivityDefinitions are not synced by id; tag parent PD only
        for binary in self.binaries:
            if isinstance(binary, dict) and binary.get("resourceType") == "Binary":
                self.stamp_app_id_tag(binary)
        if self.composition:
            self.stamp_app_id_tag(self.composition)
        if self.app_id_source is None:
            logger.warning(
                "W_OPENSRP_APP_ID_DEFAULT: no OpenSRP app id set; the package is tagged for the default app "
                "%r. Set tricc.yaml outputs.opensrp.app_id or --app-id (feature/20261216-opensrp-app-id.md)",
                DEFAULT_OPENSRP_APP_ID,
            )
        logger.info(
            "OpenSRPStrategy: app_id tag=%s (from %s); stamped meta.tag %s and Questionnaire.subjectType=%s",
            ",".join(self.app_ids),
            self.app_id_source or "default",
            APP_ID_TAG_SYSTEM,
            self.intervention_subject(),
        )

    @staticmethod
    def _today_str() -> str:
        """Return today's date as an ISO 8601 string.

        Returns:
            Date string in ``YYYY-MM-DD`` format.
        """
        import datetime
        return datetime.date.today().isoformat()


def _xml_escape(text: str) -> str:
    """Escape text for embedding inside XHTML narrative.

    Args:
        text: Raw text (e.g. FML source).

    Returns:
        XML-escaped string.
    """
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )
