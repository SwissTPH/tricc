from fhir.resources.codesystem import (
    CodeSystem,
    CodeSystemConcept,
    CodeSystemConceptDesignation,
    CodeSystemConceptProperty,
)
from fhir.resources.coding import Coding
from tricc_oo.visitors.text_injection import serialize_injection_for_js_text, text_from_doc

import json
import logging
import uuid

logger = logging.getLogger("default")

# Namespace for deterministic UUIDs
UUID_NAMESPACE = uuid.UUID('12345678-1234-5678-9abc-def012345678')

# CodeSystem concept.designation[].use for the texts of a concept: the label uses the
# HL7 designation-usage code (as tricc_og writes it), hint / help a TRICC system.
DESIGNATION_USAGE_SYSTEM = "http://terminology.hl7.org/CodeSystem/designation-usage"
TRICC_DESIGNATION_USE_SYSTEM = "https://tricc.org/CodeSystem/designation-use"
DESIGNATION_USES = {
    "display": (DESIGNATION_USAGE_SYSTEM, "display"),
    "hint": (TRICC_DESIGNATION_USE_SYSTEM, "hint"),
    "help": (TRICC_DESIGNATION_USE_SYSTEM, "help"),
    # questionnaire text: what a form shows; falls back to display, the dictionary name
    # (feature/20261218-concept-texts-q-display-and-message-tree.md §2)
    "q-display": (TRICC_DESIGNATION_USE_SYSTEM, "q-display"),
}


def designation_use(designation):
    """'display' / 'hint' / 'help' / 'q-display' for a designation (no ``use`` counts as display),
    else None."""
    use = getattr(designation, "use", None)
    if use is None:
        return "display"
    for key, (system, code) in DESIGNATION_USES.items():
        if use.code == code and (use.system or system) == system:
            return key
    return None


# A designation's formatted text, as compact ProseMirror JSON in ``valueString``; ``value`` stays
# its Markdown (feature/20261120-prosemirror-display-text.md §1.3). The old message tree
# (``designation-message``) is still read, never written.
DESIGNATION_DOC_EXT = "https://tricc.org/StructureDefinition/designation-doc"
DESIGNATION_MESSAGE_EXT = "https://tricc.org/StructureDefinition/designation-message"


# A designation with one of these extensions is a text for one intervention or one flavour of
# the node: not read (as the frontend, feature/20261218-concept-texts-q-display-and-message-tree.md)
DESIGNATION_INTERVENTION_EXT = "https://tricc.org/StructureDefinition/designation-intervention"
DESIGNATION_FLAVOUR_EXT = "https://tricc.org/StructureDefinition/designation-flavour"
_SCOPE_EXTS = (DESIGNATION_INTERVENTION_EXT, DESIGNATION_FLAVOUR_EXT)


def is_unscoped(designation):
    """Whether ``designation`` is a text for every intervention and node (no scope extension)."""
    return not any(getattr(e, "url", None) in _SCOPE_EXTS for e in getattr(designation, "extension", None) or [])


def find_designation(concept, use, language):
    """The unscoped ``use`` designation of ``concept`` in ``language``, or None."""
    for designation in getattr(concept, "designation", None) or []:
        if designation.language == language and designation_use(designation) == use and is_unscoped(designation):
            return designation
    return None


def get_designation(concept, use, language):
    """Value of the ``use`` designation of ``concept`` in ``language``, or None."""
    designation = find_designation(concept, use, language)
    return designation.value if designation is not None else None


def _extension_string(designation, url):
    for extension in getattr(designation, "extension", None) or []:
        if getattr(extension, "url", None) == url:
            return getattr(extension, "valueString", None)
    return None


def designation_text(designation, where=None):
    """The display text of a designation: its ``designation-doc`` document, else its old
    ``designation-message`` tree, else its ``value`` (Markdown) as is.

    A document or tree that cannot be read is logged (with ``where``) and ``value`` is used.

    Returns:
        ``TriccText`` for a structured document, else a ``str`` (or None).
    """
    from tricc_oo.text import TextSchemaError, from_json, from_message_json

    for url, reader in ((DESIGNATION_DOC_EXT, from_json), (DESIGNATION_MESSAGE_EXT, from_message_json)):
        raw = _extension_string(designation, url)
        if raw is None:
            continue
        try:
            return text_from_doc(reader(json.loads(raw)))
        except (TextSchemaError, ValueError, TypeError) as exc:
            logger.warning(f"{where or 'designation'}: {url.rsplit('/', 1)[-1]} not read ({exc}); using its value")
    return designation.value


def designation_doc_extension(value):
    """The ``designation-doc`` extension for a display value, or None when it has no
    structure (a plain string costs no extension)."""
    from tricc_oo.text.model import TriccText

    if not isinstance(value, TriccText):
        return None
    return {"url": DESIGNATION_DOC_EXT, "valueString": json.dumps(value.doc, ensure_ascii=False, separators=(",", ":"))}


