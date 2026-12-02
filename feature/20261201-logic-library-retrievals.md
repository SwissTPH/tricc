# Retrievals read from a CQL library (`define "#code"` with `@retrieval.*` tags)

| Field             | Value |
|-------------------|-------|
| **Status**        | Approved (2026-12-01, SwissTPH/tricc-frontend#79) |
| **Branch target** | `feature/logic-library-retrievals` → `feature/calculate-functions` (SwissTPH/tricc#110) → `develop` |
| **Scope**         | `converters/cql_library`, `converters/retrieval`, `converters/datadictionnary`, `visitors/calls` (`check_project_calls`), `strategies/input/base_input_strategy` (`load_libraries`), `models` |
| **Related**       | Mirror (phase 4) of `../tricc-frontend/feature/20261201-calculate-functions.md` (RFC SwissTPH/tricc-frontend#79, the format, authoritative). Extends `feature/20261109-project-retrievals.md` (the retrieval dictionary, still read) and builds on `feature/20261125-calculate-functions.md` (the library tags, `@param.<name>: … retrievals=#a,#b`). |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Business description

### The problem

A retrieval (data that exists before the consultation, used in logic as `"#age_months"`) is
described today in a CodeSystem, the retrieval dictionary, next to the concepts. It says how a
value is obtained, not what it means. The editor now shows functions and retrievals together on
a Logic tab and saves both in the project's logic library, a CQL file. The build must read
retrievals from there.

### What changes for an author

- A retrieval can be written in any library of the project (`tricc.yaml` `libraries`), as a
  named expression whose name starts with `#`, with tags that say what it reads: where, which
  function, which concept, how far back. The editor writes them; an author can also write one
  by hand.
- The build gives the same result as with the retrieval dictionary. Projects that still have a
  retrieval dictionary build as before. A retrieval in both places is an error.
- The label of a retrieval (and its translations) is the concept with the same code in the
  calculate dictionary.
- A tag that names a concept (what a retrieval reads, a function parameter's fallback) gives its
  code, or its dictionary and code when the code alone could name another concept.

### Out of scope

- Writing the library (the editor writes new retrievals there; it does not move an existing
  retrieval dictionary, which stays and is read as before).
- Changing what a retrieval reads or how each output writes it (feature/20261109-project-retrievals.md).

---

## Part II — Technical specification

### 1. The format

```cql
/*
 * @retrieval.context: history
 * @retrieval.function: Latest
 * @retrieval.reads: weight
 * @retrieval.period: P30D
 */
define "#prev_weight":
  ValueAsDecimal(First((("HistoryObservations") O where ObservationHasCode(O, 'weight') and (O.effective as FHIR.dateTime).value >= Now() - 30 days sort by (effective as FHIR.dateTime).value desc)).value)
```

| Tag | Dictionary equivalent | Value |
| --- | --------------------- | ----- |
| `@retrieval.context` | property `context` | `patient`, `facility`, `practitioner`, `location`, `encounter`, `history`, `custom` (default `custom`) |
| `@retrieval.function` | property `function` | a catalogue code (`Latest`, `LatestDate`, `Dosage`, `AgeInYears`, …, all of `RETRIEVAL_FUNCTIONS`); absent: the context's default |
| `@retrieval.reads` | property `reads` (Coding) | a concept: `code` or `system\|code` (below) |
| `@retrieval.period` | property `period` | ISO-8601 duration; ignored outside `encounter`, `history`, `custom` |
| `@retrieval.cql` | `retrieve-expression` `text/cql` | `custom` only: the CQL as written, kept when it has `{{code}}` / `{{period}}` |
| `@retrieval.xlsform` | `retrieve-expression` `text/x-xlsform` | `custom` only |

- The **tags are the source of truth**. The body is what `FHIRStrategy` writes for the
  retrieval in its Helper library, with the records define it reads inlined, on one line
  (`populate_helper.retrieval_library_body`): the Helper define reads a shared
  `"#weight@P30D:records"` define, which a logic library cannot hold (a `#` define is a
  retrieval). So the file is a complete, standard CQL library; the build does not read it,
  except as a `custom` retrieval's CQL when there is no `@retrieval.cql`. A placeholder is not standard CQL: the
  editor fills `{{code}}` / `{{period}}` in the body, or writes `null` when it cannot.
- A tag value is one line (the CQL tag reader joins continued lines with a space).
- **A concept in a tag** (`@retrieval.reads`, and `@param.<name>: fallback=` of
  `feature/20261125-calculate-functions.md`) is `code` or `system|code`: the system is a
  CodeSystem key, url, id or name, the code follows the last `|`
  (`datadictionnary.split_concept_ref`). A bare code is the first CodeSystem that holds it
  (`lookup_codesystems_code`); with a system, only that CodeSystem is searched
  (`find_concept_in_system`). The editor writes the code alone when it is in the default or the
  calculate dictionary and in no other, else `url|code`.
- The label is the calculate-dictionary concept with the same code (`display`, designations).
- `tests/data/retrieval_cql_vectors.json` holds body vectors shared with the frontend
  (`packages/core/src/terminology/__vectors__/retrieval-cql.json`); both test suites check them.

### 2. Reading

- `cql_library.parse_cql_library` skips `define "#…"` (they are not calculates; a `#` name was
  an error before). `parse_cql_library_retrievals(text, source)` returns `{code: Retrieval}`
  through `retrieval.read_retrieval_tags(code, tags, body, source)`, which checks what
  `read_retrieval` checks for a dictionary entry.
- `BaseInputStrategy.load_libraries` fills `project.library_retrievals` (new field on
  `TriccProject`).
- `retrieval.read_project_retrievals` returns the library's retrievals (label from the
  calculate dictionary) and the retrieval dictionary's, the concept read resolved for both:
  `reads_system` becomes the url of the CodeSystem the concept is found in. All callers
  (`build_used_retrievals`, `add_retrieval`, `check_project_calls`, the decision-table input
  retrievals) go through it unchanged.
- `cql_library.parse_param_tag` returns `(fallback, fallback_system, retrievals)`;
  `CallParam.fallback_system` keeps the system as written. The call still reads the node or
  concept by its code.

### 3. Validation and errors

- `E_RETRIEVAL_TWICE`: a code twice in the libraries, or in a library and the dictionary.
- `E_RETRIEVAL_TAG`: an unknown `@retrieval.*` tag or context.
- Unknown function, function not allowed in the context, a function that needs `reads`: the
  dictionary's messages (`TriccRetrievalError`).
- `E_PARAM_RETRIEVAL_UNKNOWN` now accepts a library retrieval.
- `E_PARAM_FALLBACK_UNKNOWN`: a `system|code` fallback is looked up in that CodeSystem only
  (`check_project_calls`); the message says when no CodeSystem has that key, url, id or name.
- `reads` naming a concept that is not found (in its CodeSystem, when given) is a warning, as for
  the dictionary.

### 4. Tests (`tests/test_logic_library_retrievals.py`)

- The body vectors match `retrieval_library_body` (they include `LatestDate`, a procedure and
  the medication reads).
- `@retrieval.function` takes the functions added by `feature/20261125-populate-read-date.md` and
  `feature/20261125-populate-medication.md`; a prescription read of a concept that is not a drug
  fails as for the dictionary (`check_reads_resource`).
- Tags read back (`reads` with and without a system, `custom` with `@retrieval.cql` and without);
  each error code; a `#` define is not a library calculate.
- `reads` as `code`, `id|code` and `url|code` resolve to the CodeSystem url; a CodeSystem without
  the concept leaves it unresolved, with a warning. `@param` `fallback=system|code` is read with
  its system and checked in that CodeSystem (`tests/test_calculate_functions.py`).
- `tests/data/projects/calculate_functions_library/`: `calculate_functions` with its retrievals
  written by hand in `cql/logic.cql` (`reads` as `weight` and `demo|weight`), labels in
  `demo-calculate`, no retrieval dictionary. Its retrievals read the same as the dictionary's;
  its non-custom bodies are what FHIR writes; it builds to the same output with
  `XLSFormStrategy`, `XLSFormCHTStrategy` and `FHIRStrategy`, and, with an activity reading all
  three retrievals, the same FHIR output.
- The activities of both fixtures carry edge ids, so the editor (and
  `scripts/check-tricc-project.mjs`) can open them; the frontend's copy of
  `calculate_functions` is identical to tricc's.

### 5. Phases

1. Reading, validation, tests (this branch).

---

## Open questions

None.

## Decisions

- 2026-12-01: Tag names `@retrieval.context`, `@retrieval.function`, `@retrieval.reads`,
  `@retrieval.period`, `@retrieval.cql`, `@retrieval.xlsform`, agreed with the frontend spec
  (`@retrieval.function` added: the form edits "what" as well). Picked during the
  implementation, as the frontend spec left them "to agree with tricc"; to confirm in review.
- 2026-12-01: The retrieval dictionary stays readable; a code in both places is
  `E_RETRIEVAL_TWICE`. Picked during the implementation; to confirm in review.
- 2026-12-01: Approved for implementation with the frontend's phase 4. (@delcroip)
- 2026-12-02: The tag names are accepted as picked. (@delcroip)
- 2026-12-02: `system|code` works for a concept in general, not only in `@retrieval.reads`: every
  tag that names a concept (`@param.<name>: fallback=`, `@retrieval.reads`) accepts `code` or
  `system|code`, and the system is resolved. (@delcroip)
- 2026-12-02: No migration: retrievals were not in use yet. The editor does not move a retrieval
  dictionary into the library; new retrievals are written there, a dictionary is read as before
  (`E_RETRIEVAL_TWICE` when a code is in both). The fixture made by the frontend's move
  (`calculate_functions_migrated`) is replaced by `calculate_functions_library`, written in
  library form directly. (@delcroip)
- 2026-12-02: The YAML fixtures carry edge ids so the editor can open them (all of
  `tests/data` on `test/yaml-fixture-edge-ids`, these two here). (@delcroip)
- 2026-12-02: Merging develop (#109): the library body is the Helper define with its records
  define inlined (`retrieval_library_body`), as the Helper now reads shared records defines; the
  shared vectors are regenerated. No new `@retrieval.*` tag: #109 added catalogue functions, not
  `Retrieval` fields; `requires` belongs to interventions and activities, implied reads
  (`Retrieve('concept', window[, field])`) need no definition. Picked during the merge; to
  confirm in review.
