# Concept texts from the frontend: codes-only YAML and the questionnaire text

| Field | Value |
|-------|-------|
| **Status** | Approved (2026-12-18, in conversation) |
| **Branch target** | `feature/q-display-import` → `develop` (builds on `feature/cht-label-colour`, PR #201) |
| **Scope** | `YamlStrategy` (input), `param_build` (option names in block texts), `XLSFormStrategy` / `XLSFormCHTStrategy` translations (`serializers/xls_form_translations.py`), `FHIRStrategy` (`item.text` and its translations), `converters/datadictionnary.py` |
| **Related** | `feature/20261120-prosemirror-display-text.md` (supersedes the old §3: a formatted text is the `designation-doc` ProseMirror document; the `designation-message` tree is only read). `feature/20261218-cht-label-colour.md` (#201: CHT keeps the colours of a formatted questionnaire text). `feature/20260909-display-message-ast.md` (Superseded), `feature/display-text-injection.md`, `feature/20260907-project-config.md`. Commits 9676af2 (YamlStrategy reads node and option texts from the CodeSystem), d76bf11 (hint/help as designations), a3ad036 (translations from designations). Frontend: `tricc-frontend/feature/20261008-data-dictionary-and-concept-texts.md` §2.4–§2.7, `20261125-concept-text-flavours.md`, `20261207-concept-language-tabs.md`. |

---

# Part I — Business description

## 1. What changes

The authoring app (DrawTRICC) does not write texts into activity YAML. A question, a display
node or an answer carries only its **name**, the code of a concept in the project CodeSystem.
Its texts live on that concept, in every language:

- **display**: the short data-dictionary name, used in CQL, lists and the dictionary;
- **questionnaire text** (`q-display`): what the form shows; it may be formatted (bold,
  italic, colour, lists, live values);
- **hint** and **help**.

TRICC builds questionnaires, so a form shows the questionnaire text, and the display only when
there is no questionnaire text (or it is empty). This holds in every language, for questions,
notes and answers, in XLSForm, CHT and FHIR.

## 2. Who is affected

- Projects saved by the authoring app: their forms now show the questionnaire text instead of
  the dictionary name wherever the two differ.
- Projects without questionnaire texts: unchanged.
- Draw.io projects: unchanged.

## 3. Example

```json
{
  "code": "danger_n",
  "display": "Danger sign warning",
  "designation": [
    { "language": "en",
      "use": { "system": "https://tricc.org/CodeSystem/designation-use", "code": "q-display" },
      "value": "**The reported symptom is a danger sign**",
      "extension": [{ "url": "https://tricc.org/StructureDefinition/designation-doc",
                      "valueString": "{\"type\":\"doc\",\"content\":[…bold + textStyle color red…]}" }] }
  ]
}
```

- XLSForm (ODK) label: `**The reported symptom is a danger sign**`.
- CHT label: `<span style="color: red">**The reported symptom is a danger sign**</span>`.
- In CQL and the data dictionary the concept reads "Danger sign warning".

## 4. Out of scope

- Texts scoped to one intervention (`designation-intervention`) or to a flavour
  (`designation-flavour`): not read (see Open questions).
- Renaming `${…}` in translated texts to export names (translations keep the names as written).
- Moving activity and intervention titles out of YAML.

---

# Part II — Technical specification

## 1. Codes-only YAML (done, 9676af2)

A text-bearing node or option with no `label` / `hint` / `help` takes them from its concept:
the explicit `concept`, else the node `name`, looked up with `find_concept` (CodeSystem key, url,
id or name). Not for `NO_CONCEPT_TEXT_TYPES`. Pinned by `tests/test_yaml_concept_texts.py`.

## 2. Questionnaire text `q-display`

**`converters/datadictionnary.py`**

- `DESIGNATION_USES["q-display"] = ("https://tricc.org/CodeSystem/designation-use", "q-display")`;
  `designation_use` returns `"q-display"`.
- `find_designation` returns only **unscoped** designations (`is_unscoped`: no
  `designation-intervention` and no `designation-flavour` extension), as the frontend's
  `isUnscoped`.
- `concept_text(concept, "q-display", lang, default)`: the q-display value when it is not
  blank, else `concept_text(..., "display", ...)` (the display designation in that language,
  `concept.display` for the default language).
- `concept_display_text(concept, "q-display", lang, default)`: the same with the formatted text:
  a q-display with a value or a document (`_has_text`) goes through `designation_text`
  (`designation-doc`, else the old `designation-message` tree, else `value` as Markdown), else
  the display.

**Readers**

| Where | Change |
|-------|--------|
| `strategies/input/yaml.py` `TEXT_FIELD_USES` | `label` → `q-display`; `_concept_texts` (nodes, options, groups) reads it in the default language |
| `serializers/xls_form_translations.py` `NODE_TEXT_USES` | `label` → `q-display`, for survey and choices rows |
| `xls_form_translations._designation` | `concept_display_text` for every use; a document is rendered with `serialize_injection_for_js_text(text, colour=…)` (CHT keeps colours, #201; hints never), else the value; `help_body` through `extract_help_title(text, colour)` |
| `strategies/input/param_build.py` `render_concept_text` | an option named in a block text reads its `q-display` |
| `strategies/output/fhir_form.py` | `_plain_text` and `_concept_translations` for `item.text`, answer options and groups read `q-display` |

hint and help are read per language from their own designations (default language by
`_concept_texts`, others by `_designation`); d76bf11 writes them for the default language.

## 3. Formatted text

Superseded by `feature/20261120-prosemirror-display-text.md`: the formatted text is the
`designation-doc` ProseMirror document (`designation_text`), the `designation-message` tree is
read only, and colour is a `textStyle` mark. The old JSON tree codec and parity fixtures of this
section are dropped.

## 4. Tests

`tests/test_yaml_q_display.py`:

- q-display wins over display for a question, a select and an answer;
- an intervention-scoped q-display is not read;
- a formatted q-display: ODK label `**Danger** sign`, CHT label
  `<span style="color: red">**Danger**</span> sign`;
- translations: an empty French q-display falls back to the French display; hint and help per
  language; option labels per language; formatted q-display per language with colour on CHT.

Existing `tests/test_yaml_concept_texts.py` (display only) unchanged.

## 5. Acceptance

- A concept with only a display gives the same forms as before.
- Full suite green.

---

## Open questions

1. Intervention-scoped and flavour texts: **deferred**. The frontend no longer reads
   intervention-scoped texts (`20261207-concept-language-tabs.md`); flavours need the node's
   flavour code in the YAML, which `tricc_oo` does not read yet. Until then both are ignored.
2. Renaming `${…}` in translated texts: **deferred** (unchanged behaviour, a3ad036).

## Decisions

- 2026-12-18: forms show the `q-display` designation in each language, falling back to
  `display` when it is missing or empty; hint and help per language; formatted text from
  `designation-doc` (else `value` as Markdown, the `designation-message` tree read only); for
  nodes and select options, default language and translations. (Patrick, in conversation)