def concept_display_text(concept, use, language, default_language=None):
    """``use`` text of ``concept`` in ``language``, formatted: the designation's document when
    it carries one (:func:`designation_text`), else :func:`concept_text`.

    ``q-display`` (the questionnaire text) falls back to ``display`` when it is missing or
    empty."""
    if use == "q-display":
        designation = find_designation(concept, use, language)
        if designation is not None and _has_text(designation):
            return designation_text(designation, where=f"concept {getattr(concept, 'code', '')} {use} {language}")
        use = "display"
    designation = find_designation(concept, use, language)
    if designation is not None and (
        _extension_string(designation, DESIGNATION_DOC_EXT) is not None
        or _extension_string(designation, DESIGNATION_MESSAGE_EXT) is not None
    ):
        return designation_text(designation, where=f"concept {getattr(concept, 'code', '')} {use} {language}")
    return concept_text(concept, use, language, default_language)


def add_designation(concept, use, language, value, doc=None):
    """Add a ``use`` designation unless one already exists for that language.

    ``doc`` is the structured text ``value`` (Markdown) renders; when it has structure it goes
    in a ``designation-doc`` extension.
    """
    if not value or not language or get_designation(concept, use, language) is not None:
        return False
    system, code = DESIGNATION_USES[use]
    extension = designation_doc_extension(doc)
    designation = CodeSystemConceptDesignation(
        language=language, use=Coding(system=system, code=code), value=value,
        **({"extension": [extension]} if extension else {}),
    )
    if not getattr(concept, "designation", None):
        concept.designation = []
    concept.designation.append(designation)
    return True


def lookup_codesystems_code(codesystems, ref):
    if ref.startswith("final."):
        concept = lookup_codesystems_code(codesystems, ref[6:])
        if concept:
            return concept
    for code_system in codesystems.values():
        for concept in code_system.concept or []:
            if concept.code == ref:
                return concept


def split_concept_ref(text):
    """``code`` or ``system|code`` -> ``(system or None, code)``; the code follows the last ``|``.

    How a logic library tag names a concept (``@param.<name>: fallback=``, ``@retrieval.reads``).
    """
    system, _, code = (text or "").strip().rpartition("|")
    return (system or None), code


def find_code_system(codesystems, system):
    """The CodeSystem ``system`` names (its key, url, id or name), or None."""
    for key, code_system in codesystems.items():
        if system in (key, code_system.url, code_system.id, code_system.name):
            return code_system
    return None


def find_concept_in_system(codesystems, code, system=None):
    """``(code_system, concept)`` for ``code``; ``(None, None)`` when not found.

    With ``system`` (CodeSystem key, url, id or name) only that CodeSystem is searched; without,
    the first CodeSystem that holds the code, as :func:`lookup_codesystems_code`.
    """
    if system:
        code_system = find_code_system(codesystems, system)
        concept = next((c for c in code_system.concept or [] if c.code == code), None) if code_system else None
        return (code_system, concept) if concept is not None else (None, None)
    for code_system in codesystems.values():
        for concept in code_system.concept or []:
            if concept.code == code:
                return code_system, concept
    return None, None


def find_concept(codesystems, code, system=None):
    """Concept ``code``; ``system`` (CodeSystem key, url, id or name) narrows the search."""
    if not system:
        return lookup_codesystems_code(codesystems, code)
    return find_concept_in_system(codesystems, code, system)[1]


def _has_text(designation):
    """A designation with a non-blank value or a formatted document."""
    return bool((designation.value or "").strip()) or any(
        _extension_string(designation, url) is not None for url in (DESIGNATION_DOC_EXT, DESIGNATION_MESSAGE_EXT)
    )


def concept_text(concept, use, language, default_language=None):
    """``use`` text of ``concept`` in ``language``.

    ``concept.display`` holds the default-language label, so it answers ``display``
    for ``default_language`` (or any language when that is None) before designations.
    ``q-display`` falls back to ``display`` when it is missing or empty.
    """
    if use == "q-display":
        text = get_designation(concept, use, language)
        if text and text.strip():
            return text
        use = "display"
    if use == "display" and concept.display and default_language in (None, language):
        return concept.display
    return get_designation(concept, use, language)


def add_concept(codesystems, system, code, display, attributes, terminology=None):
    """Add (or merge into) ``system|code``.

    ``terminology`` holds the ``(system, code)`` pairs loaded from the tricc.yaml
    ``terminology``: their CodeSystem text wins quietly over the authored one.
    """
    if system and system not in codesystems:
        logger.info(f"New codesystem {system} added to project")
        codesystems[system] = init_codesystem(system, system)

    quiet = bool(terminology) and (system, code) in terminology
    return check_and_add_concept(codesystems[system], code, display, attributes, quiet=quiet)


