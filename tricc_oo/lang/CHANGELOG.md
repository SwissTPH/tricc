# tricc-lang changelog

The version in `VERSION` covers the whole folder; it is bumped on any change to any file in it,
an upstream grammar update included. `package.json` carries the same version
(`tests/test_npm_packages.py` checks it); the package is published to npm as `@tricc/lang`.

## 1.8.0 (2026-12-27)

Shared capability and output messages (feature/20261125-output-capabilities.md §2.1, decision of 2026-12-27).
Additive for a reader of this package.

- `errors.json` `messages` and `message_cases` (export and editor surfaces) for `E_OUTPUT_UNSUPPORTED`,
  `W_OUTPUT_LIMIT`, `E_CAPABILITY_FILE`, `E_CAPABILITY_EXTENDS`, `W_CAPABILITY_EXTENDS`, `W_CAPABILITY_LANG`
  and `E_OUTPUT_UNKNOWN` (a block's `outputs`). tricc_oo renders these codes from here; DrawTRICC shows the
  same texts. `W_OUTPUT_NO_CAPABILITIES` and `W_OUTPUT_NO_STATEMENT` stay in tricc_oo (plugin developers, export
  only).
- Grammars, `functions.json`, `tables.json`, `meaning.json` and `statement.schema.json` unchanged; the
  generated parsers only carry the new version in their header.

## 1.7.0 (2026-12-27)

Dispatch amendment (feature/20261224-dmn-dispatch.md, decisions of 2026-12-27; SwissTPH/tricc#207,
SwissTPH/tricc-frontend#180), merged from `feature/dmn-dispatch`, where it was numbered 1.5.0 (never
published); renumbered above this branch's 1.5.0 (function registry) and 1.6.0 (statements from code).

- `functions.json`: the static function `Output()` is renamed `OutputStrategy()` (the output key,
  same value), declared in the function registry (`tricc_oo/lang/functions.py`). There is no alias:
  `Output()` was never released, and it is now an unknown function. Its `doc` key follows the name
  (`cql_function.OutputStrategy.docs`, in `texts/en.json`).
- `errors.json`: `W_DISPATCH_FIRST` is removed with its message cases: a dispatch with two targets or more
  chosen on the device, on an output without `runtime_segment_dispatch`, now inlines every target (kind
  `inline`) instead of using the first row. The `E_STATIC_UNRESOLVED` hint names `OutputStrategy()`.
- Grammars, `tables.json`, `meaning.json` and `statement.schema.json` unchanged; the generated parsers
  only carry the new version in their header.

## 1.6.0 (2026-12-26)

The capability statements are generated from the output strategy classes
(feature/20261226-statements-from-code.md, SwissTPH/tricc#210). Additive for a reader of this package.

- `statement.schema.json`: a statement lists everything and may keep `extends` as information only (the
  built-in statements are now flattened); `add` / `remove` stay for a statement a project writes itself
  and still require `extends` and no lists. A statement with any list must have `contexts`,
  `operators` and `functions`. New optional `description_key` (`output.<options.key>.description`), and
  a `description_key` next to each `options.schema` property description
  (`output.<options.key>.option.<path>`). The `$defs.contexts` and `$defs.features` enums are written
  from the Python `Context` and `Feature` enums by `scripts/gen-lang.py` (same names).
- `texts/en.json`: the capability texts, `capability.feature.<name>`, `capability.context.<name>`,
  `output.<key>.description`, `output.<key>.option.<path>`.
- Grammars, `functions.json`, `tables.json`, `meaning.json` and `errors.json` unchanged; the generated
  parsers only carry the new version in their header.

## 1.5.0 (2026-12-26)

The function catalogue is generated from code, with docs (feature/20261226-function-registry.md,
SwissTPH/tricc#209, SwissTPH/tricc-frontend#189). Additive.

- `functions.json` is now written by `scripts/gen-lang.py` from the function registry
  (`tricc_oo/lang/functions.py`); CI fails when it is not up to date. Same entries as 1.4.0, plus an
  optional `doc` key: the translation key of the function's description (`cql_function.<name>.docs`), on
  the patient readers (`AgeInYears`, `AgeInMonths`, `AgeInDays`, `GetPatientValue`), `Output`,
  `HasCapability`, `OutputOption`, `DMN`, `DMNFirst`, `DMNList`, `DrugDosage` and the date helpers
  (`Today`, `Now`, `FormatDate`, `ToDate`, `DateTimeToDecimal`). The `description` mentions it.
- `texts/en.json` (new): the English text of every translation key, the functions' common texts and the
  outputs' own texts (`cql_function.<name>.docs.<output key>`, named by the capability statements'
  `function_docs`). A translation is later a `texts/<lang>.json` with the same keys, English as fallback.
- `statement.schema.json`: an optional `function_docs` field (`[{key, functions}]`), the output's own
  texts about the functions it writes.
- Grammars, `tables.json`, `meaning.json` and `errors.json` unchanged; the generated parsers only carry the
  new version in their header.

## 1.4.0 (2026-12-24)

Intervention segments and dispatch (feature/20261224-dmn-dispatch.md, SwissTPH/tricc#207,
SwissTPH/tricc-frontend#180). Additive.

- `functions.json`: the static functions `Output()`, `HasCapability(name)` and `OutputOption(path)`
  (`operator: null`, `reads: none`), marked with the new optional key `static: true`: export settings,
  one value per output, folded at load wherever they appear.
- `statement.schema.json`: `$defs.features` adds `runtime_segment_dispatch` (the output writes a choice at
  run time between segments).
- `errors.json`: `messages` `E_SEGMENT_ENTRY`, `E_SEGMENT_PROCESS` (custom processes of
  `tricc.yaml` `processes:` included), `E_SEGMENT_MIXED`, `E_SEGMENT_PROCESS_FULL`,
  `E_DISPATCH_TABLE_UNKNOWN`, `E_DISPATCH_TARGET_UNKNOWN`, `E_DISPATCH_TABLE_IN_EXPRESSION`,
  `E_DISPATCH_HIT_POLICY`, `E_DISPATCH_NO_MATCH`, `E_DISPATCH_INPUT_UNBOUND` (an unbound dispatch input
  whose column has no concept), `E_DISPATCH_KIND`, `E_DISPATCH_ARGS` (also an `args.<param>` value for a
  parameter the target does not declare), `E_STATIC_UNRESOLVED`, `E_DISPATCH_NODE_UNSUPPORTED`,
  `W_DISPATCH_FIRST`, `W_DISPATCH_PROVIDES`, `I_DISPATCH_RESOLVED`, `W_ACTIVITY_ID_DUPLICATE` (two files
  define one activity id), with `fix.export` / `fix.editor` and `message_cases` for both surfaces.
  DrawTRICC's pending messages are copied from these, unchanged.
- Grammars, `tables.json` and `meaning.json` unchanged; the generated parsers only carry the new version
  in their header.

## 1.3.0 (2026-12-17)

Output options (feature/20261217-output-options.md, SwissTPH/tricc#197, SwissTPH/tricc-frontend#159).
Additive.

- `statement.schema.json`: an optional `options` field (`key`, the `tricc.yaml` `outputs` block the
  strategy reads; `description`; `schema`, a JSON Schema of that block) and `$defs.output_options`,
  the options every output has (`interventions`: the interventions it builds), merged into each
  statement's schema by tricc_oo and DrawTRICC.
- `errors.json`: `messages` `E_OUTPUT_OPTIONS`, `I_OUTPUT_OPTIONS_UNUSED` (the first `info`
  severity) and `E_OUTPUT_NONE`, with `fix.export` / `fix.editor` and `message_cases` for both
  surfaces.
- Grammars, `functions.json`, `tables.json` and `meaning.json` unchanged; the generated parsers
  only carry the new version in their header.

## 1.2.0 (2026-12-16)

Decision-table facts that tricc_oo and the editor each kept in code (fix/20261216-builtin-tables-lang.md,
SwissTPH/tricc#139, SwissTPH/tricc-frontend#103). Additive.

- `functions.json`: `table` (`decision` / `growth`) on the param holding a table id (`DMN`,
  `DMNFirst`, `DMNList`, `DrugDosage`; `Zscore`, `Izscore`, `ZScore`, `iZScore`); `lms: true` on
  the z-score functions; `alias_of: "DMN"`, `binds: ["table", "age", "weight"]` on `DrugDosage`;
  the z-score param `age` is renamed `x` (it is a length / height for `wfl` / `wfh`).
- `tables.json` (new): the built-in WHO growth tables `wfa`, `wfl`, `wfh`, `lhfa` (`lfa`, `hfa`),
  `bfa` (`bmi`), `hcfa`, `acfa`, `tsfa`, `ssfa`: inputs (`sex` codes `male` / `female`, what `x`
  reads), outputs `l`, `m`, `s`, source. No rows (GPL-3 data, `tricc_oo/data/anthro`).
- `errors.json`: `messages` `E_DMN_TABLE_UNKNOWN`, `W_DMN_TABLE_BUILTIN`, `E_DMN_LMS_COLUMNS` (text,
  `fix.export` / `fix.editor`, hints by function name or table kind) and the rendered
  `message_cases` vector.

## 1.1.0 (2026-12-04)

Changes since 1.0.0 as pinned by tricc-frontend (tricc `12ef4e00`); the first two were made
under `1.0.0` without a bump.

- `functions.json`: `Retrieve(code, window?, field?)` (`reads: history`, not foldable).
- `feel/cells.json`: 2 string-cell vectors with an escaped quote (`'it\'s'`,
  `'it\'s "x"'`).
- `statement.schema.json`: the capability statement JSON Schema joins the package (moved from
  `tricc_oo/data/capabilities/`; content unchanged), so one package serves the grammars, the
  catalogue and the schema the statements' `lang` range refers to.
- `package.json`: the folder is the npm package `@tricc/lang` (MPL-2.0, no dependencies).
- Grammars, `errors.json` and `meaning.json` unchanged.

## 1.0.0 (2026-11-25)

- CQL: upstream HL7 `cql.g4` / `fhirpath.g4` tag `v5.7.0`, untouched; TRICC profile
  `tricc_cql.g4` (entry `triccExpression`, `not in`, `{{placeholders}}`; no retrieve, query,
  union / intersect / except, indexer, member invocation, unit, plural precision).
- `errors.json`: named messages for the constructs outside the profile.
- `functions.json`: the function catalogue (operators, arguments, `reads`, `foldable`), including
  the decision-table calls `DMN`, `DMNFirst`, `DMNList`.
- `meaning.json`: the meaning rules both sides test (references, texts, expression arguments,
  `'text'` ↔ FEEL `"text"`).
- FEEL: upstream KIE `FEEL_1_1.g4` release `10.2.0`, untouched; `tricc_feel.g4` (lexer, with
  `TriccText`), `TriccFeelParser.g4` (decision-table cells), `cells.json`.
