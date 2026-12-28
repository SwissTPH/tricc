# Expression languages and output capabilities

## The shared expression languages (`tricc_oo/lang/`)

TRICC reads CQL (calculations, conditions, block arguments) and FEEL (decision-table cells) with
grammars shared with the editor (tricc-frontend), in one versioned folder, `tricc_oo/lang/`
(`VERSION`, `CHANGELOG.md`):

- `cql/`: the HL7 CQL grammar (tag `v5.7.0`, untouched) and TRICC's profile `tricc_cql.g4`.
  The profile adds `x not in y` and `{{placeholders}}`, and leaves out what a form cannot run:
  queries, retrieves (`[Observation]`), `union` / `intersect` / `except`, indexers (`x[0]`),
  member access (`x.member`, `x.f()`), units (`5 'mg'`, `3 days`) and plural precisions
  (`years between`). Each is refused with a named message (`errors.json`, `E_CQL_PROFILE`).
- `feel/`: the Apache KIE FEEL lexer (release `10.2.0`, untouched) and TRICC's cell parser
  (`TriccFeelParser.g4`); `cells.json` is the shared test vector.
- `functions.json`: the function catalogue (arguments, result, what each reads: `patient`,
  `encounter`, `history`, `context`, whether the build may fold it, and `doc`, the translation key of
  its description in `texts/en.json`). It is generated from the registry `tricc_oo/lang/functions.py`
  by `scripts/gen-lang.py` (feature/20261226-function-registry.md); never edit it by hand. A call to a function
  outside it, the project libraries and the decision-table aliases is `W_CQL_UNKNOWN_FUNCTION`.
- Result types: an `if` / `case` takes the type of its result branches. Branches of different
  types (`then false else 'Low'`) are an import error, `E_CQL_MIXED_BRANCH_TYPES`; a `null`
  branch, a node, and a call whose definition declares no type (a table output without `type:`,
  an undeclared function) do not count (`fix/20261209-mixed-branch-types.md`).
- XLSForm `number()` cast: a numeric calculate is written `number(…)` only when its value cannot
  be empty. A call (decision table, function, native) and an `if` / `case` with a `null` or call
  branch, or no `else`, can be: they are written as is, since `number('')` is NaN
  (`fix/20261209-mixed-branch-types.md` §6).
- `meaning.json`: the meaning rules both sides test (`"x"` is a reference, `'x'` and a bare word
  are text, which block arguments are calculated).

The Python parsers are generated (`scripts/generate-lang-parsers.sh`, ANTLR 4.13.2, needs Java)
and committed into `tricc_oo/converters/cql/` and `tricc_oo/converters/feel/`;
`--check` fails on drift.

Project CQL libraries are standard CQL unless their opening comment says
`/* @dialect: tricc-cql@1.0.0 */` (see [CLI and inputs](cli-and-inputs.md)).

## Output capability statements

Each output publishes a capability statement, an npm package
`@tricc/capabilities-<strategy>` (folder `capabilities/` of the repository): the operators it
writes and where (`form`; FHIR: `inline` = FHIRPath, `library` = CQL), the catalogue functions,
the retrieval and prefill contexts, data types, features (`decision_table_calls`) and limits.
A statement may extend another (CHT extends CDSS, which extends XLSForm; OpenSRP extends FHIR).

A project lists the statements it loaded in `tricc.yaml`:

```yaml
capabilities:
  - package: "@tricc/capabilities-fhir"
    version: 1.0.0
    source: npm            # npm | github | file
    registry: https://registry.npmjs.org
    file: capabilities/@tricc/capabilities-fhir@1.0.0.json
    sha256: …
    active: true
```

The build reads only the copies in the project folder (`file`, checked by `sha256` and the
schema), never the network. After the project is loaded, before the walk, every expression,
decision-table call, retrieval and prefill node is checked against each **active** statement:

| Code                    | Meaning                                                                    |
| ----------------------- | -------------------------------------------------------------------------- |
| `E_OUTPUT_UNSUPPORTED`  | a node uses a construct the output cannot write; the build stops          |
| `W_OUTPUT_LIMIT`        | over a limit the output has a fallback for (a long table written inline)  |
| `W_OUTPUT_NO_STATEMENT` | an output to build has no active statement: it is built unchecked         |
| `E_CAPABILITY_FILE`     | a listed file is missing, fails the schema or its `sha256`                |
| `E_CAPABILITY_EXTENDS`  | the parent statement is neither loaded nor declared by an output of this TRICC, or a loaded parent's version is out of range |
| `W_CAPABILITY_EXTENDS`  | the parent is not loaded, so the statement its output declares in code is used, and that version is out of range |
| `W_CAPABILITY_LANG`     | the statement names a `@tricc/lang` range that excludes this TRICC        |

`W_OUTPUT_LIMIT` reads the statement's `limits.inline_decision_table_rows` (FHIR declares 50; an
output that declares none has no limit). It is checked where the output writes a table inline:
every call when the output has no `decision_table_calls`; otherwise a call in CQL, a `DMNList`
call, and a table of at most `decision_table_max_inline_rows` rows in FHIRPath.

For FHIR, a condition is checked in the `inline` context (FHIRPath; without the operator the export
only warns and drops the condition), a calculation in either context (the writer picks FHIRPath
or CQL). The check does not know which calculations the export later prunes as unused.

A loaded but inactive statement is not checked; with no active statement nothing is checked.
Export keeps its own errors for anything the check misses.

### Output options

A statement's `options` (`key`, `description`, `schema`) describe the `tricc.yaml`
`outputs.<key>` block its strategy reads (feature/20261217-output-options.md). The options every
output has, `statement.schema.json` `$defs.output_options` (today `interventions`), are merged
into each schema; a child statement's `options` replace its parent's as a whole, and a child
without `options` has its parent's. At load, for each output built that has an active statement
with `options`, the block is validated with `jsonschema` (DrawTRICC uses `ajv` and the same
vectors, `@tricc/test-data` `data/output_options_vectors.json`):

| Code                      | Meaning                                                                        |
| ------------------------- | ------------------------------------------------------------------------------ |
| `E_OUTPUT_OPTIONS`        | `outputs.<key>` does not fit its schema, or `interventions` names an id the project does not have (or the project has no interventions); the build stops |
| `I_OUTPUT_OPTIONS_UNUSED` | a block in `outputs` no output being built reads (given only when every output built has a statement with `options`) |
| `E_OUTPUT_NONE`           | `output_strategies: []` and no `-O`                                            |

`interventions` limits what an output builds: the runner skips the other interventions for that
output (`<strategy>: skips <id> (outputs.<key>.interventions)`). A strategy with no active
statement has no key and builds every intervention. `--app-id` replaces
`outputs.opensrp.app_id` before the check; `OpenSRPStrategy` keeps its own `E_OPENSRP_APP_ID`.