def add_concept_texts(concept, language, hint=None, help=None):
    """Store an authored node's hint / help as designations of its concept (gaps only)."""
    for use, value in (("hint", hint), ("help", help)):
        if value is not None:
            add_designation(concept, use, language, serialize_injection_for_js_text(value).strip(), doc=value)


#: ``meta.tag`` system naming a CodeSystem's role in a project (code ``calculate``: the
#: calculate dictionary, where calculates and parameter concepts go)
CODESYSTEM_ROLE_SYSTEM = "http://tricc.org/fhir/CodeSystem/codesystem-role"
CALCULATE_ROLE = "calculate"


def has_role(code_system, role: str) -> bool:
    """Whether ``code_system`` carries the ``meta.tag`` ``CODESYSTEM_ROLE_SYSTEM|role``."""
    meta = getattr(code_system, "meta", None)
    return any(
        getattr(t, "system", None) == CODESYSTEM_ROLE_SYSTEM and getattr(t, "code", None) == role
        for t in (getattr(meta, "tag", None) or [])
    )


def role_meta(role: str) -> dict:
    """The ``meta`` of a new CodeSystem with ``role``."""
    return {"tag": [{"system": CODESYSTEM_ROLE_SYSTEM, "code": role}]}


def _property_value(prop):
    """The value of a CodeSystem concept property, whatever its ``value[x]``."""
    for attr in ("valueCode", "valueString", "valueBoolean", "valueInteger", "valueDecimal"):
        value = getattr(prop, attr, None)
        if value is not None:
            return value
    return None


def is_template_concept(concept) -> bool:
    """Whether ``concept`` is abstract: the concept of a templated node name (``fever_{{site}}``).

    feature/20261111-block-params-and-start-node.md §18.8 point 2: property ``kind`` =
    ``template`` (with ``notSelectable`` = true and ``owner`` = the block). It is never
    emitted: each use of the block gets a concrete concept built from it.
    """
    return any(
        getattr(p, "code", None) == "kind" and _property_value(p) == "template"
        for p in (getattr(concept, "property", None) or [])
    )


def exportable_code_system(code_system):
    """``code_system`` without its abstract concepts (``is_template_concept``), for export.

    The CodeSystem itself is returned when it has none; otherwise a copy.
    """
    concepts = getattr(code_system, "concept", None) or []
    kept = [c for c in concepts if not is_template_concept(c)]
    if len(kept) == len(concepts):
        return code_system
    exported = code_system.copy(deep=True)
    exported.concept = kept or None
    return exported


def init_codesystem(code, name):
    """A new, empty CodeSystem; the one named ``calculate`` is tagged as the calculate dictionary."""
    extra = {"meta": role_meta(CALCULATE_ROLE)} if code == CALCULATE_ROLE else {}
    return CodeSystem(
        **extra,
        id=code.replace("_", "-"),
        url=f"http://example.com/fhir/CodeSystem/{code}",
        version="1.0.0",
        name=name,
        title=name,
        status="draft",
        description=f"Code system for {name}",
        content="complete",
        concept=[],
    )


def check_and_add_concept(code_system: CodeSystem, code: str, display: str, attributes: dict = {}, quiet=False):
    """
    Checks if a concept with the given code already exists in the CodeSystem.
    If it exists, it is kept (a differing display is a warning, or a debug message when
    ``quiet``, i.e. the concept comes from the project terminology). Otherwise, adds the concept.

    Args:
        code_system (CodeSystem): The CodeSystem to check and update.
        code (str): The code of the concept to add.
        display (str): The display of the concept to add.
            May also be a parsed injection (TriccOperation / TriccReference);
            it is serialized to JS/ODK text before storage and comparison.
    """
    display_text = serialize_injection_for_js_text(display)
    new_concept = None
    # Check if the concept already exists
    for concept in code_system.concept or []:
        if concept.code == code:
            existing_display = concept.display or ""
            if existing_display.lower() != display_text.lower():
                (logger.debug if quiet else logger.warning)(
                    f"""Code {code} already exists with a different display:
                    Concept:{existing_display}\n Current:{display_text}"""
                )
            new_concept = concept
    if not new_concept:
        # Add the new concept if it does not exist
        concept_id = str(uuid.uuid5(UUID_NAMESPACE,(code)))
        new_concept = CodeSystemConcept.construct(code=code, display=display_text, id=concept_id)
        if not hasattr(code_system, "concept"):
            code_system.concept = []
        code_system.concept.append(new_concept)

    if attributes and not new_concept.property:
        new_concept.property = []

    for k, v in attributes.items():
        existing_attributes = False
        for p in new_concept.property:
            if p.code == k:
                # TODO support other type of Codesystem Concept Property Value
                existing_attributes = True
                if p.valueString != v:
                    (logger.debug if quiet else logger.warning)(
                        f"conflicting value for concept `{new_concept.code}` property ` {k}`: {p.valueString} != {v}"
                    )
        if not existing_attributes:
            new_concept.property.append(CodeSystemConceptProperty(code=k, valueString=v))

    return new_concept
