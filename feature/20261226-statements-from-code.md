# Capability statements generated from the output strategy classes

| Field | Value |
| --- | --- |
| **Status** | Approved (2026-12-26, RFC #210) |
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
