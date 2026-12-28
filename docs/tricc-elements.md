# TRICC Elements

This page documents TRICC modeling elements and their meaning based on:

- `tricc_oo/converters/drawio_type_map.py`
- `tricc_oo/tools/TRICCS-Scratchpad.xml`

## Core flow anchors

- `start`: main process entry node.
- `activity_start`: page/activity entry node.
- `activity_end`: closes an activity.
- `end`: closes a process path.

## Question/input elements

- `note`: informational text shown to users. Display fields (`label`, `hint`,
  `help`, `constraint_message`, `required_message`) on **display models only**
  may embed ODK/JS-style value injection with `${field_name}` (e.g.
  `Patient is ${age} years`). Parsed at input load into a ProseMirror document
  (`TriccText`) that keeps bold/italic/lists around live values, resolved during
  processing, re-exported as Markdown with `${export_name}` for ODK/CHT and as plain text,
  Markdown or XHTML plus a serialize-time concatenate FHIRPath for FHIR. Not applied to
  calculates or rhombus. See `feature/display-text-injection.md` and
  `feature/20261120-prosemirror-display-text.md`.
- `select_one`: single-choice question.
- `select_multiple`: multiple-choice question.
- `select_yesno`: yes/no convenience selection. In FHIR output this typically becomes a native `boolean` item type (preferred over `choice` for simple yes/no questions). OpenSRP export also attaches `questionnaire-choiceOrientation` = `horizontal` on visible boolean/yes-no items so Yes/No render side by side; hidden booleans (calculates, diagnoses, waits) do not.
- `integer`, `decimal`, `text`, `date`: typed user inputs.
- `input`: **legacy alias of `populate`** (kept so existing diagrams keep parsing). It builds the
  same node, with `context` defaulting to `encounter` — the data it always fetched. Not a
  question: always hidden, only ever fetches context or historical data. See
  `fix/20260821-merge-input-into-populate.md`.
