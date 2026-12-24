"""Project-level `tricc.yaml` schema (see feature/20260915-intervention-start.md)."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from tricc_oo.converters.duration import coerce_optional_duration, parse_duration

logger = logging.getLogger("default")

#: ``event``: a rule on another intervention (was ``follow_up``, still read); ``task``: raised by the
#: create_task nodes that target it (fix/20261207-start-on-task.md). FHIR / OpenSRP build a ``task``
#: start from its nodes only; CHT still from its rule, when it has one
#: (feature/20261208-create-task-fhir.md).
StartOn = Literal["demand", "event", "task"]
FOLLOW_UP_STARTS = ("event", "task")
# What an intervention is about: the FHIR PlanDefinition subject types
# (feature/20261208-intervention-subject.md)
INTERVENTION_SUBJECTS = ("Patient", "Location", "Organization", "Practitioner", "Group", "Device")

_START_MIGRATION = (
    "kind/applicability were replaced by start: — see feature/20260915-intervention-start.md"
)


class TriccStartWindow(BaseModel):
    """Visibility window around ``due`` (seconds)."""

    model_config = ConfigDict(extra="forbid")

    before: int = 0
    after: int = 0

    @field_validator("before", "after", mode="before")
    @classmethod
    def _parse_side(cls, value: Any) -> int:
        if value is None or value == "":
            return 0
        return parse_duration(value, "window")


class TriccInterventionStart(BaseModel):
    """When a health worker can open this intervention."""

    model_config = ConfigDict(extra="forbid")

    on: StartOn
    intervention: Optional[str] = None
    condition: Optional[str] = None
    due: Optional[int] = None
    window: Optional[TriccStartWindow] = None

    @model_validator(mode="before")
    @classmethod
    def _yaml_on_key(cls, data):
        # PyYAML 1.1 parses the key `on` as boolean True.
        if isinstance(data, dict) and True in data:
            data = dict(data)
            if "on" not in data:
                data["on"] = data.pop(True)
            else:
                data.pop(True, None)
        if isinstance(data, dict) and data.get("on") == "follow_up":
            data = dict(data, on="event")
            logger.warning(
                "W_START_FOLLOW_UP_DEPRECATED: tricc.yaml start on: follow_up is read as on: event; "
                "write on: event (fix/20261207-start-on-task.md)"
            )
        return data

    @field_validator("intervention", "condition")
    @classmethod
    def _empty_to_none(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @field_validator("due", mode="before")
    @classmethod
    def _parse_due(cls, value: Any) -> Optional[int]:
        return coerce_optional_duration(value, "due")

    @field_validator("condition")
    @classmethod
    def _parse_cql(cls, value: Optional[str]) -> Optional[str]:
        if not value:
            return None
        from tricc_oo.converters.cql_to_operation import transform_cql_to_operation

        parsed = transform_cql_to_operation(value, context="tricc.yaml start.condition")
        if parsed is None:
            raise ValueError(f"start.condition is not valid CQL: {value}")
        return value

    @model_validator(mode="after")
    def _on_constraints(self) -> "TriccInterventionStart":
        if self.on == "demand":
            if self.intervention:
                raise ValueError("start.intervention is only valid when on: event or task")
            if self.due is not None:
                raise ValueError("start.due is only valid when on: event or task")
            if "window" in self.model_fields_set and self.window is not None:
                raise ValueError("start.window is only valid when on: event or task")
        elif self.on in FOLLOW_UP_STARTS:
            # a task start is raised by its create_task nodes: its rule (source, due) is optional
            if not self.intervention and self.on == "event":
                raise ValueError("start.intervention is required when on: event")
            if self.due is None and self.intervention:
                raise ValueError("start.due is required with start.intervention")
            if self.window is None:
                self.window = TriccStartWindow()
        return self

    def window_or_default(self) -> TriccStartWindow:
        return self.window or TriccStartWindow()


#: the fields of a ``segments:`` entry (feature/20261224-dmn-dispatch.md §2.1); anything else is E_SEGMENT_ENTRY
SEGMENT_ENTRY_FIELDS = ("process", "activity", "dispatch", "inputs", "args")


class TriccSegmentEntry(BaseModel):
    """One ``segments:`` entry of an intervention: which activity runs in which process
    (feature/20261224-dmn-dispatch.md §2.1, §2.2).

    ``activity`` (an activity id) or ``dispatch`` (a dispatch table id) with ``inputs`` (the
    bindings of its inputs by name, CQL text); ``process`` (a CPG process) defaults to the
    activity's process label; ``args`` are the call's arguments. Nothing else, ``applicability``
    included: a segment that runs only under a condition is a dispatch.
    """

    model_config = ConfigDict(extra="forbid")

    process: Optional[str] = None
    activity: Optional[str] = None
    dispatch: Optional[str] = None
    inputs: Dict[str, Any] = Field(default_factory=dict)
    args: Dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _entry_shape(cls, data):
        def error(reason: str) -> ValueError:
            from tricc_oo.converters.lang_data import render_message

            where = "segment entry"
            if isinstance(data, dict) and (data.get("activity") or data.get("dispatch")):
                where += f" {data.get('activity') or data.get('dispatch')!r}"
            message = render_message("E_SEGMENT_ENTRY", "export", where=where, reason=reason)
            return ValueError("E_SEGMENT_ENTRY: " + message)

        if not isinstance(data, dict):
            raise error(f"an entry is a mapping of {', '.join(SEGMENT_ENTRY_FIELDS)}")
        extra = [str(k) for k in data if k not in SEGMENT_ENTRY_FIELDS]
        if extra:
            raise error(f"field(s) {', '.join(extra)} are not read")
        has_activity = bool(str(data.get("activity") or "").strip())
        has_dispatch = bool(str(data.get("dispatch") or "").strip())
        if has_activity == has_dispatch:
            raise error(
                "an entry has either activity or dispatch, " + ("not both" if has_activity else "and has neither")
            )
        if data.get("inputs") and not has_dispatch:
            raise error("inputs bind a dispatch table's inputs, and this entry has no dispatch")
        data = dict(data)
        for key in ("inputs", "args"):
            if data.get(key) is None:
                data.pop(key, None)
        return data

    @field_validator("process", "activity", "dispatch")
    @classmethod
    def _strip(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        stripped = str(value).strip()
        return stripped or None

    def target(self) -> str:
        """``activity <id>`` or ``dispatch <table>``, for messages."""
        return f"activity {self.activity}" if self.activity else f"dispatch {self.dispatch}"


class TriccCustomProcess(BaseModel):
    """A custom process of tricc.yaml ``processes:`` (feature/20261224-dmn-dispatch.md §2.1): ``after`` a CPG
    process it is numbered after it (+ 10 each), without ``after`` from 0 (0, 10, 20 …)."""

    model_config = ConfigDict(extra="forbid")

    id: str
    after: Optional[str] = None

    @field_validator("id", "after")
    @classmethod
    def _strip(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return str(value).strip() or None


class TriccInterventionConfig(BaseModel):
    """One named algorithm inside a project (e.g. pediatrics vs young infants)."""

    model_config = ConfigDict(extra="ignore")

    id: str
    title: str
    # Names the form in every output (XLSForm form_id, CHT form, FHIR ids, ...).
    # Defaults to ``id``; replaces the drawings' ``form_id``.
    name: Optional[str] = None
    description: Optional[str] = None
    # Either a list of globs, read with the project's ``input_strategy``, or a mapping
    # ``{InputStrategyName: [globs]}`` so one intervention can mix drawio and yaml
    # activities. See ``activity_groups``.
    # Required without ``segments:``; with them, only for activities reached otherwise (a task,
    # a block): the segments' activities and those they reach are found in the project.
    activity: Union[List[str], Dict[str, List[str]]] = Field(default_factory=list)
    # Which activity runs in which process, in order; tricc_oo builds the segment pages
    # (feature/20261224-dmn-dispatch.md §2.1). None: every listed page rooted by ``start`` is a
    # segment, as before.
    segments: Optional[List[TriccSegmentEntry]] = None
    start: List[TriccInterventionStart] = Field(
        default_factory=lambda: [TriccInterventionStart(on="demand")]
    )
    # Parameter values seeding every activity this intervention lists: literals,
    # {system, code} or "{{ref}}" (feature/20261111-block-params-and-start-node.md §3.4).
    args: Dict[str, Any] = Field(default_factory=dict)
    # Interventions earlier in the same encounter: the concepts their activities record are
    # read from the encounter as first versions
    # (feature/20261125-requires-and-implied-retrievals.md §1, §2).
    requires: List[Any] = Field(default_factory=list)
    # What the intervention is about: a FHIR PlanDefinition subject type (default Patient)
    # (feature/20261208-intervention-subject.md)
    subject: str = "Patient"

    @model_validator(mode="before")
    @classmethod
    def _migrate_and_normalize(cls, data):
        if not isinstance(data, dict):
            return data
        if "segment" in data and "activity" not in data:
            raise ValueError("`segment` was renamed to `activity` in tricc.yaml interventions")
        if "kind" in data or "applicability" in data:
            raise ValueError(_START_MIGRATION)
        start = data.get("start")
        if isinstance(start, dict):
            data = {**data, "start": [start]}
        return data

    @field_validator("start")
    @classmethod
    def _one_start(cls, value: List[TriccInterventionStart]) -> List[TriccInterventionStart]:
        if len(value) > 1:
            raise ValueError(
                "an intervention has one start; make another intervention for another start "
                "(feature/20261207-cht-populate-by-start.md)"
            )
        return value

    @field_validator("subject", mode="before")
    @classmethod
    def _subject_type(cls, value) -> str:
        if value is None:
            return "Patient"
        found = next((s for s in INTERVENTION_SUBJECTS if s.lower() == str(value).strip().lower()), None)
        if found is None:
            raise ValueError(
                f"E_INTERVENTION_SUBJECT: subject {value!r} is not one of {', '.join(INTERVENTION_SUBJECTS)}"
            )
        return found

    @field_validator("id", "title")
    @classmethod
    def _non_empty_str(cls, value: str) -> str:
        stripped = (value or "").strip()
        if not stripped:
            raise ValueError("must be a non-empty string")
        return stripped

    @field_validator("activity")
    @classmethod
    def _non_empty_globs(
        cls, value: Union[List[str], Dict[str, List[str]]]
    ) -> Union[List[str], Dict[str, List[str]]]:
        def clean(globs: List[str], where: str) -> List[str]:
            cleaned = [(g or "").strip() for g in globs or []]
            cleaned = [g for g in cleaned if g]
            if not cleaned and where != "activity":
                raise ValueError(f"{where} must list at least one path glob")
            return cleaned

        if isinstance(value, dict):
            groups: Dict[str, List[str]] = {}
            for strategy, globs in value.items():
                name = (strategy or "").strip()
                if not name:
                    raise ValueError("activity strategy names must be non-empty")
                if name in groups:
                    raise ValueError(f"activity lists strategy {name!r} twice")
                groups[name] = clean(globs, f"activity.{name}")
            return groups
        return clean(value, "activity")

    @field_validator("name", "description")
    @classmethod
    def _empty_to_none(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @model_validator(mode="after")
    def _activity_or_segments(self) -> "TriccInterventionConfig":
        if self.segments is None and not self.activity:
            raise ValueError("activity must list at least one path glob (or give the intervention segments:)")
        if self.segments is not None and not self.segments:
            raise ValueError("E_SEGMENT_ENTRY: segments: lists no entry")
        return self

    def has_segments(self) -> bool:
        """Whether the intervention lists its ``segments:`` (tricc_oo builds the segment pages)."""
        return self.segments is not None

    def activity_groups(self, default_strategy: str) -> List[Tuple[str, List[str]]]:
        """``[(input strategy name, globs)]``, in authoring order.

        The list form is a single group read with ``default_strategy`` (the project's
        ``input_strategy`` or the ``-I`` override), exactly as before.
        """
        if isinstance(self.activity, dict):
            return [(name, list(globs)) for name, globs in self.activity.items()]
        return [(default_strategy, list(self.activity))]

    def demand_starts(self) -> List[TriccInterventionStart]:
        return [item for item in self.start if item.on == "demand"]

    def follow_up_starts(self) -> List[TriccInterventionStart]:
        """The starts built as a rule on another intervention: every ``event`` start, and a
        ``task`` start with a source (``intervention``)."""
        return [item for item in self.start if item.on in FOLLOW_UP_STARTS and item.intervention]

    def task_start(self) -> Optional[TriccInterventionStart]:
        """The ``on: task`` start (raised by create_task nodes), or None."""
        return next((item for item in self.start if item.on == "task"), None)

    def task_started(self) -> bool:
        """True when the intervention is opened from a task (``on: event`` / ``on: task``)."""
        return any(item.on in FOLLOW_UP_STARTS for item in self.start)

    def demand_condition(self) -> Optional[str]:
        for item in self.demand_starts():
            if item.condition:
                return item.condition
        return None


class TriccBlockRef(BaseModel):
    """A ``blocks:`` entry: a reusable block file (rooted by ``block_start``)."""

    model_config = ConfigDict(extra="ignore")

    id: str
    path: str


class TriccCapabilityEntry(BaseModel):
    """One loaded output capability statement (feature/20261125-output-capabilities.md §2).

    ``file`` is the statement copied into the project folder (relative to ``tricc.yaml``); the
    build reads only that copy, checked by ``sha256``. Only ``active`` statements are checked; an
    inactive one is kept for later, for comparison, or as the parent of an active one.
    """

    model_config = ConfigDict(extra="ignore")

    package: str
    version: str
    source: Literal["npm", "github", "file"] = "npm"
    # npm / github sources: the registry it was loaded from
    registry: Optional[str] = None
    file: str
    sha256: Optional[str] = None
    active: bool = True


class TriccProjectConfig(BaseModel):
    """Root `tricc.yaml` document."""

    model_config = ConfigDict(extra="ignore")

    title: str = "My project"
    input_strategy: str = "DrawioStrategy"
    output_strategies: List[str] = Field(default_factory=list)
    parameters: Dict[str, Any] = Field(default_factory=dict)
    # Project CodeSystems (FHIR JSON): the central concept definitions, loaded into
    # TriccIntervention.code_systems before any activity. Globs relative to tricc.yaml.
    terminology: List[str] = Field(default_factory=list)
    # CQL libraries; every ``define`` becomes a calculate available to all activities.
    libraries: List[str] = Field(default_factory=list)
    # Decision tables read by DMN(table, …): globs of tables/<id>.yaml, relative to tricc.yaml
    # (feature/20261123-decision-tables.md).
    decision_tables: List[str] = Field(default_factory=list)
    # Function aliases of the table functions, e.g.
    # ``DrugDosage: {function: DMN, args: [table, age, weight]}`` (DrugDosage is built in).
    aliases: Dict[str, Any] = Field(default_factory=dict)
    # ODK / CDSS: a table with more rows is read from a secondary instance instead of an
    # inline if() chain (feature/20261123-dmn-instance-lookup.md); 0 = always the instance.
    decision_table_max_inline_rows: int = Field(default=10, ge=0)
    # Simplify relevance and calculations before export (fix/20261202-simplify-operations.md);
    # false writes the expressions as built.
    simplify_expressions: bool = True
    interventions: List[TriccInterventionConfig] = Field(default_factory=list)
    # Reusable blocks, read with every intervention (never listed on one).
    blocks: List[TriccBlockRef] = Field(default_factory=list)
    # The calculate dictionary (CodeSystem url, id or name), as the frontend writes it.
    # A CodeSystem tagged as the calculate one wins over it (see calculate_code_system_key).
    calculate_code_system: Optional[str] = None
    # The retrieval dictionary (CodeSystem url, id or name): data read before the
    # consultation, referenced as "#code" (feature/20261109-project-retrievals.md).
    retrieve_code_system: Optional[str] = None
    # Output capability statements loaded in the project; the active ones are checked at load
    # (feature/20261125-output-capabilities.md).
    capabilities: List[TriccCapabilityEntry] = Field(default_factory=list)
    # Settings per output, keyed by output (e.g. ``opensrp: {app_id: bkm}``); each output
    # strategy reads and checks its own block (feature/20261216-opensrp-app-id.md).
    outputs: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    # Custom processes a segment entry may name, numbered among the CPG ones
    # (feature/20261224-dmn-dispatch.md §2.1): ``[{id, after?}]``.
    processes: List[TriccCustomProcess] = Field(default_factory=list)

    @field_validator("processes", mode="before")
    @classmethod
    def _none_processes(cls, value: Any) -> Any:
        return [] if value is None else value

    @model_validator(mode="after")
    def _number_processes(self) -> "TriccProjectConfig":
        from tricc_oo.visitors.utils import custom_process_numbers

        custom_process_numbers(self.processes)  # E_SEGMENT_PROCESS
        return self

    def process_numbers(self) -> Dict[str, int]:
        """The number of each custom process of ``processes:`` (CPG processes not included)."""
        from tricc_oo.visitors.utils import custom_process_numbers

        return custom_process_numbers(self.processes)

    @field_validator("outputs", mode="before")
    @classmethod
    def _none_outputs(cls, value: Any) -> Any:
        if value is None:
            return {}
        if isinstance(value, dict):
            return {key: ({} if block is None else block) for key, block in value.items()}
        return value

    @field_validator("terminology", "libraries", "decision_tables")
    @classmethod
    def _clean_globs(cls, value: List[str]) -> List[str]:
        return [(g or "").strip() for g in value if (g or "").strip()]

    @field_validator("title", "input_strategy")
    @classmethod
    def _non_empty_str(cls, value: str) -> str:
        stripped = (value or "").strip()
        if not stripped:
            raise ValueError("must be a non-empty string")
        return stripped

    @field_validator("output_strategies")
    @classmethod
    def _clean_strategy_names(cls, value: List[str]) -> List[str]:
        return [(s or "").strip() for s in value if (s or "").strip()]

    @model_validator(mode="after")
    def _unique_and_follow_up_parents(self) -> "TriccProjectConfig":
        seen = set()
        for item in self.interventions:
            if item.id in seen:
                raise ValueError(f"duplicate intervention id: {item.id}")
            seen.add(item.id)
        for item in self.interventions:
            for start in item.follow_up_starts():
                parent = start.intervention
                if parent == item.id:
                    raise ValueError(f"intervention {item.id!r} cannot follow up on itself")
                if parent not in seen:
                    raise ValueError(
                        f"start.intervention {parent!r} on {item.id!r} is not an intervention id"
                    )
        from tricc_oo.converters.requires import check_intervention_requires

        check_intervention_requires(self.interventions)
        return self

    def image_max_width(self) -> Optional[int]:
        return coerce_max_dimension(self.parameters.get("image_max_width"), "image_max_width")

    def image_max_height(self) -> Optional[int]:
        return coerce_max_dimension(self.parameters.get("image_max_height"), "image_max_height")

    def languages(self) -> Tuple[Optional[str], List[str]]:
        """``(default, available)`` from ``parameters.languages``.

        Accepts ``{default: en, available: [en, fr]}``, a list (the first entry is the
        default) or a single code. ``(None, [])`` when not configured.
        """
        raw = self.parameters.get("languages")
        if raw is None or raw == "":
            return None, []
        if isinstance(raw, str):
            raw = [raw]
        if isinstance(raw, dict):
            available = [str(c).strip() for c in raw.get("available") or [] if str(c).strip()]
            default = str(raw.get("default") or "").strip() or (available[0] if available else None)
        elif isinstance(raw, list):
            available = [str(c).strip() for c in raw if str(c).strip()]
            default = available[0] if available else None
        else:
            raise ValueError("parameters.languages must be a code, a list or {default, available}")
        if default and default not in available:
            available.insert(0, default)
        return default, available

    def tricc_version(self) -> Optional[str]:
        raw = self.parameters.get("tricc_version")
        if raw is None:
            return None
        text = str(raw).strip()
        return text or None


def coerce_max_dimension(value: Any, field_name: str) -> Optional[int]:
    """Parse a pixel cap. ``None`` / omitted / ``0`` mean unlimited. Negatives error."""
    if value is None or value == "":
        return None
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be an integer pixel cap") from exc
    if number < 0:
        raise ValueError(f"{field_name} must be >= 0 (0 = no cap)")
    if number == 0:
        return None
    return number
