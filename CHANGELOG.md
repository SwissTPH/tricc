# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed
- The runtime builds each output's capability statement from its code declaration (`capabilities`), not
  from the generated `statement.json` copies, which stay as the published form (#210). A project
  statement that `extends` a package it does not load resolves against the statement this TRICC declares
  for it (`W_CAPABILITY_EXTENDS` when the version is out of range; it was `E_CAPABILITY_EXTENDS`). Plugins
  declare `capabilities` in code: a registered output strategy without one logs
  `W_OUTPUT_NO_CAPABILITIES`, and `gen-capabilities.py` no longer generates `add` / `remove` for a
  hand-written statement (it fails on it).
- Output strategies dispatch operators through the `@implements` registry. A writer found only by its
  name `tricc_operation_<operator>` still works, with a `DeprecationWarning`; the base strategy's stubs that
  only raised `NotImplementedError` are gone (an unregistered operator raises the same). The generated
  operator and function lists are the published ones; only `function_docs` is new (#209).
- `PROCESS_ORDER` (`tricc_oo/visitors/utils.py`) numbers the CPG processes in hundreds: triage 100,
  emergency-care 200, registration 300, … (was 10, 20, 30), to leave room for the custom processes of
  `tricc.yaml` `processes:` (+ 10 each) and the repeated segments of one process (+ 1) (#207). The
  order of the processes is unchanged, but the values change in the FHIR / OpenSRP outputs: the
  PlanDefinition `tricc-process-order` extension, the End item values, the `ProcessOrder` /
  `SkippedProcess` CQL gates; an End without process now holds 10000 (was 1000), and a process neither
  CPG nor declared gets 1510, 1520 … (was 160, 170 …).
- A `true` / `false` literal now has the `boolean` data type (#121). A calculate whose later
  version is the literal `false` is OR-ed with its earlier versions, like any boolean calculate,
  instead of replacing them (`coalesce(false, …)`).
- An `if` / `ifs` / `case` whose result branches have different types (`then false else 'Low'`)
  is an import error, `E_CQL_MIXED_BRANCH_TYPES`, naming the node and the types (#177). It was
  typed from its first branch. A `null` branch and a call whose definition declares no type do
  not count, so `then null else 'Low'` is a text; a call is no longer typed from its first
  argument. Literals are typed `string` / `number` (`<class 'str'>` before), so an XLSForm
  calculate returning decimals is cast with `number()`, like one returning integers.
- The XLSForm family no longer casts with `number()` a numeric calculate whose value can be
  empty: a decision table or function call (inline, from an instance or a CHT `extension-lib`
  call), or an `if` / `case` with a `null` branch, a call branch or no `else` (#178).
  `number('')` is NaN; the value now stays empty. Boolean calculates are still cast.

### Fixed
- XLSForm: a select option with a condition, in an activity called more than once, only showed in
  the first instance. All instances now filter the shared choice list on one fingerprint of the
  condition, references counted by name (#188, `fix/20261216-select-option-filter-instances.md`).
- A number used as a boolean is an import warning, `W_BOOLEAN_TEST_ON_NUMBER`: `is [not] true / false`
  on an integer / decimal question or a calculate computing a number, or a relevance or diagnosis
  condition computing 1 / 0. Make it a boolean.
- FHIR / CQL: `is true` / `is false` on an integer or decimal item reads `>= 1` / `= 0`, as XLSForm;
  FHIRPath compared the number with a boolean and never matched (`fix/20261209-fhir-is-true-on-number.md`).
- FHIR: an item with a `required` expression also has `required: false`; with the expression alone
  HAPI's `getRequired()` threw and the openSRP form crashed (`fix/20261209-fhir-required-expression-value.md`).
- FHIR: a decision table larger than `decision_table_max_inline_rows` (every WHO growth chart) is
  read from a `Parameters` contained in the Questionnaire; written inline, a zscore was up to 2 MB of
  FHIRPath and the form never opened (`fix/20261209-fhir-decision-table-contained-lookup.md`).
  The lookup syntax is part of the output strategy contract (`BaseOutPutStrategy.table_call_expression`,
  `table_item_column`, `table_empty_test`, `table_not_empty_test`, abstract); `serializers/dmn_instance`
  has no output syntax, and a strategy writing tables inline declares `InlineDecisionTables`.
- FHIR / CQL: an `or` inside an `and` keeps its brackets (`a and (b or c)` was written
  `a and b or c`) (`fix/20261209-fhir-and-or-brackets.md`). The operators binding looser than `and`
  (`logic_or_operators`) and the number-as-boolean comparison (`number_truth`) are abstract in
  `BaseOutPutStrategy`, written by each strategy; HTML's `&&` now brackets an `||` operand.
- FHIR: a calculate computed only from populated data (the patient's age, populates, calculates on
  them) is not recorded; a later form computes it again instead of reading it back
  (`fix/20261209-fhir-populate-derived-not-recorded.md`).
- FHIR: a calculate `AgeInDays()` / `AgeInMonths()` / `AgeInYears()` without an argument reads the
  patient's age (`Helper.AgeInDays`…); it failed and the item read an earlier Observation instead
  (`fix/20261209-fhir-patient-age-calculate.md`).
- OpenSRP Questionnaires link their extraction StructureMap and CQL Library once: the OpenSRP
  wiring appended a second copy, which the app reads as no StructureMap, so nothing was extracted
  (`fix/20261209-opensrp-duplicate-questionnaire-extensions.md`).
- A `string` / `choice` block parameter written inside quotes in an expression field
  (`'{{after_test}}' = 'child_after_test'`) is reported at import, `E_PARAM_PLACEHOLDER`, naming
  the node, the field and the parameter (#179). The value is already a quoted literal, so it gave
  `''child_after_test''` and a confusing `E_CREATE_TASK_RELEVANCE` / CQL syntax error. Write
  `{{after_test}} = 'child_after_test'`.
- `DHIS2Strategy` is selectable by name (`-O DHIS2Strategy`) and validates its metadata file (#117)
- DHIS2 export (#136): `HIDEFIELD` rules hide when the relevance is false (they were inverted)
  and are no longer written for calculates (rejected at import); conditions on select answers
  compare the option code, which is now the option name, and yes / no questions are `BOOLEAN`;
  notes are `DISPLAYTEXT` rules or section descriptions instead of editable data elements;
  `hint` / `help` are the data element description; options reference their option set (a
  re-import emptied it); program-owned UIDs are scoped by program; a field is compulsory only
  for a static `required` without relevance, otherwise a `SETMANDATORYFIELD` rule requires it

### Added
- Capability statements generated from the output strategy classes (#210,
  feature/20261226-statements-from-code.md): each strategy declares its contexts, data types, features,
  limits and options model with a `capabilities = Capabilities(...)` class attribute;
  `scripts/gen-capabilities.py` writes every `capabilities/<dir>/statement.json` flattened (no `add` /
  `remove`; `extends` informational) with its `package.json`, and the statements carry translation keys
  (`description_key`; English in `@tricc/lang` 1.6.0 `texts/en.json`). The statement loader reads a
  flattened statement as it is and still resolves `add` / `remove` for a project's own statements. The
  runner reads `outputs.<key>.interventions`, and OpenSRP `app_id`, through the options models. CI
  generates before `check-npm-packages.mjs --worktree`. Capability packages: dhis2, opensrp, cdss, cht
  1.3.0; fhir 1.4.0; html, openmrs, xlsform, cht-hf 1.2.0.
- A function registry in code (#209, feature/20261226-function-registry.md): every CQL function is
  declared once in `tricc_oo/lang/functions.py` (`@cql_function` on its Python evaluator, or
  `register_function`), with an English `doc`; `scripts/gen-lang.py` writes `tricc_oo/lang/functions.json`
  and `tricc_oo/lang/texts/en.json` from it (`@tricc/lang` 1.5.0: `doc` translation keys, the texts, the
  statement schema's `function_docs`). Output writers are registered with
  `@implements(TriccOperator.X, context=…, doc=…)` / `@not_implemented(…)`
  (`tricc_oo/strategies/output/registry.py`), looked up through the class MRO; `scripts/gen-capabilities.py`
  writes each statement's `operators`, `functions` and `function_docs` (the output's own texts) and the
  copies in `tricc_oo/data/capabilities/`. CI (`lang-drift`) fails when a generated file is stale.
- Intervention segments and dispatch, phases 1 and 2 (#207, `feature/20261224-dmn-dispatch.md`):
  `tricc.yaml` interventions may list `segments:` (process, activity or dispatch + inputs, args) and
  tricc_oo builds the segment pages, numbered from `PROCESS_ORDER`, with stable ids; activities get
  `labels` (an old `process` is read as a label). Decision tables with an `activity` output are
  dispatch tables (`null` target, no inputs, `on_no_match`, `runtime_abstract` parsed), resolved per
  output at load; patient data leaves a run-time choice that FHIR / OpenSRP write
  (`runtime_segment_dispatch`, `@tricc/capabilities-fhir` 1.2.0) and other outputs (ODK, CHT, …)
  inline: every target is its own segment page, started by its row condition made exclusive by the hit
  policy, each with its own instance of what it reaches. Static functions `OutputStrategy()`,
  `HasCapability()`, `OutputOption()` are folded per output in any expression, from the project's
  statement or the one the output declares in code. A dispatch left with one target or nothing by
  patient data is an on / off: every output writes the row condition as the segment's relevance;
  only 2+ targets need
  `runtime_segment_dispatch`. Custom processes in `tricc.yaml` `processes:` (`after` a CPG process).
  New messages `E_DISPATCH_INPUT_UNBOUND`, `W_ACTIVITY_ID_DUPLICATE`. The resolution is tested by
  `tests/data/dispatch_vectors.json`, shared with DrawTRICC. `@tricc/lang` 1.4.0 carries the
  functions, the feature and the messages; 1.7.0 the rename to `OutputStrategy()` and the inline dispatch. A `dispatch` node in a page is refused
  (`E_DISPATCH_NODE_UNSUPPORTED`) until phases 4 and 5.
- OpenSRP package: `push-to-fhir.sh` compiles the CQL Libraries to ELM (`compile-cql.sh`,
  cql-to-elm 3.8.0 with the app engine's options) and uploads it next to the CQL, so the app no
  longer compiles them on the phone; a CQL translation error stops the upload (#172)
- `tricc.yaml` `parameters.dhis2_org_units`: org units the DHIS2 program is assigned to (#136)
- Output options (#197): each capability statement describes its `tricc.yaml` `outputs.<key>` block
  (`options`: `xlsform`, `cdss`, `cht`, `cht_hf`, `fhir`, `opensrp`, `html`, `dhis2`, `openmrs`),
  checked at load with `jsonschema` (`E_OUTPUT_OPTIONS`, `I_OUTPUT_OPTIONS_UNUSED`); an explicit
  `output_strategies: []` stops the build (`E_OUTPUT_NONE`). `@tricc/lang` 1.3.0, the statements
  1.1.0, `@tricc/test-data` 1.1.0 (`data/output_options_vectors.json`).
- `tricc.yaml` `outputs.<key>.interventions` (#197): an output builds only the interventions it
  lists (the others are skipped, `<strategy>: skips <id>`); absent, it builds all of them.

### Removed
- The unmaintained Spice output (`SpiceStrategy`) and its capability package `@tricc/capabilities-spice` (#117)

## [1.6.31] - 2026-02-13

### Added
- Add priority support for nodes in XML to TRICC conversion
- Add DiagnosisList operation support for CQL to XLS form conversion
- Add original references support to XLS operations and fix variable initialization
- Add sequence and data fields to models, serializers, and visitors
- Add SymPy-based simplification for models
- Add Google Drive download support with authentication
- Enhance XLS form sequence handling for CHT
- Enhance version inheritance to merge all previous versions and expressions
- Enhance operation simplification to preserve istrue semantics
- Enhance relevance processing and XLS form export features
- Update survey diagram with improved naming and logic in demo

### Fixed
- Optimize node reordering and reduce logging in dependency loops
- Include activity relevance for non-input prev nodes in expression building
- Exclude current node from past instances in get_prev_instance_skip_expression
- Fix TriccOperation argument to accept list in visitor
- Fix clean_and_list bug in models

### Changed
- Rename datatype to dataType and context_type to concept_type for API consistency
- Move group calculate creation and update JAR sourcing
- Adjust priority constants and refine node priority logic
- Update more info handling and disable help nodes
- Clean up XML converter and fix expression handling

### Dependencies
- Bump urllib3 from 2.2.2 to 2.6.3