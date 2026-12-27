"""Capability declarations on the output strategy classes (feature/20261226-statements-from-code.md §1).

An output strategy says what it supports with a class attribute::

    @register_output_strategy("XLSFormCHTStrategy")
    class XLSFormCHTStrategy(XLSFormCDSSStrategy):
        capabilities = Capabilities(
            key="cht", description="CHT app forms.", package="xlsform-cht",
            add=CapabilityPart(retrieval_contexts={"patient", "facility", ...}),
        )

A declaration names its expression contexts' extra facts: retrieval and prefill contexts, data types,
features, limits and settings (``options``, a pydantic model). A class that extends another declaring
class (``extends`` = the nearest parent class with its own ``capabilities``) inherits its declaration and
``add`` / ``remove`` what differs. The operators, functions and function texts come from ``@implements``
(feature/20261226-function-registry.md); the expression contexts from ``expression_contexts``.

Names are typed: ``Feature`` and ``Context`` own the names (the statement schema's enums are generated
from them), a data type must be a ``TriccNodeType``; a misspelt name fails at import.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Iterable, List, Optional, Tuple, Type

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic.json_schema import GenerateJsonSchema


class Feature(str, Enum):
    """What an output can do beyond writing expressions (``statement.schema.json`` ``$defs.features``)."""

    DECISION_TABLE_CALLS = "decision_table_calls"
    FUNCTION_BODIES = "function_bodies"
    REPEAT = "repeat"
    RUNTIME_SEGMENT_DISPATCH = "runtime_segment_dispatch"


class Context(str, Enum):
    """Where stored data is read from (``statement.schema.json`` ``$defs.contexts``; ``RETRIEVAL_CONTEXTS``)."""

    PATIENT = "patient"
    FACILITY = "facility"
    PRACTITIONER = "practitioner"
    LOCATION = "location"
    ENCOUNTER = "encounter"
    HISTORY = "history"
    CUSTOM = "custom"


#: English texts of the features (``capability.feature.<name>``, feature/20261226-statements-from-code.md §3)
FEATURE_TEXTS: Dict[Feature, str] = {
    Feature.DECISION_TABLE_CALLS: (
        "The output calls a decision table where it is used (a lookup in the form or a library) instead of "
        "writing its rows into each expression, so large tables stay readable."
    ),
    Feature.FUNCTION_BODIES: "The output writes a project calculate function once and calls it, instead of "
                             "repeating its body at each call.",
    Feature.REPEAT: "The output writes repeated groups: a question asked once per item of a list.",
    Feature.RUNTIME_SEGMENT_DISPATCH: (
        "The output chooses between intervention segments when the form is filled in, when patient data "
        "leaves a dispatch open at export."
    ),
}

#: English texts of the contexts (``capability.context.<name>``)
CONTEXT_TEXTS: Dict[Context, str] = {
    Context.PATIENT: "The patient's record: date of birth, sex, values kept about them.",
    Context.FACILITY: "The health facility where the form is filled in.",
    Context.PRACTITIONER: "The health worker filling in the form.",
    Context.LOCATION: "The place the patient or the visit belongs to.",
    Context.ENCOUNTER: "Values recorded earlier in the current visit.",
    Context.HISTORY: "Values recorded in the patient's earlier visits.",
    Context.CUSTOM: "A value read by an expression the project writes itself, one per output language.",
}


def _members(enum: Type[Enum], values: Optional[Iterable[Any]], what: str) -> Tuple[Enum, ...]:
    """The values as members of ``enum``, in the enum's order.

    Raises:
        ValueError: A value is not a member (a misspelt name, at import).
    """
    found = set()
    for value in values or ():
        try:
            found.add(enum(value.value if isinstance(value, Enum) else value))
        except ValueError:
            names = ", ".join(m.value for m in enum)
            raise ValueError(f"unknown {what} {value!r}: one of {names}") from None
    return tuple(m for m in enum if m in found)


def _data_types(values: Optional[Iterable[str]]) -> Tuple[str, ...]:
    from tricc_oo.models.base import TriccNodeType

    out: List[str] = []
    for value in values or ():
        if value not in TriccNodeType.__members__:
            raise ValueError(f"unknown data type {value!r}: not a TriccNodeType")
        if value not in out:
            out.append(value)
    return tuple(out)


@dataclass(frozen=True)
class CapabilityPart:
    """What a declaration adds to or removes from its parent's (the names are checked when it is made)."""

    retrieval_contexts: Tuple[Context, ...] = ()
    populate_contexts: Tuple[Context, ...] = ()
    data_types: Tuple[str, ...] = ()
    features: Tuple[Feature, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "retrieval_contexts", _members(Context, self.retrieval_contexts, "context"))
        object.__setattr__(self, "populate_contexts", _members(Context, self.populate_contexts, "context"))
        object.__setattr__(self, "features", _members(Feature, self.features, "feature"))
        object.__setattr__(self, "data_types", _data_types(self.data_types))


# ---------------------------------------------------------------- options