- `populate`: pre-loaded data node (non-display calculate). Attributes: `context`
  (`patient`, `facility`, `practitioner`, `location`, `encounter`, `history`),
  optional `period` (ISO Duration/Period; default `P1Y` for `history` only),
  optional `repeat` (read slot). Excluded from activity `repeat` propagation.
  See `feature/populate-context.md`.
  - **Carrying a value across forms / visits** (FHIR / openSRP): use `context=history`. It
    reads the most recent stored value within `period` (e.g. `P3M` = last 3 months), from
    any earlier form or visit; `encounter` only sees the current visit.
  - optional `source`: the concept to read, when it differs from the node's `name` — e.g. a
    "previous weight" node `t_weight` with `source="weight_c"` reads what the Weight question
    `weight_c` recorded, while flows keep referring to `t_weight`. Do not rename the node to
    the question's name instead: two nodes with one name are merged as versions of one
    concept. (FHIR / openSRP export only.)
  - to carry a **computed status** (`X` calculated from today's answers and `t_X`), mark the
    calculate `X` with `concept_type="observation"` so it is saved, and give `t_X`
    `context=history source="X"`.
  - `context=patient` reads the Patient record (FHIR / openSRP): `sex` / `gender` →
    `Patient.gender` as the FHIR code (`female`, `male`, `other`, `unknown` — compare with these,
    not `'1'`), `age` → whole years from `Patient.birthDate`, `birthdate` / `dob` → the birth
    date. Other names stay empty (warning at export).
  - a `context=history` node whose `source` is a **select_multiple** gets every option code of
    the latest answer, space-separated (`metformin glibenclamide`); individual options can
    also be carried on their own (`t_heart_failure` with `source="heart_failure"`).
  - populate values are never written back on submit; the export warns when a populate node
    reads a concept no form of the project records.
  See `feature/20260929-cql-populate-wiring.md`.

## Option and list elements

- `select_option`: answer option under select questions.
- `not_available`: opt-out of the measurement its arrow comes from (for example weight),
  offered only while that measurement is empty. A single box: its text is the one choice
  (stored as `1`), with no question text. Or draw it like `select_one`: header text is the
  question title, stacked `select_option` rows are the reasons (`name` on each row is the
  stored code). ODK/CHT only.
  See `feature/20260902-not-available-title-options.md`, `fix/20261204-not-available-single-option.md`.

## Logic and computation elements

- `calculate`: computed value. Its expression may call a **calculate function** (see
  "Calculate functions" below). A calculate drawn without an arrow into it whose expression
  holds a call is worked out where it is first read; if nothing reads it, at the end, and only
  when its value is saved to the record (otherwise it is dropped).
- `add`: arithmetic compute helper.
- `count`: option/count compute helper.
- Anthropometric operators: `Zscore(table, sex, x, y)` and `Izscore(table, sex, x, z)` read
  the LMS parameters from a decision table (see "Decision tables"). The WHO child growth
  standards ship with TRICC (`sex` `'male'` / `'female'`): `wfa`, `lhfa` (alias `lfa`, `hfa`),
  `bfa` (`bmi`), `hcfa`, `acfa`, `tsfa`, `ssfa` (`x` the age in days), `wfl` / `wfh` (`x` the
  length / height in cm); sources in `tricc_oo/data/anthro/SOURCES.md`. A project table of the
  same id replaces a built-in one; using a built-in one is a `W_DMN_TABLE_BUILTIN` warning
  naming the node. The table ids, aliases, inputs and outputs (not the rows) are in the lang
  package, `tricc_oo/lang/tables.json`, which DrawTRICC reads too. When the `sex` argument of such a call is a select whose options include
  neither `male` nor `female` (for example `CHE.A.DE17` / `CHE.A.DE18`), no row ever matches and
  the z-score is always empty: a `W_DMN_INPUT_CODES` warning names the codes found and the codes
  expected. Make the select answer `male` / `female`, or add `tables/<id>.yaml` with the project's
  codes in the `sex` column. Mapping project codes to table codes (`code_maps`) is proposed in
  [tricc-frontend#59](https://github.com/SwissTPH/tricc-frontend/issues/59). Every export computes them. See `feature/20261123-dmn-instance-lookup.md`,
  `fix/20261203-dmn-builtin-zscore.md`.
- `rhombus`: decision/condition gate using `reference` and labeled out-edges. The tested value
  is a `"quoted"` reference: a bare name is text in CQL. A legacy reference that is a bare name
  alone (`weight` with the label `weight > 38?`) is read as `"weight"` with a warning; a reference
  that is any other constant alone (`38`) stops the build. CQL starting with a literal is accepted.
- `factor`: sequence scoring node (non-display calculate). Created from numeric edge
  labels; stores the factor in `reference`, uses `path` for the branch condition.
  Expression semantics: **if path then factor else 0** (feeds `count` / `add` nodes).
- `wait`: synchronization gate based on references. Injected automatically before/after a
  `goto` that has outgoing edges (`inject_bridge_path` / `get_activity_wait` in
  `xml_to_tricc.py::get_nodes`) so the node placed after the call derives its relevance from
  the caller's own entry bridge (`Wait.path`), never from the called activity's own
  completion. This is what keeps two different callers of the same (or same-instance) nested
  activity from leaking relevance into each other's continuation — see the `goto` `instance`
  note above and [Troubleshooting — Node after a repeated activity call](./troubleshooting.md#node-after-a-repeated-activity-call-never-appears).
- `exclusive`: exclusivity helper.

## Decision tables

A lookup such as a dosing table ("from 6 kg, give 0.75 ml") is a **decision table**: one
`tables/<id>.yaml` file per table, listed in `tricc.yaml` (`decision_tables: [tables/*.yaml]`).
The DrawTRICC table editor writes these files; `python -m tricc_oo.tools.drugs_js_to_tables`
turns a CHT `drugs.js` into them. A draw.io project folder may hold `tricc.yaml` and `tables/`
next to its `.drawio` files: only the `.drawio` files are read as drawings. Specs: `feature/20261123-decision-tables.md`,
`feature/20261123-dmn-named-overrides.md`, `feature/20261123-dmn-instance-lookup.md`.

```yaml
id: diazepam
title: Diazepam, rectal (ml)
hit_policy: first            # first (default) | unique | rule_order
inputs:
  - {name: weight, concept: CHE.B6.DE07, type: decimal}
  - {name: age, concept: age_in_months, type: integer}   # rounded down before the tests
outputs:
  - {name: dose, type: string}
rules:                       # one cell per input, then the outputs; read top to bottom
  - [">= 20",    "-",        "2.5"]
  - ["[15..20)", "-",        "1.7"]
  - ["-",        "[12..36)", "1.2"]
```

**Cells** (a FEEL unary-test subset, the same in the editor):

| Cell | Test |
|---|---|
| `-` | any value, also "not entered" |
| `null` / `not(null)` | not entered / entered |
| `< v`, `<= v`, `> v`, `>= v`, `= v`, `v` | comparison / equality (`v`: number, `'text'`, `true` / `false`) |
| `[a..b)`, `(a..b]`, `[a..b]`, `(a..b)` | range, square bracket = bound included |
| `a, b, c` | any of |

A value that is not entered only passes `-`, `null` and lists holding `null`.

**Calls**, anywhere an expression is allowed:

| Call | Result |
|---|---|
| `DMN('diazepam', "weight", "age_in_months")` | the table's hit policy |
| `DMNFirst('diazepam', …)` | the first matching row's output (empty when none) |
| `DMNList('diazepam', …)` | every matching row's output, in row order (a list: `Count`, `exists`, `selected`) |
| `DMN('t.note', …)` | the output column `note` instead of the first one |
| `DMN('diazepam')` | an input left out takes its fallbacks (below) |
| `DMN('diazepam', Tuple{ weight: null })` | an input given by name (`null`: no value); the others from their fallbacks |
| `DrugDosage('diazepam', age, weight)` | built-in alias of `DMN`; `tricc.yaml` `aliases` adds others |

The table name must be a text literal. `null` (or any literal) is evaluated when the form is
built: rows that cannot match are dropped and no reference is created for it, so the form
does not wait for that question.

Only the inputs a call **passes** make the form wait. An input left out is bound where the
calculate is used, to the first of: the latest value of its column `concept`; what the latest
earlier call of the same table and output passed for it (as written, read again here); the
first retrieval listed on the input (`retrievals: ["#prev_weight"]` next to `concept`, built
when used); else no value (`W_PARAM_NO_VALUE`). To wait for a question, pass it. A calculated
argument (`DMN('t', "weight" / 2)`) read by several rows becomes its own calculate. See
`feature/20261125-calculate-functions.md`.

**Export.** Each call is expanded, by policy, into nested ifs (`first`, `unique`: FHIRPath
`iif`, XPath `if`, CQL `if … then … else`) or a list (`rule_order`: FHIRPath
`iif(c1, v1, {}).combine(…)`, XPath `normalize-space(concat(if(c1, 'v1', ''), ' ', …))`, CQL
`flatten { if c1 then {v1} else {}, … }`), computed in the form like any calculate. An integer
input is wrapped in a floor (XPath `int()`, which truncates: the same for non-negative values).
In XPath a list output value cannot contain a space.

**Large tables in ODK** (`XLSFormStrategy`, `XLSFormCDSSStrategy`). A table with more rows than
`decision_table_max_inline_rows` (`tricc.yaml`, default 10) is not inlined: its rows go to the
choices sheet as the list `dmn_<table>` (with a hidden `select_one dmn_<table>`, so the form
carries the instance), and the call reads it:
`instance('dmn_diazepam')/root/item[<the cell tests on the arguments>][1]/o0`, or
`join(' ', …/o0)` for a list. Each argument then appears once per test kind instead of once per
row. Calls inside a repeat should stay inline.

**CHT** (`XLSFormCHTStrategy`, `XLSFormCHTHFStrategy`) does not inline the tables: a call becomes
`cht:extension-lib('dmn-<project>.js', 'diazepam', 'first', 'dose', ${weight}, ${age_in_months})`,
each field read once, and the build writes `extension-libs/dmn-<project>.js` (every table of
the project, the project being the `tricc.yaml` title) next to the forms. Upload it with
`cht-conf upload-extension-libs`. It replaces `drugs.js`.

**Quantities** (`feature/20261127-decision-table-quantities.md`). A column can be
`type: quantity` with a UCUM `unit` (`kg`, `mo`, `mL`); its cells are numbers in that unit.
An argument in another unit of the same kind is converted before the tests: a quantity
question in `g` (`unit_code`, UCUM system or none) to a `kg` column is read as
`${weight_g}*0.001`; a unit of another kind is `E_DMN_UNIT`. A plain number is read in the
column unit (`DMN('diazepam', null, 24)` for 24 months). A quantity output gives a number in
its unit (`DMN('t', …) >= 1.5` for a `mL` output). A quantity literal (`2 'a'`, `1500 'uL'`)
is outside the CQL profile (`E_CQL_PROFILE`). XLSForm writes a quantity question as a
`decimal`. Units are checked and converted with the `ucumvert` UCUM
library (wrapped by `tricc_oo/models/ucum.py`), which accepts any UCUM unit and gives the
editor's results on the shared vectors.

**Errors** (shared with the editor): `E_DMN_CELL`, `E_DMN_TYPE`, `E_DMN_SHAPE`,
`E_DMN_OVERLAP` (`unique` rows that can both match), `E_DMN_LIST_VALUE`, `E_DMN_LIST_OVERLAP`
(ODK list mode: two values of one list cell that can both match, under `rule_order`),
`E_DMN_TABLE_UNKNOWN`, `E_DMN_TABLE_NOT_STATIC`, `E_CALL_ARITY`, `E_CALL_ARG_UNKNOWN`,
`E_CALL_ARG_TWICE` (shared with the calculate functions; were `E_DMN_ARITY`, `E_DMN_ARG_UNKNOWN`,
`E_DMN_ARG_TWICE`), `E_ALIAS_UNKNOWN_INPUT`, `E_PARAM_RETRIEVAL_UNKNOWN`, `E_DMN_UNIT`. A table no expression
calls is a warning. `E_DMN_TABLE_UNKNOWN` says how to add the table (for `DrugDosage`, the
`drugs_js_to_tables` command); `tricc.yaml` is read from the first `-i` folder, there is no
command-line option for tables. A `Zscore` / `Izscore` on a project table without the inputs
`sex`, `x` (first, in that order) or the outputs `l`, `m`, `s` is `E_DMN_LMS_COLUMNS`. The table
functions, the `DrugDosage` binding and the texts of `E_DMN_TABLE_UNKNOWN`, `W_DMN_TABLE_BUILTIN`
and `E_DMN_LMS_COLUMNS` come from the lang package (`functions.json`, `errors.json` `messages`),
shared with the editor.

## Intervention segments and dispatch

An intervention may list its **segments** in `tricc.yaml`: which activity runs in which CPG
process, in order. tricc_oo then builds the segment pages itself (a main start with the process, a
Go to the activity, an activity end), with stable ids `<intervention>__<number>_<process>` (a switch
adds `__<activity>`, and `__r<row>` when rows call one activity with different `args.*` values); the
segment pages are written to `{ -o }/.tricc-segments/<strategy>/<intervention>.segments.yaml` and
read first. Spec: `feature/20261224-dmn-dispatch.md` (RFC #207).

```yaml
interventions:
  - id: child
    title: Child
    segments:
      - process: registration
        dispatch: registration_variant          # a dispatch table, chosen per output
        inputs: { outputStrategy: "OutputStrategy()" }
      - { activity: danger-signs }              # process from the activity's process label
      - { process: history-and-physical, activity: weight-measurement }
```

- An entry has `process`, then `activity` or `dispatch` + `inputs`, and optionally `args`; nothing
  else (`E_SEGMENT_ENTRY`). No `process`: the `process:` of a page rooted by `start`, else the
  activity's one **process label** (a label that is a CPG process name or a custom process; for a
  dispatch, the one process all its targets share); `E_SEGMENT_PROCESS` otherwise. `main` is never a
  segment's process. An activity's old `process` is read as a label.
- **Numbers:** `PROCESS_ORDER`, in hundreds (triage 100, emergency-care 200, registration 300, …); a
  second entry of the same process gets + 1, a third + 2; more than nine is `E_SEGMENT_PROCESS_FULL`.
- **Custom processes:** `tricc.yaml` `processes: [{id: follow-up-visit, after: registration},
  {id: pre-check}]`. One `after` CPG process X is numbered X + 10, + 20 … in declaration order (here
  310); one without `after` 0, 10, 20 …. An entry may name it, a label equal to it is a process
  label, and the process chain and the FHIR process orders place it by its number. `after` must name a
  CPG process, and an id may not be a CPG process or `main` (`E_SEGMENT_PROCESS`).
- **Activities read:** the segments' activities and those they reach (found by id in the
  interventions' `activity:` lists and the `activities/` folder; two files with the same id are
  `W_ACTIVITY_ID_DUPLICATE`, the intervention's own file, else the first, is read), plus the
  intervention's own `activity:` list. In an intervention with `segments:` a `start` root that an
  entry runs is read as `activity_start`; listing a `start` page that no entry runs is
  `E_SEGMENT_MIXED`. An output plans the segments of the interventions it builds
  (`outputs.<key>.interventions`) and of those they require, not of the others.
- Without `segments:` an intervention works as before: a page rooted by `start` keeps its
  `process:` as written.

**Dispatch tables.** A decision table with an output of type `activity` chooses the activity: hit
policy `unique` or `first` (`collect` or any other is `E_DISPATCH_HIT_POLICY`), a row target names an
activity or block by id; an empty cell, `null` or `-` calls nothing; a table may have no inputs,
`on_no_match: error | skip`, `runtime_abstract` (parsed; abstract blocks are not supported yet, so any
value used by a dispatch is `E_DISPATCH_KIND`), per-row arguments in `args.<param>` columns (a
parameter the target does not declare is `E_DISPATCH_ARGS`). `DMN()` on it is
`E_DISPATCH_TABLE_IN_EXPRESSION`. Its inputs are bound by name, case included
(`E_CALL_ARG_UNKNOWN`); an unbound input reads its column concept, and without one is
`E_DISPATCH_INPUT_UNBOUND` (`inputs: {x: null}` binds null). Per output, the inputs that fold (export
settings, literals) decide at export (`I_DISPATCH_RESOLVED`; no row: `E_DISPATCH_NO_MATCH` or skip);
a target whose applicability folds to false for the output calls nothing. The other inputs leave rows
under a condition:

- **on / off**: one target left, or nothing: every output writes that target's row condition (made
  exclusive of the earlier rows under `first`) as the relevance of the segment page, which gates its
  call and its end; when it is skipped the chain goes on;
- **switch**: two targets or more, on an output with the feature `runtime_segment_dispatch` (FHIR,
  OpenSRP): one segment per target, started by its row condition, and the output writes the choice;
- **inline**: two targets or more, on any other output (ODK, CHT, …): every target is inlined as its
  own segment page, with its row condition (made exclusive of the earlier rows under `first`) as its
  relevance. Each target page keeps its own instance of every activity it reaches, so an activity two
  targets call is asked in each (its question names get the version suffixes, `temperature_Vv_2`).

Under switch and inline, `W_DISPATCH_PROVIDES` lists the concepts some targets do not ask. A binding to
an input the table does not declare stays `E_CALL_ARG_UNKNOWN`.

The resolution is one algorithm, shared with DrawTRICC through `tests/data/dispatch_vectors.json`. The rows
are evaluated as a `DMN()` call's (the same cell tests, whole-number and unit handling), so a row
condition means the same in a dispatch and in a calculation.
A `dispatch` node in a page is not supported yet (`E_DISPATCH_NODE_UNSUPPORTED`).

**Static functions** read export settings, one value per output, in any expression; they are
folded at load: `OutputStrategy()` (the output key: `cht`, `cht_hf`, `fhir`, `opensrp`, …),
`HasCapability(name)` (a feature, retrieval or prefill context of the output's capability statement),
`OutputOption(path)` (`outputs.<key>.<path>` after the statement's defaults). Without `capabilities:`
they read the statement the output strategy declares in code (its `capabilities`; the
`capabilities/*/statement.json` files are its published copies). A non-literal argument, or
`HasCapability` for an output that declares no `capabilities`, is `E_STATIC_UNRESOLVED`.

## Calculate functions

A calculation needed in several places is written once as a **function** with named
parameters, and every place calls it: `IsAdult("age_estimated")` in triage,
`IsAdult(Tuple{ declared: "declared_adult" = 'yes' })` in registration. Spec:
`feature/20261125-calculate-functions.md` (RFC #101).

**Defining.** In a `tricc.yaml` library, with a body; a tag per parameter says where a
left-out argument comes from:

```cql
/*
@retrieve: false
@param.age: fallback=age_years retrievals=#age_years
*/
define function IsAdult(age Integer, declared Boolean) returns Boolean:
  Coalesce(declared, age >= 18)
```

The fallback concept is a code (`age_years`: the first CodeSystem that holds it, or a node of
that name) or `system|code` (`demo|age_years`, the system as a CodeSystem key, url, id or name)
when the code alone could name another concept; DrawTRICC writes `system|code` unless the
concept is in the default or the calculate dictionary and in no other. A `system|code` fallback
must be in that CodeSystem (`E_PARAM_FALLBACK_UNKNOWN`). `retrievals=` lists retrieval codes
(below).

Or in the calculate dictionary: a concept with one
`http://tricc.org/fhir/StructureDefinition/function-parameter` extension per parameter
(sub-extensions `name`, `type`, `fallback` Coding, `retrieval` code, repeated), optionally a
`.../function-body` extension (`valueExpression`, `text/cql`), and its `dataType` as the return
type. A library function and a dictionary concept with the same code are one function: the
parameters and their fallbacks come from either, the body from the one that has it. The data
needs report lists the sources.

**Calling.** Positional arguments, then a trailing `Tuple{ name: value }`. A passed value is
used (and the form waits for it); `null` is no value; a parameter left out takes, in order, the
latest value of its fallback concept, the argument of the latest earlier call of the same
function (as written, read again here: a question collected again gives its newer value), the
first listed retrieval, else no value (`W_PARAM_NO_VALUE`). Two versions of a calculate calling
the same function do not inherit from each other: the later call carries the arguments over.

**Export.** An output that defines functions (the `function_bodies` feature of its capability
statement: FHIR and OpenSRP) writes the function once. FHIR writes it inline in FHIRPath when
an argument is an item of the Questionnaire, else the CQL calls `Helper."IsAdult"(…)`, a
`define function` written once in the Helper library. Every other output (XLSForm, CDSS, CHT,
DHIS2, OpenMRS, HTML) writes one hidden calculate per distinct call, `fn_<function>_<n>`: the
same function with the same arguments in the same group shares one, placed with the first call
(after its inputs, before a calculate reading it); its readers reference it. A calculated argument used more than once
by the body becomes its own calculate (an XLSForm row, a FHIR item); used once, it is injected.
A function marked `@retrieve: false` called with constants folds to a constant. Each build that
binds a call writes `<form>.data-needs.json` next to the output: per call, the function or
table, its sources, the calculate and activity, and how each parameter was bound (`passed`,
`null`, `form`, `earlier_call`, `retrieval`, `none`).

**Errors**: `E_FUNCTION_TWICE` (a body on both sides), `E_FUNCTION_SIGNATURE_MISMATCH`,
`E_FUNCTION_UNKNOWN` (named arguments to an unknown function), `E_CALL_ARITY`,
`E_CALL_ARG_UNKNOWN`, `E_CALL_ARG_TWICE`, `E_PARAM_FALLBACK_UNKNOWN`,
`E_PARAM_RETRIEVAL_UNKNOWN`, `E_PARAM_TAG_UNKNOWN`, `E_FUNCTION_NOT_EXPORTABLE`; warnings
`W_FUNCTION_NAME_SHARED` (a function with the name of a calculate: a call is always `F(…)`) and
`W_PARAM_NO_VALUE`.

## Retrievals in a CQL library

A retrieval is data that exists before the consultation, read in any expression as `"#code"`
(`"#age_months" < 2`). It is described in the retrieval dictionary (`retrieve_code_system`,
`feature/20261109-project-retrievals.md`) or, as DrawTRICC writes new ones, in a `tricc.yaml`
library: a `define` whose name starts with `#`, with a tag per field. Spec:
`feature/20261201-logic-library-retrievals.md`.

```cql
/*
 * @retrieval.context: history
 * @retrieval.function: Latest
 * @retrieval.reads: weight
 * @retrieval.period: P30D
 */
define "#prev_weight":
  ValueAsDecimal(First((("HistoryObservations") O where ObservationHasCode(O, 'weight') and (O.effective as FHIR.dateTime).value >= Now() - 30 days sort by (effective as FHIR.dateTime).value desc)).value)

/*
 * @retrieval.context: custom
 * @retrieval.reads: demo|weight
 * @retrieval.cql: Helper.ValueAsDecimal(Helper.GetObservationValue({{code}}))
 * @retrieval.xlsform: ''
 */
define "#last_weight":
  Helper.ValueAsDecimal(Helper.GetObservationValue("weight"))
```

| Tag | Value (the dictionary property it stands for) |
|---|---|
| `@retrieval.context` | `patient`, `facility`, `practitioner`, `location`, `encounter`, `history`, `custom` (default `custom`) |
| `@retrieval.function` | a catalogue code (`Latest`, `LatestDate`, `Exists`, `Count`, `Dosage`, `AgeInYears`, …); absent: the context's default |
| `@retrieval.reads` | the concept read: `code`, or `system\|code` (key, url, id or name of the CodeSystem) |
| `@retrieval.period` | ISO-8601 duration (`P30D`); ignored outside `encounter`, `history`, `custom` |
| `@retrieval.cql` | `custom` only: the CQL, with `{{code}}` / `{{period}}` placeholders |
| `@retrieval.xlsform` | `custom` only: the XLSForm expression |

- The **tags are what the build reads**. The body is what `FHIRStrategy` writes for the
  retrieval in its Helper library, with the shared records list it reads inlined
  (`retrieval_library_body`), so the file stays standard CQL; it is read only as a `custom`
  retrieval's CQL when there is no `@retrieval.cql`. A tag value is one line.
- `reads` without a system is the first CodeSystem that holds the code; with one, only that
  CodeSystem. Either way it resolves to the CodeSystem's url. A concept that is not found is a
  warning.
- The label (and its translations) is the concept with the same code in the calculate
  dictionary.
- A `#` define is not a library calculate. A retrieval is exported where it is used, as one from
  the dictionary (`docs/pipeline.md`).

**Errors**: `E_RETRIEVAL_TWICE` (a code defined twice in the libraries, or in a library and the
retrieval dictionary), `E_RETRIEVAL_TAG` (an unknown `@retrieval.*` tag or context), and the
dictionary's checks (an unknown function, a function not allowed in the context, a function that
needs `reads`).

## Navigation/linking elements

- `goto`: jump to another page/activity.
  - `instance` (default `1`): nested activity instance number; `0` auto-unique nested instance.
    `-1` is **deprecated**: it is read as `asGroup: false`, with a warning.
  - `asGroup` (on the `goto` or the `activity_start`; default `true`): `false` **injects the
    target activity as a snippet** into the caller (inline nodes; no nested activity / wait, no
    group in the form; `instance` is then ignored). The goto's value wins over the start
    node's. A [block](#blocks-and-parameters) is the declared form of this reuse.
    `asGroup` also applies to a `block` / `block_start` (default `false`: inline; `true`: its
    own section) and to a `container_page` group (default `true`: a sub-heading; `false`: only
    a frame on the canvas). See [Form pages](#form-pages-and-sections).
  - `page` (on the `goto`, `activity_start`, `block`, `block_start` or a `container_page`
    group; default `false`): show it on its own form page. The goto's value wins over the
    start node's; two gotos opening one shared instance with different values stop the
    export. See [Form pages](#form-pages-and-sections).
  - When two different `goto`s target the **same** `instance` number of the same activity
    (e.g. two callers both call `link: shared_module, instance: 1`), they resolve to the
    **identical shared `TriccNodeActivity` object** — see `TriccNodeActivity.make_instance`'s
    `self.instances` cache. Any node the caller places right after that `goto` must keep its
    relevance tied to *that specific caller*, not to "the shared activity was entered by
    anyone" — see the `wait` entry below.
- `link_in`, `link_out`: explicit cross-flow links.
- `bridge`: bridge/helper connector.
- `block`: use a [block](#blocks-and-parameters), with `link` and `args`.
- `goto` may also carry `args` for a parameterized activity (see below).

## Form pages and sections

Spec: `feature/20261120-questionnaire-pages.md`.

- **FHIR sections are one level deep.** Each activity is a section; an activity called inside
  another one splits the caller: `P_Ss_1`, `C_Ss_1`, `P_Ss_2`. Items outside every activity go
  to default sections `<process>_Ss_d<n>`. The activity itself is a hidden boolean item (linkId
  = its export name) holding its relevance once; its sections are shown when it is true.
- **Pages.** As soon as one activity or `container_page` group of a Questionnaire has
  `page: true`, the Questionnaire is paginated: each page is a section with
  `itemControl = page`, and loose items and activities without `page` join default pages
  (each item gated on its activity's hidden item). A group without `page` is a sub-heading
  inside its section. A block or `asGroup: false` call with `page: true` is wrapped in a
  generated page group.
- **`asGroup`** says whether a container is a section of the form:

  | Container | Default | `asGroup: true` | `asGroup: false` |
  | --------- | ------- | --------------- | ---------------- |
  | Activity (`activity_start`, `goto`) | `true` | its own section | inline in the caller |
  | Block (`block_start`, `block`) | `false` | its own section | inline in the caller |
  | Group of questions (`container_page`) | `true` | a sub-heading | only a frame on the canvas |

  The call's value wins over the start node's. A block with `asGroup: true` is still inlined;
  its nodes are wrapped in a generated group, a section like an activity (a sub-heading in a
  paginated form unless it has `page`). A group with `asGroup: false` exports nothing: its
  questions join the enclosing section. `page: true` implies a section: with `asGroup: false`
  on the same node it logs a warning and the page wins.
- **XLSForm** groups are already one level deep and `field-list`: a page is one screen, a
  page called inside a page closes and reopens the outer group. A block with `asGroup: true`
  gets its own `begin group`; a group with `asGroup: false` none.

## Blocks and parameters

A **block** is a reusable piece of flow, written once and used in many places with
different settings. Spec: `feature/20261111-block-params-and-start-node.md`.

- A block file (`blocks/<id>.block.yaml`, listed in tricc.yaml `blocks: [{id, path}]`)
  has the shape of an activity. Its root is **`block_start`** and it ends at an
  `activity_end`. A block is a template: never a start page, never exported on its own.
- A **`block`** node uses it: `link` is the block's `block_start` name or its id, and
  `args` gives the parameter values. Each use inlines one copy of the block.
- `snippet_start` / `snippet` (the first names) are still read as `block_start` / `block`.

### Parameters

Any block, activity or process can have parameters, in a page-level `params` list:

```yaml
params:
  - {name: site, type: choice, options: [axillary, rectal], required: true}
  - {name: threshold, type: number, default: 37.5}
```

| `type` | Value | Becomes a dictionary concept |
|--------|-------|:---:|
| `boolean` | `true` / `false` | yes |
| `number` | a number | yes |
| `string` | text | yes |
| `choice` | one of `options` | yes |
| `name` | a name fragment (`[a-z0-9_]+`) | no |
| `concept` | `{system, code}` or a code | no |
| `expression` | a CQL expression | no |

Values work like **function arguments**. For each parameter of a called page, the value is
the first of: the call's `args` entry, the **caller's value of the same name** (inherited),
the parameter's `default`. `args: {setting: "{{care_setting}}"}` passes a caller parameter
under another name. At the top, the intervention's `args` (tricc.yaml) give the values.
A parameter that a page's calls leave unbound is a parameter of that page too (computed),
so it can come from further up. Errors stop the build and name the call chain: a required
value missing, an argument the callee does not have, a value of the wrong type, the same name
with two different types along a chain.

Each primitive parameter is a concept `param_<owner>_<name>` of the calculate dictionary
(`<owner>`: the declaring page's name, else its id). The project dictionary wins: tricc_oo
only adds the concepts it lacks (kind `parameter`, `dataType`, `option`, `default`).
The calculate dictionary is the CodeSystem tagged `meta.tag`
`http://tricc.org/fhir/CodeSystem/codesystem-role|calculate`; else tricc.yaml
`calculate_code_system`; else one named `calculate` or `<default>-calculate`.

**draw.io.** A page declares its parameters on one `parameters` shape, one attribute
`param.<name>` per parameter: JSON (`{"type": "string", "label": {"en": "Note"}}`) or the
shorthand `type[(a|b)][!][=default]`, `!` meaning required (`choice(axillary|rectal)!`,
`number=37.5`, `boolean=false`). A `block` (or `goto`) shape gives its values as
`param.<name>` attributes too (`param.site = axillary`, `param.setting = {{care_setting}}`).
(Not `param:<name>`: in XML a `:` starts a namespace prefix.)

### Placeholders

`{{name}}` puts a value in a node field. In expression fields (`relevance`, `calculate`,
`expression`, `reference`, `constraint`, `min`, `max`, edge values) it becomes a literal:
`'axillary'`, `37.5`, `true`, `"concept_code"`, `(expression)`. In text fields (`name`,
`label`, `hint`, `help`, `save`, `constraint_message`) it is the plain text.
Do not put quotes around it: write `{{site}} = 'axillary'`, not
`'{{site}}' = 'axillary'`, which is an import error (`E_PARAM_PLACEHOLDER`) for a text, choice
or concept parameter (`fix/20261209-block-param-quoted-literal.md`).
`{{name|raw}}` puts plain text in an expression, for example to build a name:
`"temp_{{site|raw}}" > {{threshold}}`. Placeholders are not allowed in `id`, `type`,
`process`, `instance` or `link`.

### A block used several times

Each use inlines a new copy of the block, so its nodes exist once per use. Their **names**
say whether the uses are the same concept or not ([Instance vs repeat](#instance-vs-repeat)):

1. **Different things** (two measurements that must both be kept): the names must differ,
   so put a parameter in them. One that already tells the uses apart can do it
   (`temp_{{site}}` gives `temp_axillary` and `temp_rectal`). When none does, add one only
   for the name, of type `name`:

   ```yaml
   params:
     - {name: prefix, type: name, required: true}
   nodes:
     - {id: t, type: decimal, name: "{{prefix}}_temp"}
   ```

   used with `args: {prefix: admission}` and `args: {prefix: discharge}`.
2. **The same concept, collected once** (the block is reached from several places, the value
   is the same): keep the same names. This is an instance: same name, same `repeat`. At node
   level, TRICC keeps each copy as a version of the one concept (`_Vv_<n>`); a later copy is
   not asked again once the concept is captured, and readers see the merged value. (A `goto`
   to an activity handles the same case by reuse instead: one activity instance, wrapped
   between a bridge and a wait for each call site.)
3. **The same concept, collected again** (the same measurement repeated later in the visit):
   keep the same names and give each use its own `repeat` slot on the `block` node
   (`repeat: 1`, `repeat: 2`). The fields become `temp_axillary` and `temp_axillary_Rr_2`,
   following [Concept repeat](#concept-repeat). Its skip rule currently keys on the slot
   drawn on the node, not on a `repeat` set on the call, so today the second slot is only
   asked when the first is empty.

Names without a placeholder keep the earlier behaviour (each copy gets its own
instance-band suffix).

### Values calculated at the call

Every argument is read as CQL. An operation or a `"quoted"` reference is evaluated where the
block is used, with the names available there; anything else is a fixed value:

```yaml
args:
  site: axillary            # a fixed value: a bare word is text
  label: "'left arm'"       # a fixed value: a CQL text
  age: AgeInDays()          # calculated at the use
  weight_kg: '"weight" / 1000'
```

draw.io: the same text, `param.age = AgeInDays()`. The calling page gets a hidden calculate
(`arg_age_<digest>`, labelled with the parameter name) evaluated once at the use. Inside the
block, `{{age}}` reads it: a reference in an expression, `${…}` in a text. Passed on to an inner
block as `{{age}}`, the same calculate is used. It is never inherited by name. A `concept`
parameter reads `"body_temperature"` as that concept; `name` parameters are never parsed.

Only a fixed value fits a parameter that shapes the drawing: one used in a node or option
`name`, a `save`, a `{{p|raw}}`, a static decision, a literal argument of an inner call, or of
type `name` or `concept`, here or in a block below. An expression there is
`E_ARG_DYNAMIC_STATIC`. An intervention's `args` are always fixed values.

An expression that reads no collected data is calculated when the project is built and becomes
a fixed value: no hidden calculate, and it fits where only a fixed value does.

```yaml
args:
  threshold: '{{t}} + 0.5'                             # {{t}} is a fixed value of the caller
  site: "if {{lab_available}} then 'axillary' else 'rectal'"
  limit: '"base_limit" * 2'                            # base_limit: a calculate of this page
```

"No collected data" means no input, select, stored data, `Today()` / `Now()` or function
declared in the project's CQL `libraries` without `@retrieve: false` (no tag: assumed to read data), and only calculates of the calling
page that read none either (a name given to two calculates is not one of them). The build evaluates `and`, `or`, `not`, comparisons,
`+ - * /`, `mod`, `if`, `Coalesce`, `Concatenate`, `Abs`, `Min`, `Max`, `Round` and the
`is true` / `is false` / `exists` / `is null` tests, with CQL rules: null in, null out (`and` /
`or` are three-valued), division by zero is null, numbers are decimals (`7 / 2` is `3.5`). A
project function declared with `@retrieve: false` is static, but the build has no
implementation of it: the argument keeps its hidden calculate and the form computes it (the
output must support the function). An expression that reads no collected data but uses any
other operator (`case`, for example) or a function no library declares keeps its hidden
calculate too, with a warning `W_ARG_EVAL` naming the call, the parameter and the operator.
Where only a fixed value fits, either is `E_ARG_DYNAMIC_STATIC`, with the reason. One that evaluates to
null keeps its hidden calculate too. The same applies to an intervention's `args`: `37 + 1` is `38`.

A block reads no stored data: an expression calling a function of
`tricc_oo/lang/functions.json` (the function catalogue, `reads`) (`AgeInDays()`, the encounter, history
and practitioner / location / facility readers), or a `populate` node, inside a block is
`E_BLOCK_SCOPE`. Pass the value in as an expression argument. `Today()` and `Now()` are allowed.

### Outputs

Every input and calculate of a block is an output: visible after the use, by its rendered
name. A block can narrow that with `outputs` (template names) beside `params`:

```yaml
outputs: ["fever_{{site}}"]     # only these; outputs: [] for none
```

draw.io: set `output = true` on each input or calculate that is an output; when no field of
the block has it, all are outputs (draw.io has no "none"). A field not listed or marked is **private**: each use gets its own copy, named with
a per-use suffix (`temp_axillary_3fa2c1`), without a dictionary concept. A reference to it from
outside the block is `E_BLOCK_PRIVATE`. A listed name the block does not have is
`E_OUTPUT_UNKNOWN`.

### Abstract concepts

A node named with a placeholder (`temp_{{site}}`) can have an **abstract concept**: code the
template name verbatim, properties `kind = template`, `notSelectable = true` and `owner` = the
block. Its texts may use placeholders too (`Temperature ({{site}})`). Each use gets a concrete
concept (`temp_axillary`) in the same CodeSystem, with the texts rendered for that use: a
`choice` value shows its option concept's label in each language, else the code. A concrete
concept already in the project dictionary wins. Abstract concepts are never written to the
terminology outputs (CodeSystem JSON, OCL), and selecting one outside its block is
`E_ABSTRACT_SELECTED`.

## Diagnosis/classification elements

- `diagnosis`: diagnosis output node.
- `proposed_diagnosis`: proposed diagnosis output node.

## Enrichment elements (scratchpad patterns)

Scratchpad includes reusable patterns for:

- `container_hint_media` container blocks.
- `hint-message` and `help-message`.
- image-linked enrichment blocks.

A picture attached to a question or option is stored under `media-tmp/images/`.
Project-level `parameters.image_max_width` / `image_max_height` in `tricc.yaml`
shrink oversized bitmaps (aspect ratio kept, never upscaled). On the image shape
itself, `max_width` / `max_height` override that cap for one side (`0` = no cap).
See `feature/20260907-project-config.md`.

These are attached through edges and enrich target question nodes during conversion.

**FHIR / OpenSRP:** `help-message` becomes a nested `display` item with
`questionnaire-itemControl` = `help`; `hint-message` becomes a nested `display`
item with `flyover`. Hidden items emit neither. See
[OpenSRP / FHIR-Core Export](./open-srp-export.md#help-and-hint-messages).

## Common attributes

Examples used across element families:

- `name`, `label`, `list_name`
- `required` — boolean (`1` / `yes` / `true`, or `0` / `no` / `false`) or a boolean expression
- `constraint`, `constraint_message`
- `relevance`, `priority`
- `save`, `expression`, `trigger`
- `reference`, `instance`, `process`
- `page`, `asGroup` — see [Form pages](#form-pages-and-sections)
- `form_id` — deprecated: names the form only for a project without `tricc.yaml`
  `interventions` (otherwise ignored with a warning; use `interventions[].name`)
- `repeat` — concept capture slot (see [Concept repeat](#concept-repeat) below)

## Instance vs repeat

`instance` and `repeat` answer two different questions and are **not exclusive** — a
node can carry both.

| | `instance` | `repeat` |
|---|---|---|
| Question | *where* does this collection happen? | *how many times* is it collected? |
| Intent | the **same** collection, which may land at different points of an intervention but must not happen twice | a deliberate **re-ask**, so the answer may differ |
| Value inheritance | **yes** — once collected, later instances reuse the value | **no** — each repeat collects afresh |
| Typical use | "get the fever measurement; depending on the complaint or sign it may happen sooner or later in the intervention" | "check whether the fever status is still the same as at the previous repeat" |

A repeat deliberately does **not** test whether the previous repeat was actually
shown, because there are paths where it does not apply.

`repeat=-1` says only *"do not inherit the previous value"* — the slot number itself
carries no meaning and is never referenced. `tricc_oo` keeps such captures independent
through `_Vv_n` peer renumbering; `tricc_og` instead allocates repeat numbers from
**100** upward, purely so an auto-allocated slot cannot collide with a hand-authored
`repeat=1..n`.

## Concept repeat

Authors can collect the **same concept more than once** in one encounter by setting an
integer `repeat` on a capture node or on `activity_start`.

| Scope | Attribute | Effect |
|-------|-----------|--------|
| Capture node | `repeat=<n>` | Versioning and skip logic use `(name, repeat)` instead of `name` alone |
| Activity start | `repeat=<n>` | Propagated to in-scope descendants (overrides node-level `repeat`; excludes `populate` nodes, including the `input` alias, **and any descendant carrying an `instance`**) |

**Defaults and rules:**

- Omitted `repeat` behaves as **`repeat=1`** (backward compatible with existing diagrams).
- Same `name` + same `repeat` in a later activity is **not re-asked** if already captured
  (encounter-wide). Different `repeat` values (e.g. `1` then `2`) **are** re-asked — that is
  how ETAT re-enters age after “estimated weight does not make sense?” = No.
- That hide applies when the **widget is printed** (`relevant` / FHIR `enableWhen`), not on
  graph `node.relevance`. Path/bridge calculates (`pFPb…`) stay true if you arrived **or** the
  earlier slot already has a value, so glucose and treatments still follow the inherited Yes/No.
  Issue write-up: `fix/20260914-skip-display-not-path.md`.
- Skip keys on the **author slot** (`repeat_authored`): omitted/`1` vs `2` on the node, not on
  `instance` (second page instance) and not only on the export `_Rr_` suffix. An activity-level
  `repeat` still overrides effective `repeat` for export names; skip keeps the drawing’s slot.
- `repeat=-1` is never skip-suppressed and is never a skip source.
- **No cross-repeat inheritance** — a value at `repeat=1` is not merged into logic at `repeat=2`.
- Export suffix **`_Rr_<n>` only when `repeat > 1`** (alongside `_Vv_<n>` version and `_Ii_<n>` instance suffixes). Values `0` and `-1` do not get `_Rr_`.
- `repeat=0` on `populate` / pre-filled nodes forces in-form collection even when pre-encounter data exists.
- **A descendant carrying an `instance` is not repeated.** An instance is by definition a
  collect-once value that later occurrences inherit (see [Instance vs repeat](#instance-vs-repeat)),
  so a repeating activity must not re-ask it — the same reason `populate` nodes are exempt.
- **`repeat=-1` (local-only):** node stays referenceable by name, but does **not** inherit prior values, does **not** feed other nodes’ multi-version coalesce, and is **not** skip-suppressed against other `repeat=-1` occurrences of the same concept (each capture is fully independent — e.g. two different callers each injecting the same snippet activity both get their own, unsuppressed capture). Shares the export base with default `repeat=1`; uniqueness uses `_Vv_n` peer renumbering.

**Same-name value merge:** when several versions of a concept exist in one slot, calculates and expression refs may merge **all** prior versions (`GET_INHERITED_VALUE` → ODK `coalesce`). See `feature/advanced-merge-calc.md`.

**Reading a captured value — `GetRepeatedValue`:** in any calculate or relevance expression:

```text
GetRepeatedValue("<concept name>"[, <slot>])
```

| Authored | Meaning |
|----------|---------|
| `GetRepeatedValue("weight", 2)` | Capture at `repeat=2` only (never falls back to another slot) |
| `GetRepeatedValue("weight")` | Latest capture so far this consultation, any slot |

With an explicit slot it behaves like a plain concept reference — including merging several
versions of that concept via `coalesce` — but **restricted to the requested slot**:

```text
integer  name=weight  repeat=1     "Weight at triage"
integer  name=weight  repeat=2     "Weight after treatment"

calculate  name=weight_delta
  GetRepeatedValue("weight", 2) - GetRepeatedValue("weight", 1)
```

exports to ODK as `coalesce(${weight_Rr_2},'') - coalesce(${weight},'')`.

Omit the slot for confirm-and-overwrite: show the value already collected, re-ask into a new
slot if it is wrong, then read `GetRepeatedValue("weight")` again so downstream logic picks up
the correction.

- An explicit slot must be a **literal integer** — it is resolved while the graph is built,
  before any answer exists.
- The matching capture must sit **earlier in the flow**. If none is processed yet, the
  reference is unresolved — there is no silent fallback to an empty calculate / `1`.
- `GetRepeatedValue("x", -1)` addresses a local-only node and never merges encounter slots.
- Supported on XLSForm/ODK and CHT. FHIR/OpenSRP supports the explicit-slot form; omit-slot
  (latest across slots) is XLSForm/CHT first.

Full specification: `feature/20260821-get-repeated-value-operation.md` (explicit slot) and
`feature/20260825-get-repeated-value-latest.md` (optional slot).

**Content version — `GetContentVersion()`:** returns the build version of the exported
content as a string. Declare a calculate (e.g. `content_version`, expression
`GetContentVersion()`) and show it with `${content_version}`. XLSForm renders `version()`;
FHIR renders `Helper.GetContentVersion()` in CQL and the version literal in FHIRPath. There is
no implicit `version` reference outside XLSForm. See `fix/20261116-content-version-reference.md`.

**Not yet usable in expressions:** `GetRepeated` (returns a resource, not a value),
`GetNumberOfRepeat`, and the history accessors `GetHistoryValue` /
`GetHistoryObservationValue` / `GetHistoryConditionValue`. These exist as **generated Helper CQL**
only — reach the same data from an expression by declaring a `populate` node (`context=history`)
and referencing it by name. The history accessors are *not* inherently FHIR-only: CHT already
serves `context=history` populate nodes from the contact summary
(`instance('contact-summary')/context/<concept>`), so making them callable from expressions is a
matter of desugaring them into generated populate nodes — see
`feature/20260821-get-repeated-value-operation.md` §14.1.

**FHIR / OpenSRP:** non-default repeat slots emit Questionnaire item extensions and
repeat-aware Helper CQL (`GetRepeatedValue`, `GetNumberOfRepeat`, `GetHistoryValue`). See
[OpenSRP / FHIR-Core Export](./open-srp-export.md#concept-repeat-fhir--cql).

Full concept-repeat specification: `feature/concept-repeat.md` (status: Implemented).

## Edge labels (conditional flow)

Arrow labels (draw.io) and edge `value`s (YAML) are interpreted as branch semantics by
the same routine (`process_edge_label` in `xml_to_tricc.py`). Labels are case-insensitive
unless noted.

| Label pattern | Meaning | Typical source node |
|---------------|---------|---------------------|
| `yes`, `oui` | Affirmative branch | `select_yesno`, `rhombus` |
| `no`, `non` | Negative / exclusive branch | `select_yesno`, `rhombus`, calculates |
| `follow`, `suivre`, `continue` | Continue without branching | `select_yesno`, `rhombus` |
| *(empty)* | Treated as **yes** on `rhombus` out-edges | `rhombus` |
| Integer factor (`-1`, `+2`, `3`, …) | **Yes** branch with optional score factor | `rhombus`, selects, calculates |
| Reserved expression tokens | Condition edge → may insert a nested `rhombus` | Any calculate-capable node |
| `Answer("<code>")` | Condition on the answer, as CQL; `<code>` is the answer concept (option concept code or name): `"<option name>" in $this` (select_one / select_multiple), `$this is true` / `$this is false` for `Answer("yes")` / `Answer("no")` (select_yesno); inserts a rhombus like any condition edge. `Answer('<code>')` is still read | `select_one`, `select_multiple`, `select_yesno` |

In a CQL condition, the answer side of `in` / `contains` is a code: `"rash" in $this` and
`'rash' in $this` both mean `selected(${q}, 'rash')`. The identifier is never read as a node.

Every out-edge of a `select_yesno` needs `yes`, `no` or `follow`: an unlabelled one stops
the conversion. In YAML, a `select_yesno` without `options` gets the built-in yes / no
options (list `yes_no`), as in draw.io.

**Integer factors on rhombus:** a numeric out-edge label (for example `-1` on a
condition gate feeding a `count` node) is treated as an affirmative (**yes**) path.
When the factor is not `1`, TRICC inserts a **`factor`** node (`TriccNodeFactor`) with
`path` set to the source and `reference` set to the numeric value. This is a
non-display sequence calculate (like `rhombus` / `wait`), not a regular `calculate`
with both `reference` and `prev_nodes`. Expression: **if path then factor else 0**.
This supports clinical scoring patterns (e.g. subtract points when a risk factor is present).

## Sequence-node semantics (from visual authoring guidance)

- **Rhombus**: conditional split using `reference` (condition) and labeled out-edges.
  Use `Yes` / `No` / `Continue` / `Follow`, or integer factors as above.
- **GoTo**: placeholder link to another activity/tab, replaced during graph construction.
- **Start nodes**: `start` begins process; `activity_start` begins activity.
  `activity_start` may also carry `process` (cpg-common-process name for FHIR export)
  and `repeat` (activity-wide concept capture slot).
- **Wait**: ensures downstream progression only after referenced nodes are reached.
- **Bridge**: merge helper for readability when many paths converge.
- **Ends**:
  - `activity_end`: marks activity completion.
  - `end`: terminates encounter/process path.

The segments (pages with a `start` and a `process`) run one after the other: the processes in
care order (the custom processes of `tricc.yaml` `processes:` by their number), the segments of one process in the order of the intervention's `activity` list,
each waiting for the previous one. An `end` reached in a segment therefore stops every later
segment, of the same process or of a later one, never an earlier one.

## Experimental page behavior

If the activity root has `status="experimental"`, TRICC limits page processing intentionally.
This behavior is implemented in `create_activity` inside `tricc_oo/converters/xml_to_tricc.py`.

Use this to keep draft content present in source diagrams without full production processing.
