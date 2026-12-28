# Intervention segments, and dispatch: calling one activity, block or segment chosen by a decision table

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Approved (2026-12-24, RFC #207); phases 1–2 implemented on `feature/dmn-dispatch`, review fixes per the shared contract C1–C15 (2026-12-24); amended 2026-12-27 (`OutputStrategy()`, `inline` dispatch) on `feature/dispatch-amend` |
| **Branch target** | `feature/dmn-dispatch` → `develop` |
| **Scope**         | `tricc_oo/models` (`project_config`: interventions, decision tables), `strategies/input/yaml.py`, `strategies/input/drawio.py`, `converters/decision_table.py`, `converters/cql_to_operation.py` (static functions), the static evaluator (lib phase 6), the walkthrough, `strategies/output/base_output_strategy.py`, `capabilities/*` (`runtime_segment_dispatch` feature), `tricc_oo/lang/errors.json` |
| **Related**       | `../tricc-frontend/feature/20260826-deduced-process-wrapper.md` (taken up in §2.1); `20261111-block-params-and-start-node.md` §7 (static evaluation and pruning, phase 6), §18 (closed blocks); `20261123-decision-tables.md` (tables, hit policies, IFS expansion); `20261123-dmn-named-overrides.md` (binding inputs by name); `20261217-output-options.md` (RFC #197, output options); `../RFC-block-kinds-draft.md` (abstract blocks, `kind`); `../tricc-frontend/feature/20261028-snippets-tab-and-params.md` §7 (Configuration choice, preview) |
| **RFC**           | #207 |
| **tricc-frontend** | SwissTPH/tricc-frontend#180 (the segments view, the dispatch node and its table, the preview per output). |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Business description

### The problem

The same guideline is exported to several platforms, and some steps must differ between them.
Registration is the first case in the Global ALMANACH: CHT registers the patient as a contact
(`registration`), FHIR / OpenSRP use `registration-fhir`, and a deployment with no patient
registry uses `registration-2`. Today the segment links to one of them, and switching means
editing the drawing.

Three ways to choose were considered and set aside:

- **A condition on each call** ("applies when"). Nothing checks that the conditions exclude each
  other: two activities can both run, or none.
- **An abstract activity with implementations** (each implementation says when it applies). The
  call site shows one activity and hides the choice: a clinician reading the page cannot tell what
  will run, or why.
- **A substitution list in the output options.** Invisible on the canvas, and drifts silently
  when activities are renamed.

### The proposal

A **dispatch**: a call whose target is picked by a decision table. The table's rows say which
activity, block or segment to call, and under which conditions. Its hit policy guarantees that at
most one row is chosen.

- The **choice is visible** where the call is: the dispatch shows its table, one row per target,
  and each row links to its page.
- **Exclusivity is checked**: a `unique` table with overlapping rows is an error, as for any
  table (`E_DMN_OVERLAP`); a `first` table takes the first matching row.
- The call binds the table's inputs, like any `DMN(…)` call. A binding can read **export
  settings** (which output is built, what it supports, its options, block and intervention
  parameters): these are known when the questionnaire is built, so the choice is made at export
  and only the chosen page is in the form.
- A binding can also read **patient data**. Then the choice is made at run time: every target is
  in the form, and only the one its row selects is shown (relevance in XLSForm, `enableWhen` in
  FHIR).
- A dispatch can sit **in a page** (a dispatch node, in place of a Go to or a Use block) or **in an
  intervention's segments**, to choose which activity runs as a segment (§2).

### What it looks like

An implementer adds a table `registration_variant` and replaces the segment's Go to with a
dispatch node that binds `registry` to `HasCapability('patient')` and `outputStrategy` to
`OutputStrategy()`. On
the canvas the node shows:

| Has a patient registry | Output strategy | Calls |
| --- | --- | --- |
| yes | cht, cht_hf | Registration (CHT contact) |
| yes | - | Registration (FHIR) |
| no | - | Registration (no registry) |

The preview, for "CHT", highlights the first row and dims the two other pages. The export
report lists, per output, the row chosen and the pages left out.

### Who writes what

Choosing by platform or deployment is the IT specialist's job: the clinician sees the call and
the table, and does not have to write it. When a table also reads patient data, it is the IT
specialist who decides that the choice is made at run time.

### Out of scope

- Choosing several targets (`collect`).
- Changing which interventions an output builds (`outputs.<key>.interventions`, RFC #197).

---

## Part II — Technical specification

### 1. Design

**1.1 The table.** An ordinary decision table (`20261123-decision-tables.md`), with an output
column of a new type, `activity`, and three new optional fields:

```yaml
id: registration_variant
hit_policy: unique                 # unique or first; collect (or any other) is E_DISPATCH_HIT_POLICY
runtime_abstract: null             # or the id of an abstract block (§4); any other value is E_DISPATCH_KIND until §4
on_no_match: error                 # error (default) or skip
inputs:
  - { name: registry, type: boolean }
  - { name: outputStrategy, type: string }
outputs:
  - { name: target, type: activity }   # an activity, block or segment id of the project
  # - { name: args.site, type: string } # per-row block arguments (§3.3), only when runtime_abstract is null
rules:
  - [ true,  "cht, cht_hf", registration ]
  - [ true,  "-",           registration-fhir ]
  - [ false, "-",           registration-2 ]
```

- Inputs are declared as today: a name, a type, an optional `concept`. A dispatch table may have
  **no inputs**: its first row (or its only row) always matches.
- A row's target may be **`null`: nothing is called**. An empty cell, `null` or `-` in the
  `activity` column all mean `null` (the editor writes YAML `null`). A target names an activity or
  block **by id** only, never by name (C9). "Only when X" is a table with one row
  `[X, the-activity]` and `on_no_match: skip`, or two rows ending in `null`. This replaces
  applicability on segments (§2.1): one model, even if a one-row table is more than strictly
  needed.
- A table with an `activity` column is a **dispatch table**. It can only be used by a dispatch
  (§1.2, §2); `DMN(…)` on it is `E_DISPATCH_TABLE_IN_EXPRESSION`.

**1.2 Binding the inputs.** A dispatch binds the table's inputs by name, with the rules of a
`DMN(…)` call with a `Tuple{…}` (`20261123-dmn-named-overrides.md`): a bound input takes the
expression, evaluated where the dispatch is; an unbound input takes its column concept; an
unbound input with no concept is an error, `E_DISPATCH_INPUT_UNBOUND` (C7; an explicit
`inputs: {x: null}` is a bound null); an unknown name is `E_CALL_ARG_UNKNOWN`. Binding names match
input names exactly, case included (C11).

```yaml
inputs:
  registry: "HasCapability('patient')"
  outputStrategy: "OutputStrategy()"
```

**1.3 Static functions.** Known at export, one value per output being built:

| Function | Value |
| --- | --- |
| `OutputStrategy()` | the key of the output's capability statement (`cht`, `cht_hf`, `fhir`, `opensrp`, …; RFC #197 §1.3) |
| `HasCapability(name)` | true when `name` is in the statement's `features`, `retrieval_contexts` or `populate_contexts` |
| `OutputOption(path)` | the value of `outputs.<key>.<path>` after defaults (RFC #197), or null |

They are static in the sense of lib §7.1, like a parameter (`{{p}}`), and **allowed in any
expression**. When `tricc.yaml` has no `capabilities:` (or none for that output) they read the
statement TRICC ships for the output (`tricc_oo/data/capabilities/`, copies of `capabilities/*`), so
`HasCapability()` is never unresolved for a known output (C14). `HasCapability()` is the main tool to
choose by output; `OutputStrategy()` is the option when a capability does not say it. (It was called
`Output()` until 2026-12-27, never released: an input called "output" next to the table's output
column, `target`, confused authors. There is no alias; `Output()` is now an unknown function.) The
static evaluator folds them wherever they appear (opportunistic folding, lib §7.3); a static decision (Configuration choice) or a static dispatch requires them to fold.

### 2. Segments in the intervention, and dispatch between them

**2.1 Intervention segments.** In `tricc.yaml`, an intervention lists its segments: which activity
runs in which process, in order. This takes up `../tricc-frontend/feature/20260826-deduced-process-wrapper.md`.

```yaml
interventions:
  - id: child
    segments:
      - process: registration
        dispatch: registration_variant
        inputs: { registry: "HasCapability('patient')", outputStrategy: "OutputStrategy()" }
      - { process: registration, activity: follow-up-child }      # a 2nd segment of the same process
      - { process: registration, activity: danger-signs }
      - { process: history-and-physical, activity: weight-measurement }
      - process: history-and-physical
        dispatch: when_stabilised           # rows: [true, symptoms-child]; on_no_match: skip
        inputs: { stabilised: 'not (not "stabilised") and not "danger_sign"' }
```

- An entry has `process` (a CPG process or a custom process, below), then `activity` (an id) or `dispatch` + `inputs`
  (§2.2), and optionally `args`. Nothing else: **no applicability** on a segment; a segment that
  runs only under a condition is a dispatch (§1.1, `null` target or `skip`). Logic that needs more
  is drawn in the activity.
- **Process order.** Each process has a number, in hundreds, from `PROCESS_ORDER`
  (`tricc_oo/visitors/utils.py`, CPG order: triage 100, emergency-care 200, registration 300, …;
  the FHIR / OpenSRP process orders use the same values, C2). Segments run in that order.
  **Several entries may have the same process**, as several segment pages can today: they keep
  their list order and the second gets the number + 1, the third + 2 (registration 300, 301, 302).
  More than nine is `E_SEGMENT_PROCESS_FULL`. The CPG map is hard-coded in tricc_oo for now; it
  moves to the organisation's preferences when those exist.
- **Custom processes** (C2). A project declares them in `tricc.yaml`:

  ```yaml
  processes:
    - { id: follow-up-visit, after: registration }   # numbered after registration: 310
    - { id: pre-check }                               # no `after`: starts at 0
  ```

  A custom process after CPG process X gets X's number + 10 × k (k = 1, 2, … in declaration order
  among the customs after X); without `after`, 0, 10, 20 … in declaration order. `after` must name a
  CPG process, and an id may not be a CPG process, `main` or declared twice (`E_SEGMENT_PROCESS`;
  more than nine customs after one process too). A segment entry may name a CPG or a declared custom
  process; anything else is `E_SEGMENT_PROCESS`. `main` is reserved: never a segment's process. A
  **process label** is a label equal to a CPG process or a declared custom process. The process chain
  and the FHIR / OpenSRP process orders place a custom process by its number.
- **Any activity can be a segment.** Listing it in `segments:` makes it one (elevate); removing the
  entry makes it an ordinary activity again (downgrade). The page does not change: its root is
  `activity_start`, and a `start` root is read as `activity_start` in an intervention that has
  `segments:`.
- **`activity.process` becomes `labels`**: free tags on the activity, as on an intervention
  (`labels: [registration, child]`). A label that is a CPG process name (a key of
  `PROCESS_ORDER`, exact match) is a **process label**: the activity is meant to run as a segment
  of that process. No process label means an ordinary activity. A label never makes a page a
  segment by itself: only a `segments:` entry (or a drawn start page, below) does.
  - The editor no longer separates segments from activities. When an entry's process is chosen,
    it offers the activities with that process label first.
  - An entry without `process` takes the activity's process: the `process:` of a page rooted by
    `start` (C3), else its process label; none or several is `E_SEGMENT_PROCESS`. A dispatch entry
    without `process` takes the one process all its real targets share (C6). A process label that
    differs from the entry's process is not an error.
  - An old `process: x` on an activity is read as the label `x` and written as `labels`.
  - Labels are for authoring; tricc_oo reads them only for the process (this section and
    "Without `segments:`").
- **tricc_oo builds the segment pages.** For each entry, one page rooted by a main start with the
  entry's process and number, calling the activity (or the dispatch) with the entry's `args`. Its
  id is `<intervention>__<number>_<process>`, so two builds give the same names. A switch has a page
  per target, `<intervention>__<number>_<process>__<activity>`, and `__r<row>` (the target's first
  row) when rows call that activity with different `args.*` values. The pages join `project.pages` and the
  process chain (`execute_linked_process`) as drawn segment pages do. The runner builds each
  intervention on its own (`runner.py`), so segments of two interventions never merge.
- **The activity list is computed**: the segments' activities and the activities they reach. A
  `activity:` list may stay, for activities reached otherwise (by a task, a block); an activity in
  it that nothing reaches is reported, as today. Activities are looked up by id in every
  intervention's `activity:` list and the `activities/` folder; two different files with the same id
  are `W_ACTIVITY_ID_DUPLICATE` (naming both; the intervention's own file, else the first, is read).
- **Which interventions are planned.** An output plans (and writes `.tricc-segments/…` for) the
  interventions it builds (`outputs.<key>.interventions`) and the interventions they require (read
  for their concepts); a dispatch error in an intervention it does not build does not stop it.
- **Without `segments:`** an intervention works as today: the flat `activity:` list, and every
  page rooted by `start` is a segment of its process. **A page rooted by `start` keeps its
  `process:` exactly as written**, on read and on write, whatever its value (CPG, custom, `main`),
  and no label is required (C3); one with no `process` takes its one process label, several is
  `E_SEGMENT_PROCESS`. `labels` are for pages rooted by `activity_start`.
- **Mixing** (C4). An intervention with `segments:` may still list in `activity:` a page rooted by
  `start` if a segment entry runs it: that page is read as `activity_start`. A listed `start` page
  that no entry runs is `E_SEGMENT_MIXED`. In the editor, the first action that gives a legacy
  intervention `segments:` converts all its listed drawn pages into rows at once (C5); `segments: []`
  is never written, and the exporter rejects it.
- **draw.io projects** (no `tricc.yaml`) have no interventions: every page with a main start and a
  process is one segment, as today.

**2.2 Dispatch entry.** An entry with `dispatch` and `inputs` instead of `activity`.

- The targets are activities of the project, by id, ordinary or not.
- **Resolution at load**, per output, before the input strategy reads the files: the inputs are
  folded, the rows evaluated, and the entry is replaced by the chosen target's file. The other
  targets are not read for that output, nor the activities reached only from them (they stay
  listed in no build; `I_DISPATCH_RESOLVED` names them).
- No row, or a `null` target: `on_no_match: error` is `E_DISPATCH_NO_MATCH` naming the output;
  `skip` and a `null` target drop the entry.
- **Inputs that read patient data** leave rows under conditions. Each row's run-time condition is
  its own, and under `first` none of the earlier rows' (`not Coalesce(earlier, false)`).
  - **On / off** (C1): exactly one real target left, and the alternative is nothing (the other rows
    left have a `null` target, or no row matches). It is not a switch: **every output** writes the
    target's row condition as the relevance of the generated segment page, which gates its call and
    its end, so the rest of the process chain goes on when the segment is skipped. A table whose
    `on_no_match` is `error` but whose only row left holds under a condition is an on / off too: a
    run-time no match cannot raise `E_DISPATCH_NO_MATCH`.
  - **Switch**: two real targets or more, and the output's statement has the feature
    `runtime_segment_dispatch` (FHIR, OpenSRP): it gets the entry as a dispatch (the remaining rows,
    their conditions and targets) and writes the choice itself. It is not turned into one
    applicability per target: that would hide the choice from the author and lose the exclusivity
    check.
  - **Inline** (2026-12-27, replaces the former `first` kind and `W_DISPATCH_FIRST`): two real
    targets or more, on an output **without** `runtime_segment_dispatch` (ODK, CHT, …). Every target
    is inlined as its own segment page, with its row's condition as the page's relevance, made
    exclusive by the hit policy: under `first` a row's condition and not the earlier rows'
    conditions (`exclusive_conditions(rows, "first")`), under `unique` the row's condition. This
    generalises the on / off kind (one target, a relevance on every output) to several targets; the
    choice stays visible in the table and the hit policy keeps it exclusive. Pages are named as
    for a switch (`…__<activity>`, `__r<row>`). An activity reachable from several inlined targets
    keeps one instance per target page: each target page after the first of its entry has an
    **instance scope** (`x-tricc-instance-scope` on the generated page, 801, 802, … in the
    intervention), and its call and every Go to of the default instance in what it reaches take
    that instance (`TriccNodeActivity.instance_scope`, `DrawioStrategy.walkthrough_goto_node`).
    One shared instance would wait for both targets, which never both run. Question names stay
    unique in the form (the version suffixes of a concept asked twice, `temperature_Vv_2`).
    Nothing reachable from a target is left out: the targets are all built. `W_DISPATCH_PROVIDES` lists, per target,
    the concepts the other targets ask and it does not, as for a switch.
- **One algorithm** (C8). `resolve_entry` (`tricc_oo/converters/segments/dispatch.py`) is the reference;
  `tests/data/dispatch_vectors.json` holds cases `{name, table, entry_inputs, output,
  statement_features, expected}` (`static`, `onoff`, `switch`, `inline`, `error`) and a numbering
  section (custom processes, entries, numbers). tricc-frontend copies the file unchanged into its
  tests, and its preview uses the same algorithm.
- **Shared evaluation** (2026-12-27, PR #208). A dispatch table is evaluated by the regular
  decision-table code: `bind_dispatch_inputs` binds by name through `call_binding.bind_arguments`
  (`exact=True`: names keep their case, C11), and an input left out reads its column `concept` (else
  `E_DISPATCH_INPUT_UNBOUND`); `resolve_dispatch` folds each input for the output (a constant is a
  literal, any other input its parsed expression) and takes the rows from
  `decision_table.possible_rows`, the function a `DMN(…)` expansion builds its `IFS` / `LIST_IF` from.
  So a row's condition is a `TriccOperation` with the regular semantics (an `integer` column reads
  `FLOOR`, a quantity is converted, a null test reads the converted question), and
  `exclusive_conditions` builds `not Coalesce(earlier, false)` as operations. The segment page carries
  it as such: `x-tricc-relevance` on its start is the operation tree (`segments/pages.py`
  `encode_operation` / `decode_operation`), which `YamlStrategy` sets as the start's relevance without
  parsing CQL. Only the `activity` / `args.<param>` cells, the grouping by target and arguments and the
  page ids are dispatch's own.
- Targets and arguments: every row target must exist (`E_DISPATCH_TARGET_UNKNOWN`), an `args.<p>`
  value for a parameter its target does not declare is `E_DISPATCH_ARGS` (C12). A target is an
  activity with one set of `args.*` values: rows that call one activity with the same values are one
  target (a copied row), with different values one target each, so a switch page each. A non-null
  `runtime_abstract` is `E_DISPATCH_KIND` (C10, phase 4 not built).
- **Who has `runtime_segment_dispatch`: FHIR only, for now** (OpenSRP inherits it, its statement
  `extends` FHIR). FHIR writes one Questionnaire per remaining target, each started by its
  row condition; a concept that only some targets ask is simply missing from the encounter when
  another target ran. The export lists those concepts per target (`W_DISPATCH_PROVIDES`). The
  XLSForm outputs do not declare it: they inline every target (above), each target page with its
  own instances, so same-name concepts of two targets do not merge.
- **Applicability at export.** An activity whose applicability folds to `false` for an output is
  dropped from that output's build, with the activities reached only from it: a segment entry's
  activity, and a dispatch target (it counts as `null` for that output). **Not done yet**: an
  activity reached by a Go to keeps its folded `false` applicability and stays in the build (lib
  phase 6).

Segments and dispatch entries are resolved at load: they need no graph pruning (lib phase 6) and
ship first (phase 1).

### 3. Dispatch in a page, static (`runtime_abstract: null`)

**3.1 The node.** A new node type `dispatch`, allowed where a `goto` or a `block` is:

```yaml
- id: n_registration
  type: dispatch
  table: registration_variant
  inputs: { registry: "HasCapability('patient')", outputStrategy: "OutputStrategy()" }
  args: { }                        # block arguments for every row (optional)
  intent: Registration depends on where the form runs
```

In draw.io: a `goto`-styled shape with attribute `dispatch = <table id>`, `input.<name>`
attributes for the bindings and the usual `param.<name>` attributes.

**3.2 Resolution**, per output and per instance, in the prune step (lib §7.4), before linking.
Every input must fold, else `E_STATIC_UNRESOLVED` (lib §7.3) naming the table, the input and the
reference.

1. The rows are evaluated (the IFS expansion of `decision_table.py`, then folding, gives one
   constant).
2. One row: the node becomes a `goto` (activity) or a `block` (block) to its target, with the
   node's `args` and the row's arguments (§3.3). The other targets are not followed from this
   call (lib §7.4 step 5).
3. No row: `E_DISPATCH_NO_MATCH`, or with `skip` the node's previous nodes are connected to its
   next ones (pass-through) with `W_STATIC_EMPTY_PATH`.

**3.3 Targets.** Any activity or block, mixed. Each row may set block arguments in output columns
named `args.<param>`; a row's value wins over the node's `args`, which win over inheritance. An
argument a target does not declare is `E_DISPATCH_ARGS`.

**3.4 What the targets give back.** Targets need not produce the same concepts. When the chosen
target leaves a concept unproduced that a later node reads, the dead-concept policy decides
(lib §8): the export fails by default. The editor and the export report warn, per table, which
concepts some targets produce and others do not (`W_DISPATCH_PROVIDES`), so the gap is seen
before an export fails.

### 4. Dispatch in a page, at run time (`runtime_abstract: <abstract block>`)

**4.1 The contract.** `runtime_abstract` names an abstract block (block-kinds RFC): its
parameters and outputs are the signature.

- Every target is a block of that kind (`kind: <runtime_abstract>`), else `E_DISPATCH_KIND`.
- Arguments are on the node only, and match the abstract block's parameters; `args.*` columns are
  `E_DISPATCH_ARGS`.
- Bindings may read patient data as well as static values.
- Without `runtime_abstract`, a binding that does not fold is `E_STATIC_UNRESOLVED` (§3.2): the
  walkthrough cannot read "one of these pages" as one node unless they share a signature.

**4.2 Static pruning first.** The static parts are folded per output and the rows they rule out
are dropped. One row left gives a plain `block` call; none is as §3.2 step 3.

**4.3 The walkthrough.** With several rows left, the dispatch is **one closed block node** whose
outputs are the abstract block's outputs (their abstract concepts,
`20261106-block-outputs-and-abstract-concepts.md`). The walkthrough does not enter the targets:
later nodes read the abstract outputs, and the node is ready when its previous nodes are done and
its bindings and dynamic arguments are resolvable (§18.4). Each target is linked on its own as a
block instance (§18.4), and its linked inner graph is stored on the dispatch node with its row
condition.

**4.4 Export.** The base output strategy writes it for every output, with no capability needed:
it injects every remaining target's inner graph, each with the use's relevance AND its row
condition (the table's IFS, so exactly one is relevant): `relevant` in XLSForm, `enableWhen` in
FHIR. Each abstract output takes the value of the relevant target's output (a coalesce in row
order). A strategy may register its own handler instead (§18.4 handler registry).

**4.5 Dependencies.** Needs the closed blocks of §18 (a block stays one node until the export)
and abstract blocks (block-kinds RFC).

### 5. Validation and errors

| Rule | Severity | When |
| --- | --- | --- |
| `E_DISPATCH_TABLE_UNKNOWN` | error | a dispatch names no table of the project |
| `E_DISPATCH_TARGET_UNKNOWN` | error | a row's target is not an activity, block or segment of the project |
| `E_DISPATCH_TABLE_IN_EXPRESSION` | error | `DMN(…)` on a dispatch table |
| `E_DISPATCH_HIT_POLICY` | error | the hit policy of a dispatch table is not `unique` or `first` (`collect` included) |
| `E_DMN_OVERLAP` | error | (existing) two rows of a `unique` table can match together |
| `E_CALL_ARG_UNKNOWN` | error | (existing) a binding names no input of the table (names match exactly, case included), e.g. a segment row passing `outputStrategy` to a table without that input |
| `E_DISPATCH_INPUT_UNBOUND` | error | an input the dispatch does not bind and whose column has no `concept` |
| `E_STATIC_UNRESOLVED` | error | (lib §7.3) a binding of a static page dispatch does not fold |
| `E_DISPATCH_NO_MATCH` | error | no row is left for an output, and `on_no_match` is `error` |
| `E_DISPATCH_KIND` | error | `runtime_abstract` is not an abstract block, or a target is not of that kind (until §4: any non-null `runtime_abstract` used by a dispatch) |
| `E_DISPATCH_ARGS` | error | an argument the target does not declare; `args.*` columns with `runtime_abstract` |
| `E_SEGMENT_PROCESS` | error | a segment entry has no `process` and its activity not exactly one process; an entry's process is neither CPG nor declared custom, or is `main`; a start page without `segments:` and without `process` has several process labels; a `processes:` declaration that cannot be numbered |
| `E_SEGMENT_MIXED` | error | an intervention has `segments:` and also lists a page rooted by `start` that no entry runs |
| `E_SEGMENT_ENTRY` | error | an entry has both or neither of `activity` and `dispatch`, or a field outside §2.1 (`applicability` included), names an activity the project does not have, or two targets of its switch or inline dispatch give the same page id (`a.b`, `a_b`) |
| `E_SEGMENT_PROCESS_FULL` | error | more than nine entries of one process in an intervention |
| `W_ACTIVITY_ID_DUPLICATE` | warning | two different files define the same activity id (both named) |
| `W_DISPATCH_PROVIDES` | warning | targets of a static dispatch, or the targets left in a runtime segment dispatch, do not produce the same concepts; lists them per target |
| `W_STATIC_EMPTY_PATH` | warning | (lib §7.5) `on_no_match: skip` left no target in a page |
| `I_DISPATCH_RESOLVED` | info | per output and dispatch: the row chosen and the targets left out (prune report) |

Messages go to `tricc_oo/lang/errors.json` with `fix.export` / `fix.editor` and `message_cases`,
shared with DrawTRICC: its pending messages (`pending-lang.ts`) are copied verbatim (same codes, same
placeholders), so switching to `@tricc/lang` 1.5.0 changes nothing visible (C15).

### 6. Tests

- Tables: no inputs, a `null` target, the `activity` column, `args.*` columns, `runtime_abstract`, `on_no_match`; a dispatch
  table used in `DMN(…)`.
- Bindings: by name, unbound input from its concept, unknown name.
- Static functions: `OutputStrategy()`, `HasCapability()`, `OutputOption()` per statement, including
  `extends` (CHT HF from CHT) and option defaults; folded in an ordinary condition; `Output()` is not a
  static function (it does not fold).
- Intervention segments: built segment pages (ids stable across builds, calls); two entries
  with the same process numbered 300, 301 in list order; custom processes (after X, without after); `process` from the activity's process label; an old `process` read as a label;
  a `start` root read as `activity_start`; the computed activity list; an intervention without
  `segments:` builds as today; `E_SEGMENT_*`; equivalence: Global with drawn segment pages and
  with entries gives the same forms.
- Intervention dispatch: one row, no row (error / skip), several rows with and without
  `runtime_segment_dispatch` (switch, inline); activities reached only from a left-out segment are not
  built (a target left out at export; never under inline); a dispatch on a question of an earlier
  segment built for XLSForm (both targets, each page with its exclusive relevance) and FHIR (switch);
  a binding to an input the table does not declare (`E_CALL_ARG_UNKNOWN`); on / off
  built on CHT and FHIR (the segment skipped when its condition is false, the chain going on); a
  `first` table with several conditional rows on FHIR; `outputs.<key>.interventions` with segments;
  draw.io activities through segments; interventions with and without `segments:` in one project; a
  listed `start` page an entry runs; empty / `null` / `-` targets; the shared vectors
  (`tests/data/dispatch_vectors.json`).
- Static page dispatch: one row, no row, `first` vs `unique`, mixed activity / block targets,
  per-row arguments, a target left out is not built from that call.
- Runtime page dispatch: kind checks; pruning to one row gives a plain block call; the
  walkthrough reads the abstract outputs without entering the targets; XLSForm relevance and FHIR
  `enableWhen` make exactly one target relevant; coalesced outputs.
- Global ALMANACH: registration chosen by output; the CHT build contains `registration`, the FHIR
  and OpenSRP builds `registration-fhir`.

### 7. Phases

1. Intervention segments (§2.1). Global is the test project: `global-to-tricc.mjs` writes
   entries (the one-Go-to segment pages go, the gate decisions become one-row dispatch tables).
   The script stays a test fixture, apart from the app, and can be removed later.
2. Static functions (anywhere, folded where they can be), the dispatch table (`activity` column,
   `on_no_match`), dispatch entries (§2.2), `runtime_segment_dispatch` in the statements. Global
   registration chosen by output.
3. Lib phase 6 (static folding and pruning, `20261111-block-params-and-start-node.md` §7), if not
   done before.
4. Static page dispatch (§3): node, bindings, resolution, prune report. Global registration
   moved into the segment if wanted.
5. Runtime page dispatch (§4), after closed blocks (§18) and abstract blocks.

---

## Open questions

None.

## Decisions

- 2026-12-21: a dispatch table, not an abstract activity, chooses the target: the choice stays
  visible where the call is, and the hit policy makes the choice exclusive (@delcroip).
- 2026-12-21: patient data in a dispatch is the IT specialist's choice (@delcroip).
- 2026-12-21: a choice at run time in a page is allowed only when the table names an abstract
  block (`runtime_abstract`); the walkthrough reads the call as that block and does not enter the
  targets. With `runtime_abstract: null` the table is static and its targets can be any activity
  or block (@delcroip).
- 2026-12-21: per-row block arguments only when `runtime_abstract` is null; a target that then
  leaves later nodes without their concepts fails the export (@delcroip).
- 2026-12-21: the call binds `Output()` and the other export settings to the table's inputs, like
  any `DMN(…)` call; the table does not hold expressions (@delcroip).
- 2026-12-21: `Output()`, `HasCapability()` and `OutputOption()` are allowed in any expression,
  folded where they can be (@delcroip).
- 2026-12-21: a choice at run time in a page is injected with relevance / `enableWhen` by every
  output, with no capability. Only a choice at run time between segments depends on the output
  (`runtime_segment_dispatch`); without it the first row left is used, with a warning
  (@delcroip).
- 2026-12-21: tables live in `tables/` only; the editor shows them with the dispatch
  (@delcroip).
- 2026-12-21: "applies when" with static functions is kept for a single optional page; it may be
  deprecated later (@delcroip).
- 2026-12-21: segments and dispatch entries in the intervention come first: they need no graph
  pruning (@delcroip).
- 2026-12-21: a choice at run time between segments stays a dispatch that the output writes, not
  one applicability per target (hidden choice, no exclusivity) (@delcroip).
- 2026-12-21: an activity whose applicability folds to `false` at export is dropped from that
  output's build (@delcroip).
- 2026-12-21: the intervention lists its segments (`segments:`: process, activity or dispatch,
  args); tricc_oo builds the segment pages. Several segments may share a process.
  Any activity can be made a segment, or back, by adding or removing its entry; `activity.process`
  stays as a hint of the processes it is meant for (since 2026-12-24: a process label). draw.io projects keep one segment per page
  with a main start and a process (@delcroip).
- 2026-12-21: no applicability on a segment entry: a conditional segment is a dispatch. A dispatch
  table may have no inputs, and a row may have a `null` target (nothing called) (@delcroip).
- 2026-12-21: segments are numbered from `PROCESS_ORDER` (tens, hard-coded in tricc_oo until the
  organisation preferences exist); a second entry of the same process gets + 1 (@delcroip).
- 2026-12-21: `global-to-tricc.mjs` stays a test, apart from the app (@delcroip).
- 2026-12-21: the editor stops separating segments from activities; any activity may have a
  process hint (@delcroip).
- 2026-12-21: `runtime_segment_dispatch` is FHIR only for now; a concept missing from the
  encounter because another target ran is accepted (debatable). The XLSForm outputs do not
  declare it (@delcroip).
- 2026-12-21: a runtime segment dispatch lists, per target, the concepts the other targets ask and
  it does not (`W_DISPATCH_PROVIDES`) (@delcroip).
- 2026-12-24: `activity.process` becomes `labels` (free tags, like an intervention's labels); a
  label that is a CPG process name is a process label. A segment row looks for activities whose
  process labels match its process. An old `process` is read as a label (@delcroip).
- 2026-12-24: approved (@delcroip).
- 2026-12-24: C1, on / off segments: one target or nothing left after folding is the segment's
  start condition in every output (the row condition as the relevance of the segment page, its call
  and its ends); only 2+ targets need `runtime_segment_dispatch`, else the first row with
  `W_DISPATCH_FIRST` (@delcroip).
- 2026-12-24: C2, CPG processes in hundreds in `PROCESS_ORDER` (FHIR / OpenSRP orders follow);
  custom processes in `tricc.yaml` `processes:` (after X: X + 10 × k; without after: 0, 10, 20 …);
  `main` reserved; repeats + 1, more than nine `E_SEGMENT_PROCESS_FULL` (@delcroip).
- 2026-12-24: C3, a page rooted by `start` keeps its `process:` as written; `labels` are for
  `activity_start` pages (@delcroip).
- 2026-12-24: C4, a listed `start` page that a segment entry runs is read as `activity_start`; one
  that no entry runs is `E_SEGMENT_MIXED` (@delcroip).
- 2026-12-24: C5, the editor converts all listed drawn pages into rows at once when an intervention
  gets `segments:`; `segments: []` is never written (@delcroip).
- 2026-12-24: C6, a dispatch entry without `process` takes the one process label its real targets
  share (@delcroip).
- 2026-12-24: C7, an unbound dispatch input with no concept is `E_DISPATCH_INPUT_UNBOUND`; an explicit
  null binding round-trips (@delcroip).
- 2026-12-24: C8, the exporter's resolution is the reference, tested by `tests/data/dispatch_vectors.json`,
  which the editor copies unchanged (@delcroip).
- 2026-12-24: C9, an empty cell, `null` or `-` target is `null`; targets by id only (@delcroip).
- 2026-12-24: C10, any non-null `runtime_abstract` used by a dispatch is `E_DISPATCH_KIND` until
  phase 4 (@delcroip).
- 2026-12-24: C11, binding names match input names exactly (@delcroip).
- 2026-12-24: C12, an `args.<p>` value for a parameter the target does not declare is
  `E_DISPATCH_ARGS` (@delcroip).
- 2026-12-24: C13, `hit_policy: collect` on a dispatch table is `E_DISPATCH_HIT_POLICY` (@delcroip).
- 2026-12-24: C14, static functions read the bundled statement of the output when `tricc.yaml` has no
  `capabilities:` (@delcroip).
- 2026-12-24: C15, the editor's pending messages are copied verbatim from `errors.json` (@delcroip).
- 2026-12-27: a dispatch target is an activity with one set of `args.*` values. Rows that call one
  activity with the same values are one target (a copied row, one page); with different values each
  set is its own target, so its own switch page, whose id gets `__r<row>` (the first row of that set).
  Without `runtime_segment_dispatch` the first row left is used, with its own values
  (`W_DISPATCH_FIRST`). The row number is added only in this case: two different activities whose
  page ids coincide (`a.b`, `a_b`) stay `E_SEGMENT_ENTRY`. Replaces the 2026-12-26 `E_DISPATCH_ARGS`
  rule (review of #208, @delcroip).
- 2026-12-27: rename the static function `Output()` to `OutputStrategy()` (the input column
  authors write becomes e.g. `outputStrategy: OutputStrategy()`), with no deprecated alias and no
  warning: `Output()` was never released or used, so it is simply an unknown function now. Reason:
  an input called "output" next to the table's output column (`target`) confuses authors;
  `HasCapability` is the main tool, `OutputStrategy()` an option (@delcroip).
- 2026-12-27: a segment row passing an input the dispatch table does not declare stays an error
  (`E_CALL_ARG_UNKNOWN`): no change; both repos agree and a test covers it (a shared vector)
  (@delcroip).
- 2026-12-27: live dispatch fallback: a dispatch whose inputs are only known on the device, on an
  output without the feature `runtime_segment_dispatch` (ODK, CHT, …), no longer takes the first row
  with `W_DISPATCH_FIRST`. Every target is inlined as its own segment page with its row's condition as
  relevance, made exclusive per the hit policy (`first`: a row's condition and not the earlier rows'
  conditions, as `exclusive_conditions(rows, "first")` computes; `unique`: the row's condition). This
  generalises the `onoff` kind (one target, relevance on every output) to several targets; the kind is
  `inline` (replaces `first`; `static`, `onoff`, `switch` stay). Outputs with
  `runtime_segment_dispatch` (FHIR, OpenSRP) keep `switch`. Activities reachable from several inlined
  targets: each target page keeps its own instance (as two segments of the same process already do);
  question names stay unique in the XLSForm (suffixes as for repeated pages), and nothing reachable
  from a target is dropped (the rule "activities reached only from targets left out are not built"
  does not apply to inline). `W_DISPATCH_FIRST` is retired: removed from `errors.json` and its message
  cases (no catalogue test requires a code to stay) (@delcroip).
- 2026-12-27 (choices made while amending, closest to the decisions above): an `inline` vector's
  `expected` has the shape of a `switch` one (`targets`, and `rows` when one activity has several sets
  of `args.*`); an inline dispatch reports `W_DISPATCH_PROVIDES` as a switch does; `@tricc/lang` 1.5.0. The spec keeps its file
  name (amendments on this branch, as the 2026-12-26 and 2026-12-27 review decisions, do not rename
  it, so the many references in code, lang files and the editor stay valid).
- 2026-12-27 (found while implementing): an activity reached from two target pages deadlocked the
  walk when both shared one instance (it waited for both targets), on inline and on the existing FHIR
  switch alike. Each target page after the first of its entry now has an instance scope (801, 802, …
  per intervention, far from the instances authors write and below the snippet band 900000+) that its
  call and the default-instance Go to calls of what it reaches take; switch pages get it too, a fix
  within "each target page keeps its own instance". Two plain segment entries that reach one activity
  still share it and still deadlock, as before this amendment (out of scope here).
- 2026-12-26: an empty, `-` or `null` cell of an `args.<p>` column gives no argument, as a target cell
  gives no target (C9): the entry's own `args` value is kept (review of #208).
- 2026-12-26: the names of every entry (activity, dispatch table, row targets) are checked before the
  processes are derived and before `E_SEGMENT_MIXED`, so a wrong name is `E_SEGMENT_ENTRY`,
  `E_DISPATCH_TABLE_UNKNOWN` or `E_DISPATCH_TARGET_UNKNOWN`, never `E_SEGMENT_PROCESS` (review of #208).
- 2026-12-27: dispatch evaluates its table with the shared decision-table code (`possible_rows`,
  `bind_arguments`), and its conditions are operations, not CQL text: the segment page carries the
  operation tree (`x-tricc-relevance`) instead of CQL that `YamlStrategy` parsed again. One difference
  with a table call stays: an unbound input reads its `concept` at once (no walk binds it later).
  `dispatch_vectors.json` is unchanged (@delcroip).
