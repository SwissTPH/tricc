# Capability statements generated from the output strategy classes

| Field | Value |
| --- | --- |
| **Status** | Implemented (2026-12-26, migration steps 1–3 and tricc_oo's part of step 4; RFC #210) |
| **Branch target** | `feature/statements-from-code` → `develop` |
| **Scope** | `tricc_oo/strategies/output/*` (class-level capability declarations), `tricc_oo/strategies/output/capabilities.py` (the declaration types), `scripts/gen-capabilities.py`, `capabilities/*/statement.json` and `package.json` (generated), `scripts/check-npm-packages.mjs`, `@tricc/capabilities-*` |
| **Related** | SwissTPH/tricc#209, `feature/20261226-function-registry.md` (function registry: generates the statements' `functions`, `operators`, `function_docs`); `feature/20261125-output-capabilities.md` (the statements), `feature/20261217-output-options.md` (RFC #197, `options`) |
| **RFC** | SwissTPH/tricc#210 |

## Part I — Business description

### The problem
Each output's capability statement (`capabilities/<output>/statement.json`, published as `@tricc/capabilities-<output>`) says what the output supports: its expression contexts, which stored data it can read and prefill, its question types, features, limits and settings. It is written by hand next to the Python strategy it describes, so the two can drift: a feature implemented but not declared, a setting read by the code but missing from the schema. A test checks part of it after the fact. #209 generates the function and operator parts; the rest stays hand-written.

### What changes
- Each output strategy declares its capabilities in code, on its class: what it supports, its settings (as a typed model), its limits. A strategy that extends another inherits its declaration and adds or removes what differs, as the statements already do with `extends`.
- The statements are generated from these declarations, together with #209's parts. CI fails when a generated statement is not up to date, or when its content changed without a version bump.
- Descriptions shown to authors (a feature, a context, a setting) have translation keys, like #209's docs.

## Part II — Technical specification

### 1. Declaration on the class
```python
@register_output_strategy("XLSFormCHTStrategy")
class XLSFormCHTStrategy(XLSFormCDSSStrategy):
    capabilities = Capabilities(
        key="cht",
        description="CHT app forms.",
        add=CapabilityPart(
            retrieval_contexts={"patient", "facility", "practitioner", "location", "encounter", "history"},
            populate_contexts={"patient", "facility", "practitioner", "location", "encounter", "history"},
        ),
    )
```
- `Capabilities` (frozen dataclass or pydantic model): `key`, `description`, `contexts`, `retrieval_contexts`, `populate_contexts`, `data_types`, `features`, `limits`, `options` (below), and `add` / `remove` parts applied to the parent's declaration (`extends` = the nearest parent class with a declaration).
- Names are typed: `Feature` and `Context` enums generated from `statement.schema.json` `$defs` (or the reverse: the schema's enums generated from the Python enums; open question 2), so a misspelt name fails at import.
- **Options:** a pydantic model per strategy (`class Options(OutputOptions): app_id: str | list[str] = "cdss"`); its JSON Schema (`model_json_schema()`) becomes the statement's `options.schema`, field descriptions included. The strategy reads its `outputs.<key>` block through the same model, so the schema and the code cannot differ. `OutputOptions` holds the common `interventions` option (RFC #197 §1.2).

### 2. Generation
- `scripts/gen-capabilities.py` (extending #209's): for each registered output strategy with a declaration, writes `capabilities/<dir>/statement.json` **flattened**: the full set of fields after applying the parent declarations, no `add` / `remove` (#209's `functions` / `operators` / `function_docs` included). `extends` stays as information only (the parent's package and version range, and the npm dependency in `package.json`); no reader needs it to read the statement.
- **Readers:** tricc_oo's statement loader and the editor read a published statement as it is. They keep accepting `add` / `remove` / `extends` resolution for a statement a project supplies itself (`tricc.yaml` `capabilities:`), for compatibility; that path can be deprecated later.
- **Versions:** the generator never sets the version. `check-npm-packages.mjs` already refuses a changed package without a version bump and CHANGELOG entry; it now runs after generation, on the generated files.
- **Plugins:** a plugin strategy declares the same way and generates its own statement with the script.
- `lang-drift` (or a new `capabilities-drift` job) runs the generator and fails on a difference.

### 3. Translation keys
- Descriptions get keys: `capability.feature.<name>`, `capability.context.<name>`, `output.<key>.description`, `output.<key>.option.<path>`. English texts in `tricc_oo/lang/texts/en.json` (as in #209); the statements carry the keys, the editor resolves them (English fallback).

### 4. What is not generated
`$schema`, `id` (from the directory and the key), `lang` (the `@tricc/lang` range: from `tricc_oo/lang/VERSION`, major-compatible).

### 5. Migration
1. Declarations on the built-in strategies reproducing today's statements exactly (a test compares generated and committed files, except key ordering).
2. Options as pydantic models (FHIR, OpenSRP `app_id`, the common `interventions`); the strategies read their options through them.
3. Remove the hand-written statements; the generated, flattened ones are the source; drift check on.
4. tricc-frontend and tricc_oo: drop the `extends` resolution for published statements (kept for project-supplied ones).

### Tests
Generated = committed for every built-in statement at step 1; `add` / `remove` against the parent; a misspelt feature fails at import; an option read by the code is in the schema; a plugin strategy's statement; the version-bump check on a generated change.

## Open questions

None.

## Decisions

- 2026-12-26: capabilities are declared by a class attribute (`capabilities = Capabilities(...)`) on the output strategy; the registration decorator stays as it is (@delcroip).
- 2026-12-26: Python owns the capability names (features, contexts): the schema's enums are generated from the Python enums (@delcroip).
- 2026-12-26: published statements are flattened (no `add` / `remove`); `extends` stays as information. Readers keep resolving `add` / `remove` only for project-supplied statements (@delcroip).
- 2026-12-26: approved (@delcroip).

### Implementation (2026-12-26)

- **Declaration** (§1): `tricc_oo/strategies/output/capabilities.py`. `Capabilities` and `CapabilityPart` are
  frozen dataclasses checked when made: `Feature` and `Context` are `str` enums, a data type must be a
  `TriccNodeType` name, `options` an `OutputOptions` subclass. `package` names the folder and npm suffix
  (default: the key with `-`), because the built-in folders are not the keys (`xlsform-cht-hf` for
  `cht_hf`); a package starting with `@` is a plugin's full npm name. `contexts` is not a declaration
  field: it is #209's `expression_contexts` class attribute, which the writers' contexts already use.
- **Options:** `OutputOptions` (pydantic, `extra="allow"`, the common `interventions`) and
  `OpenSRPOptions` (`app_id`: a pattern-checked text or a non-empty list, default `cdss`). FHIR has no
  option of its own today, so it keeps `OutputOptions` (no `options.schema`). The schema is
  `model_json_schema()` cleaned to what the statements wrote (no titles, `oneOf` for a value of
  disjoint JSON types, no `null` branch): the OpenSRP schema is the published one. `$defs.output_options`
  stays written in the schema; a test checks it equals `OutputOptions.common_schema()`.
- **Flattened statements** (§2): the generator applies the parents' declarations; `extends` is
  `{parent package, ^<parent major>.0.0}` and the `package.json` dependency. `package.json` is generated
  too (name, version, description, license, repository directory, files, keywords, dependencies) and is
  byte-identical to the hand-written ones. The step-1 test compares each generated statement, resolved,
  with the committed one resolved through `extends` (same lists, options, ids, versions, lang).
- **Readers:** `resolve_statement` follows `extends` only for a statement written against its parent
  (`add` / `remove`, or no lists of its own); a statement with its own lists is read as it is and its
  parent need not be loaded. The schema: `add` / `remove` still require `extends` and no lists; a
  statement with any list, or without `extends`, must have `contexts`, `operators` and `functions`.
  A project statement without a declaration under the root keeps #209's generated `add` / `remove`.
- **Translation keys** (§3): "the statements carry the keys": a `description_key` next to the statement's
  `description` (`output.<key>.description`) and next to each `options.schema` property description
  (`output.<key>.option.<path>`, a JSON Schema annotation that validators ignore). The context and feature
  names are already the last part of their keys (`capability.context.<name>`, `capability.feature.<name>`):
  no extra field. `gen-lang` writes every text into `texts/en.json`; the options' own `description`
  ("Settings of the … output") stays without a key, as it is a template.
- **Schema enums from Python** (Decisions): `gen-lang` rewrites the `$defs.contexts` and `$defs.features`
  enums of `tricc_oo/lang/statement.schema.json` from the enums (same names today); `gen-capabilities`
  copies the schema to `capabilities/`.
- **Versions** (§2): never generated; the generator keeps each statement's version and writes it into
  `package.json`. All nine statements changed (`description_key`, and four children flattened), so all
  nine are bumped **minor** (fhir 1.4.0; dhis2, opensrp, cdss, cht 1.3.0; html, openmrs, xlsform, cht-hf
  1.2.0), with `@tricc/lang` 1.6.0 (schema, texts; parser headers). Not major: a project statement that
  extends `^1.0.0` of a built-in keeps resolving, and tricc_oo reads the flattened children correctly. A
  reader that still applies `add` / `remove` to a published statement (the editor before step 4) would
  misread the flattened `xlsform-cdss`, `xlsform-cht` and `xlsform-cht-hf` 1.x (no `add` / `remove`: it
  would take the parent's lists), so tricc-frontend's step 4 should land before it takes these versions.
- **CI:** `check-npm-packages.mjs --worktree` compares the working tree with the base; the `npm-packages`
  workflow runs `gen-lang.py` and `gen-capabilities.py` first. `lang-drift`'s `generated` job checks the
  statements, their `package.json` and the schema copy.
- **Options read through the models** (step 2): the runner's `output_interventions` reads
  `outputs.<key>.interventions` through the strategy's model (an invalid block, reported by
  `check_output_options`, is read as written); OpenSRP reads `app_id` through `OpenSRPOptions`, keeping
  its error messages.
- **Not done here:** tricc-frontend's step 4 (read published statements as they are) is in that repo.