class _OptionsSchema(GenerateJsonSchema):
    """The JSON Schema of an options model as the statements write it: no titles, no
    ``additionalProperties`` (the common options are merged in), ``oneOf`` for a value of one of
    several JSON types, an optional value without its ``null``."""

    def generate(self, schema, mode="validation"):
        return _clean(super().generate(schema, mode=mode))


def _clean(node: Any) -> Any:
    if isinstance(node, list):
        return [_clean(n) for n in node]
    if not isinstance(node, dict):
        return node
    out = {k: _clean(v) for k, v in node.items() if k not in ("title", "additionalProperties")}
    if "type" in out:
        out = {"type": out["type"], **{k: v for k, v in out.items() if k != "type"}}
    branches = out.get("anyOf")
    if branches is not None:
        branches = [b for b in branches if b != {"type": "null"}]
        if out.get("default", "") is None:
            out.pop("default")
        types = [b.get("type") for b in branches]
        if len(branches) == 1:
            out.pop("anyOf")
            out.update(branches[0])
        elif all(types) and len(set(types)) == len(types):
            out.pop("anyOf")
            out["oneOf"] = branches
        else:
            out["anyOf"] = branches
    return out


def _order(schema: Dict[str, Any]) -> Dict[str, Any]:
    """``description`` and ``default`` first, the way the statements write a property."""
    head = {k: schema[k] for k in ("description", "default") if k in schema}
    return {**head, **{k: v for k, v in schema.items() if k not in head}}


class OutputOptions(BaseModel):
    """The options every output has: merged into each statement's options.schema properties by tricc_oo and
    DrawTRICC; a statement does not repeat them."""

    model_config = ConfigDict(extra="allow")

    interventions: Optional[List[str]] = Field(
        None, min_length=1, json_schema_extra={"uniqueItems": True},
        description="The interventions this output builds; absent: all of them.",
    )

    @field_validator("interventions")
    @classmethod
    def _unique(cls, value):
        if value is not None and len(set(value)) != len(value):
            raise ValueError("interventions are listed once each")
        return value

    @classmethod
    def read(cls, block: Any) -> "OutputOptions":
        """The ``tricc.yaml`` ``outputs.<key>`` block (None: empty) read through the model.

        Raises:
            pydantic.ValidationError: The block does not match the model.
        """
        return cls.model_validate(block or {})

    @classmethod
    def own_schema(cls) -> Optional[Dict[str, Any]]:
        """The JSON Schema of this output's own options (the statement's ``options.schema``): the fields
        ``OutputOptions`` does not have; None when there are none."""
        schema = cls.model_json_schema(schema_generator=_OptionsSchema)
        common = set(OutputOptions.model_fields)
        properties = {k: _order(v) for k, v in schema.get("properties", {}).items() if k not in common}
        if not properties:
            return None
        return {"type": "object", "properties": properties}

    @classmethod
    def common_schema(cls) -> Dict[str, Any]:
        """The JSON Schema of the common options (``statement.schema.json`` ``$defs.output_options``)."""
        schema = OutputOptions.model_json_schema(schema_generator=_OptionsSchema)
        return {
            "description": " ".join((OutputOptions.__doc__ or "").split()),
            "type": "object",
            "properties": {k: _order(v) for k, v in schema["properties"].items()},
        }


# ---------------------------------------------------------------- the declaration


@dataclass(frozen=True)
class Capabilities:
    """What an output strategy supports (§1). A field left None is the parent declaration's (none for a root);
    ``add`` / ``remove`` then change it.

    Attributes:
        key: The ``tricc.yaml`` ``outputs`` block the strategy reads (``options.key``).
        description: The statement's description (English; key ``output.<key>.description``).
        package: The statement's folder and npm name suffix (``capabilities/<package>``,
            ``@tricc/capabilities-<package>``); default: ``key`` with ``-`` for ``_``.
        retrieval_contexts, populate_contexts, data_types, features: The lists, for a root or to replace.
        limits: Merged over the parent's.
        options: The options model (``OutputOptions`` or a subclass); None: the parent's.
        add, remove: Changes to the parent's lists.
    """

    key: str
    description: str
    package: Optional[str] = None
    retrieval_contexts: Optional[Tuple[Context, ...]] = None
    populate_contexts: Optional[Tuple[Context, ...]] = None
    data_types: Optional[Tuple[str, ...]] = None
    features: Optional[Tuple[Feature, ...]] = None
    limits: Dict[str, Any] = field(default_factory=dict)
    options: Optional[Type[OutputOptions]] = None
    add: CapabilityPart = field(default_factory=CapabilityPart)
    remove: CapabilityPart = field(default_factory=CapabilityPart)

    def __post_init__(self):
        for name, enum, what in (("retrieval_contexts", Context, "context"), ("populate_contexts", Context, "context"),
                                 ("features", Feature, "feature")):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, _members(enum, value, what))
        if self.data_types is not None:
            object.__setattr__(self, "data_types", _data_types(self.data_types))
        options = self.options
        if options is not None and not (isinstance(options, type) and issubclass(options, OutputOptions)):
            raise TypeError(f"{self.key}: options must be an OutputOptions model, got {self.options!r}")

    @property
    def package_name(self) -> str:
        return self.package or self.key.replace("_", "-")


