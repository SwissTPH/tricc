# Output options in the capability statement, and the interventions an output covers

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented (2026-12-17; approved 2026-12-17, RFC #197) |
| **RFC**           | #197 |
| **Branch target** | `feature/output-options` → `develop` |
| **Scope**         | `tricc_oo/lang` (`statement.schema.json`, `errors.json`), `capabilities/*` (statements), `tricc_oo/converters/capabilities.py`, `tricc_oo/runner.py`, `tricc_oo/models/project_config.py`, `@tricc/test-data` (vectors) |
| **Related**       | `feature/20261125-output-capabilities.md` (the statements). `feature/20261216-opensrp-app-id.md` (`outputs.opensrp.app_id`, the first output option). SwissTPH/tricc-frontend#159 (choosing the outputs in DrawTRICC, which reads these options). |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Business description

### The problem

An output can have settings. Today there is one: the OpenSRP app id, `tricc.yaml`
`outputs.opensrp.app_id`. Only the Python code of that output knows what the setting is, what
values it accepts and what its default is. DrawTRICC cannot show the setting or check it, so an
author learns about a wrong value only when the export fails.

Every output also builds every intervention of the project. A project whose health-facility
intervention is meant for CHT health facility, and whose community intervention is meant for CHT,
builds both for both outputs today, then throws half of the result away.

### What changes for an author

- The capability statement of an output describes the output's options: their names, what they
  mean, the values they accept and their defaults. DrawTRICC shows them as a form; tricc_oo
  checks them at load, with the same rules and the same error.
- Every output has an `interventions` option: the interventions it builds. Without it, an
  output builds all of them, as today.

```yaml
output_strategies: [XLSFormCHTStrategy, XLSFormCHTHFStrategy, OpenSRPStrategy]
outputs:
  cht:
    interventions: [community]
  cht_hf:
    interventions: [facility]
  opensrp:
    app_id: [bkm, cdss]          # interventions absent: all of them
```

### Out of scope

- Options that change per intervention.
- Choosing the outputs in the editor (the tricc-frontend RFC).

---

## Part II — Technical specification

### 1. Design

**1.1 Statement `options`** (`tricc_oo/lang/statement.schema.json`, so it is published in
`@tricc/lang`). A new optional field:

```json
"options": {
  "key": "opensrp",
  "description": "Settings of the OpenSRP output.",
  "schema": {
    "type": "object",
    "properties": {
      "app_id": {
        "description": "The app id(s) the bundles are tagged for: one id, a comma-separated list, or a list (letters, digits, '.', '_', '-').",
        "default": "cdss",
        "oneOf": [
          { "type": "string", "pattern": "^[A-Za-z0-9._-]+( *, *[A-Za-z0-9._-]+)*$" },
          { "type": "array", "items": { "type": "string", "pattern": "^[A-Za-z0-9._-]+( *, *[A-Za-z0-9._-]+)*$" }, "minItems": 1 }
        ]
      }
    }
  }
}
```

- `key` names the `tricc.yaml` `outputs` block the strategy reads: lowercase letters, digits and
  `_`.
- `schema` is a JSON Schema (draft 2020-12) of that block, with `description` and `default` on
  each property. It does not set `additionalProperties`; the common options are added to it
  (§1.2).
- Through `extends`, a child statement replaces its parent's `options` as a whole; a child
  without `options` has its parent's. A child does not share its parent's `outputs` block: every
  TRICC statement has its own `options`, so CHT and CHT health facility each read their own.
- The `app_id` pattern accepts a comma-separated list, as `OpenSRPStrategy` and `--app-id bkm,cdss`
  already do.

**1.2 The common options.** `statement.schema.json` `$defs.output_options` holds the options
every output has. Both tricc_oo and DrawTRICC merge it into each output's schema, and a
statement does not repeat it. For now it holds one option:

```json
"interventions": {
  "description": "The interventions this output builds; absent: all of them.",
  "type": "array",
  "items": { "type": "string" },
  "minItems": 1,
  "uniqueItems": true
}
```

A strategy without its own options still gets a `key`, so that `interventions` can be set:
`options: { "key": "fhir" }`.

**1.3 The statements.** Each TRICC statement gets an `options` field and a minor version, with
a CHANGELOG entry for each:

| Statement | Key |
| --------- | --- |
| xlsform | `xlsform` |
| xlsform-cdss | `cdss` |
| xlsform-cht | `cht` |
| xlsform-cht-hf | `cht_hf` |
| fhir | `fhir` |
| opensrp | `opensrp`, with `app_id` (default `cdss`) |
| html | `html` |
| dhis2 | `dhis2` |
| openmrs | `openmrs` |

**1.4 Check at load** (`tricc_oo/converters/capabilities.py`, new `check_output_options`). For
each output strategy built that has an active statement with `options`:

- `outputs.<key>` is validated with `jsonschema`, which is already a dependency, against the
  statement's schema merged with `$defs.output_options`. A failure is `E_OUTPUT_OPTIONS`, giving
  the key, the path and the reason, and the build stops.
- An id in `interventions` that the project does not have is `E_OUTPUT_OPTIONS` too.
- A block in `outputs` that no output being built reads is an `I_OUTPUT_OPTIONS_UNUSED` info. It
  is given only when every output being built has a statement with `options`: an output built
  without one may read any block.
- An output with no statement is not checked, as with `W_OUTPUT_NO_STATEMENT`.
- `OpenSRPStrategy` keeps its own `app_id` check. `--app-id` still replaces the value before the
  check runs.

**1.5 Interventions per output** (`tricc_oo/runner.py`, `run_project_build`).
`build_grouped_jobs` is unchanged. Inside the loop over the output strategies, an intervention
is skipped when that strategy's `outputs.<key>.interventions` is set and does not list it.

- The log says `<strategy>: skips <id> (outputs.<key>.interventions)`.
- The output folders (`resolve_output_dir`) are unchanged.
- Shared concepts (`required_intervention_concepts`) are computed from the interventions that
  are built.
- The key of a strategy comes from its statement. A strategy with no statement has no key, so
  it builds all interventions.
- In a project without `interventions`, setting the option is `E_OUTPUT_OPTIONS` ("the project
  has no interventions").
- The load-time capability check (`check_project`) runs once per intervention, with the first
  output that builds it (it ran with the first output only, which may now skip it).
- A follow-up built for an output that skips its parent is not linked to it, with a warning
  (`<strategy>: follow-up 'x' is built without its parent 'y'`); it was an error.

**1.6 Messages** (`tricc_oo/lang/errors.json` `messages`, shared with DrawTRICC as in #139):
`E_OUTPUT_OPTIONS`, `I_OUTPUT_OPTIONS_UNUSED` (the first `info` severity) and `E_OUTPUT_NONE`,
each with `fix.export` / `fix.editor`, and `message_cases` vectors. This is a minor version of
`@tricc/lang` (1.3.0).

### 2. Validation and errors

| Code                      | Severity | When |
| ------------------------- | -------- | ---- |
| `E_OUTPUT_OPTIONS`        | error    | `outputs.<key>` does not fit the schema; an unknown intervention id |
| `I_OUTPUT_OPTIONS_UNUSED` | info     | a block in `outputs` that no built output reads |
| `E_OUTPUT_NONE`           | error    | `output_strategies: []` and no `-O` |
| `W_OUTPUT_NO_STATEMENT`   | warning  | unchanged |

### 3. Tests

- **`tests/test_output_options.py`:**
  - the schema accepts every statement;
  - `options` is replaced through `extends`;
  - the common options are merged in;
  - `app_id: "bad id"` fails, and `[bkm, cdss]` passes;
  - `interventions: [nope]` fails;
  - `interventions` in a project without interventions fails;
  - an unused block gives the info.
- **Runner:** a project with interventions `community` and `facility`, built for CHT and
  CHT health facility, each limited to one, gives one folder per pair actually built and
  nothing for the others.
- **`@tricc/test-data`:** `data/output_options_vectors.json`, a list of (statement, `outputs`
  block, interventions, expected codes), run by tricc_oo here and by DrawTRICC with `ajv`.
- `tests/test_lang_package.py`: the new messages render for both surfaces.

### 4. Phases

1. The schema (`options`, `$defs.output_options`), the messages, the statements, the check at
   load, and the vectors. Publish `@tricc/lang`, the statements and `@tricc/test-data`.
2. `interventions` in the runner.

---

## Decisions

- 2026-12-17:
  - An explicit `output_strategies: []` stops the build with `E_OUTPUT_NONE` ("no output chosen;
    tick one in DrawTRICC or pass -O"). An absent key still builds `XLSFormCHTStrategy`.
  - `outputs` is keyed by a short `key` per statement (`cht`, `cht_hf`, ...), as `opensrp`
    already is.
  - The options description and JSON Schema live in the statement. They are validated with
    `jsonschema` here and `ajv` in DrawTRICC, using shared vectors.

- 2026-12-17 (implementation, spec edits):
  - `app_id` accepts a comma-separated list (`bkm, cdss`): the spec's pattern rejected what
    `OpenSRPStrategy` and `--app-id bkm,cdss` accept.
  - `E_OUTPUT_NONE` is an `errors.json` message too.
  - `I_OUTPUT_OPTIONS_UNUSED` only when every output built has a statement with `options`.
  - A child statement without `options` has its parent's (tricc-frontend#159 §3 "inherited
    through `extends`").
  - The vectors compare the distinct codes (validators report a different number of errors).
  - Phase 2: the capability check runs with the first output that builds each intervention; a
    follow-up whose parent the output skips is built unlinked, with a warning.

## Open questions

None.

