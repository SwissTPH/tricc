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
- 2026-12-27: the generated JSON statements are for export only. The runtime resolves a strategy's statement from its code declaration (`capabilities`, `resolve_capabilities`, its `@implements` writers), never from `capabilities/*/statement.json` or `tricc_oo/data/capabilities/*.json`; those stay as the published copies, drift-checked by `gen-capabilities`. The version, a release fact that is never generated, is the one field still read from the shipped copy (@delcroip).
- 2026-12-27: a project statement's `extends` (package + version range) resolves to the parent the project loads when it loads one (a version outside the range stays `E_CAPABILITY_EXTENDS`); otherwise to the statement an output strategy of this TRICC declares in code for that package, a version outside the range being the warning `W_CAPABILITY_EXTENDS`; any other package is `E_CAPABILITY_EXTENDS` (@delcroip).
- 2026-12-27: plugins declare `capabilities` in code; no hand-written statement is generated. #209's `add` / `remove` generation path (`statements.generate_statement`, `_delta`, `generated_files`) is removed; a registered output strategy without its own declaration logs `W_OUTPUT_NO_CAPABILITIES`, and `gen-capabilities` fails on it (`--import`) or on a `statement.json` under `--root` that no declaration writes (@delcroip).
- 2026-12-27: the capability and output messages (`E_OUTPUT_UNSUPPORTED`, `W_OUTPUT_LIMIT`, `E_CAPABILITY_FILE`, `E_CAPABILITY_EXTENDS`, `W_CAPABILITY_EXTENDS`, `W_CAPABILITY_LANG`, `E_OUTPUT_UNKNOWN`) are defined once in `@tricc/lang` `errors.json` and rendered from there by tricc_oo and DrawTRICC; `W_OUTPUT_NO_CAPABILITIES` and `W_OUTPUT_NO_STATEMENT` stay tricc_oo-only (Shared messages, below) (@delcroip).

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

### Follow-up (2026-12-27, review of #211)

- **Statements from code at run time:** `converters.capabilities.declared_statement(strategy)` (was
  `builtin_statement`, which read `tricc_oo/data/capabilities/*.json`) resolves
  `statements.code_statement(strategy)`: the flattened statement built from the class's own declaration.
  `BUILTIN_STATEMENTS_DIR` and `_builtin_statements` are gone; `statements.published_versions()` reads only the
  `version` of the shipped copies (`1.0.0` for a plugin). A strategy declared by a plugin now gets its
  statement the same way, so `HasCapability()` folds for it without a project statement; a subclass without
  its own declaration still gets none (as it gets no key). A test checks that the code statement of each
  built-in, resolved, equals the published one.
- **Unloaded parent:** `resolve_statement` asks `_declared_parent` (`statements.code_statements()`, by package id)
  for a delta statement's parent the project does not load (Decisions, 2026-12-27).
- **Plugins:** `register_output_strategy` logs `W_OUTPUT_NO_CAPABILITIES` for a class without its own
  `capabilities`; `statements.all_files` raises on a statement under the root that no declaration writes
  (`undeclared_statements`), and `gen-capabilities.py` reports it, and a plugin strategy without a
  declaration, as an error (exit 1). `dump_statement` no longer writes `add` / `remove` parts, and
  `texts()` reads only the declared strategies.

### Shared messages (2026-12-27)

The capability and output codes are written once, in `@tricc/lang` 1.8.0 `errors.json` `messages` (with
`message_cases` for the export and editor surfaces), so tricc_oo and DrawTRICC show the same text:
`E_OUTPUT_UNSUPPORTED`, `W_OUTPUT_LIMIT`, `E_CAPABILITY_FILE`, `E_CAPABILITY_EXTENDS`, `W_CAPABILITY_EXTENDS`,
`W_CAPABILITY_LANG` and `E_OUTPUT_UNKNOWN` (a block's `outputs`, feature/20261111-block-params-and-start-node.md).

- tricc_oo renders them with `lang_data.render_message(code, "export", …)`: `converters.capabilities`
  (`capability_message`, `file_error`, `extends_error`, `_unsupported`, the limit check, `load_project_statements`,
  `_declared_parent`), `runner.resolve_capability_statements`, and `models.params.output_unknown_message`
  (`Template.check_outputs`, `drawio_params._outputs`). The log keeps the `CODE: ` prefix and the same facts;
  an operator the output writes in only some contexts reads `Max in inline expressions`.
- Values: `E_OUTPUT_UNSUPPORTED` node, construct, strategy, statement; `W_OUTPUT_LIMIT` node, table, rows,
  strategy, limit, statement; `E_CAPABILITY_FILE` file, reason; `E_CAPABILITY_EXTENDS` statement, parent, range,
  reason; `W_CAPABILITY_EXTENDS` statement, parent, range, declared; `W_CAPABILITY_LANG` statement, range, lang;
  `E_OUTPUT_UNKNOWN` where, reason. A `reason` is the side's own text (a value, not shared).
- Not shared: `W_OUTPUT_NO_CAPABILITIES` and `W_OUTPUT_NO_STATEMENT` (plugin developers, export only).
  `E_TEXT_REFERENCE_UNKNOWN` (SwissTPH/tricc#217) is not part of this change.
- Tests: `tests/test_capability_declarations.py` (each shared code has both surfaces; the logged and raised texts
  equal `render_message`), and every `message_cases` entry through `tests/test_builtin_tables_lang.py`.