@dataclass(frozen=True)
class ResolvedCapabilities:
    """A declaration with its parents' applied: what the flattened statement says (§2)."""

    strategy: str
    key: str
    description: str
    package: str
    parent: Optional[type]
    retrieval_contexts: Tuple[Context, ...]
    populate_contexts: Tuple[Context, ...]
    data_types: Tuple[str, ...]
    features: Tuple[Feature, ...]
    limits: Dict[str, Any]
    options: Type[OutputOptions]


def declaring_parent(cls: type) -> Optional[type]:
    """The nearest parent class with its own ``capabilities`` (the statement's ``extends``)."""
    return next((k for k in cls.__mro__[1:] if "capabilities" in vars(k)), None)


def _apply(base: Tuple, add: Tuple, remove: Tuple, order: Optional[Type[Enum]] = None) -> Tuple:
    values = [v for v in base if v not in remove] + [v for v in add if v not in base and v not in remove]
    return tuple(m for m in order if m in values) if order else tuple(values)


def resolve_capabilities(cls: type) -> Optional[ResolvedCapabilities]:
    """The flattened declaration of a strategy class; None when neither it nor a parent declares one."""
    from tricc_oo.strategies.registry import OUTPUT_STRATEGIES

    declaring = cls if "capabilities" in vars(cls) else declaring_parent(cls)
    if declaring is None:
        return None
    if declaring is not cls:
        return resolve_capabilities(declaring)
    own: Capabilities = vars(cls)["capabilities"]
    parent_cls = declaring_parent(cls)
    parent = resolve_capabilities(parent_cls) if parent_cls is not None else None

    def pick(name, enum=None):
        value = getattr(own, name)
        base = value if value is not None else (getattr(parent, name) if parent else ())
        return _apply(base, getattr(own.add, name), getattr(own.remove, name), enum)

    name = next((n for n, k in OUTPUT_STRATEGIES.items() if k is cls), cls.__name__)
    return ResolvedCapabilities(
        strategy=name,
        key=own.key,
        description=own.description,
        package=own.package_name,
        parent=parent_cls,
        retrieval_contexts=pick("retrieval_contexts", Context),
        populate_contexts=pick("populate_contexts", Context),
        data_types=pick("data_types"),
        features=pick("features", Feature),
        limits={**(parent.limits if parent else {}), **own.limits},
        options=own.options or (parent.options if parent else OutputOptions),
    )


def options_model(cls: type) -> Type[OutputOptions]:
    """The options model a strategy reads its ``outputs.<key>`` block through (``OutputOptions`` without a
    declaration)."""
    resolved = resolve_capabilities(cls)
    return resolved.options if resolved else OutputOptions


def declares_feature(cls: type, feature: Any) -> bool:
    """Whether a strategy class declares ``feature`` (its flattened declaration's ``features``): the build
    switches a feature turns on (decision table calls kept as calls, runtime segment dispatch) read it here,
    so the code and the statement cannot differ (feature/20261226-statements-from-code.md §1).

    Raises:
        ValueError: ``feature`` is not a ``Feature`` name.
    """
    wanted = Feature(feature.value if isinstance(feature, Enum) else feature)
    resolved = resolve_capabilities(cls) if cls is not None else None
    return resolved is not None and wanted in resolved.features


def capability_texts(classes: Iterable[type]) -> Dict[str, str]:
    """``{translation key: English text}`` of §3: the features, the contexts, and each declaring class's
    description and own options."""
    texts: Dict[str, str] = {}
    for feature in Feature:
        texts[f"capability.feature.{feature.value}"] = FEATURE_TEXTS[feature]
    for context in Context:
        texts[f"capability.context.{context.value}"] = CONTEXT_TEXTS[context]
    for cls in classes:
        if "capabilities" not in vars(cls):
            continue
        resolved = resolve_capabilities(cls)
        texts[f"output.{resolved.key}.description"] = resolved.description
        for path, text in _option_texts(resolved.options.own_schema() or {}):
            texts[f"output.{resolved.key}.option.{path}"] = text
    return texts


def _option_texts(schema: Dict[str, Any], prefix: str = "") -> List[Tuple[str, str]]:
    out = []
    for name, prop in (schema.get("properties") or {}).items():
        path = f"{prefix}{name}"
        if prop.get("description"):
            out.append((path, prop["description"]))
        out.extend(_option_texts(prop, f"{path}."))
    return out


def declared_classes() -> List[type]:
    """The registered output strategy classes with a declaration of their own, parents first."""
    from tricc_oo.strategies.registry import OUTPUT_STRATEGIES

    classes = [k for k in OUTPUT_STRATEGIES.values() if "capabilities" in vars(k)]
    return sorted(classes, key=lambda k: (len([p for p in k.__mro__ if "capabilities" in vars(p)]), k.__name__))
