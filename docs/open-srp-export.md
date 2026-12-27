# OpenSRP / FHIR-Core Export

TRICC can export draw.io clinical decision support diagrams to a full
[FHIR R4](https://hl7.org/fhir/R4/) bundle compatible with
[OpenSRP 2 / FHIR-Core](https://docs.opensrp.io/fhir-core/).

---

## Overview

The `OpenSRPStrategy` extends the base `FHIRStrategy` and produces:

| Resource | Description |
|---|---|
| `Questionnaire` | SDC-profiled questionnaire with `enableWhenExpression` / `calculatedExpression` |
| `Library` | CQL logic library (one per cpg-common-process + shared helper) |
| `StructureMap` | Extraction map (Questionnaire → FHIR resources) |
| `ValueSet` | One per `select_one` / `select_multiple` question |
| `PlanDefinition` (Intervention) | **One per project** (today: one project = one Intervention); one wrapper action carrying `available-care` once, nested with one child `action` per **non-empty** process, **`definitionCanonical` → Questionnaire** (Start care / due now); each child's `trigger` is its own process named-event, plus `tricc-process`/`tricc-process-order` extensions |
| `StructureMap` (Task) | Optional Task maps for **upcoming planning** only (Questionnaire not due now) |
| `Composition` | Package manifest (not the openSRP app-id shell) |
| `Binary` | Image binaries only. Question/answer illustrations reference them from SDC `itemMedia` / `itemAnswerMedia` (`contentType` + `url: Binary/<id>`). Bytes stay on the shared `Binary` so one picture can be reused. The OpenSRP shell app configs (`application`, `sync`, …) are a separate Composition and are not generated here. |

**Artifact mode:** JSON only (no FSH dual-write). Empty questionnaires (`item: []`) are dropped.

**Launch rule:** Start care launches the **Questionnaire** now. Wrapping a Questionnaire in a
**Task** is reserved for the **planning** feature when the form is **not due now** (see
`feature/opensrp-register.md` §2.1 and `feature/opensrp-export-hygiene.md` §4).

---

## Quick Start

```bash
# Convert a draw.io file to OpenSRP FHIR-Core output
python tests/build.py \
  -i tests/data/demo.drawio \
  -o tests/output/opensrp/ \
  -O OpenSRPStrategy \
  -d my_form_id
```

### Output directory layout

```
tests/output/opensrp/
├── questionnaire/
│   └── Questionnaire-questionnaire-main.json   # readable name; id inside is UUID
├── library/
│   ├── Library-demo-tricc-Helper.json
│   └── Library-demo-tricc-main.json
├── plan-definition/
│   └── PlanDefinition-demo-tricc-intervention-PD.json   # 1 project = 1 Intervention; action[] = 1 per process
├── structure-map/
│   ├── StructureMap-demo-tricc-main-extract.json
│   ├── StructureMap-demo-tricc-main-extract.map
│   ├── StructureMap-demo-tricc-main-task.json
│   └── StructureMap-demo-tricc-main-task.map
├── binary/
│   └── Binary-<image-uuid>.json   # question/answer illustrations
├── Composition.json            # id inside is UUID
├── push-to-fhir.sh             # PUT {resourceType}/{json.id} — never the filename
├── compile-structuremap.sh + CompileStructureMap.java   # FML → StructureMap JSON
├── compile-cql.sh + CompileCql.java                     # library/*.cql → ELM JSON
└── env.fhir.example
```

Package **filenames** are human-readable. Server REST paths use the JSON **`id`**
(UUID). `push-to-fhir.sh` always reads `resourceType` + `id` from the file body.

### Target app id

An OpenSRP app only downloads the resources tagged with its own app id
(`meta.tag` `https://smartregister.org/app-id|<app id>`). The export tags every resource of the
package (Questionnaire, Library, StructureMap, ValueSet, PlanDefinition, Binary, Composition)
with the app id(s), taken from, in order (`feature/20261216-opensrp-app-id.md`):

1. `--app-id bkm` on the command line (`tricc` or `tests/build.py`; repeat or comma-separate);
2. `tricc.yaml`:

   ```yaml
   outputs:
     opensrp:
       app_id: bkm          # or a list: [bkm, cdss]
   ```

3. the `OPENSRP_APP_ID` / `FHIR_APP_ID` environment variables (kept for compatibility);
4. `cdss`, with a `W_OPENSRP_APP_ID_DEFAULT` warning. The setting will be required later.

The log says `app_id tag=<ids> (from <source>)`. An id is letters, digits, `.`, `_` or `-`;
anything else stops with `E_OPENSRP_APP_ID`. Several ids give one tag each, so one package can
serve several apps. The Composition `identifier` stays the TRICC package identifier.

The ids are written to `APP_ID=` in `env.fhir.example` (and the first one in the Postman
environment). An existing `.env` is never overwritten: when its `APP_ID` differs, the export
warns.

### Push export to a FHIR server

After export, the package root contains `push-to-fhir.sh`, `compile-structuremap.sh`,
`compile-cql.sh`, `env.fhir.example`, and a **`.env` seeded only if it does not already exist**
(re-export will not overwrite your credentials).

StructureMaps are authored as FML (`.map`). The JSON `group[]` TRicc writes is a
shell only. **`push-to-fhir.sh` compiles each sibling `.map` with HAPI
`StructureMapUtilities.parse` and PUTs that result.** A failed compile refuses
to upload the stub (OpenSRP executes JSON groups, not `text.div`).

```bash
cd tests/output/opensrp/<form_id>/
# edit .env (created once from env.fhir.example); secrets can go in .secrets

./push-to-fhir.sh
# or HAPI direct (no auth):
SKIP_AUTH=1 FHIR_BASE_URL=http://localhost:8082/fhir ./push-to-fhir.sh
```

The compiler needs `java` plus either a JDK (`javac`), Docker (`eclipse-temurin`),
or `FHIR_SM_COMPILER_JAR` / `FHIR_SM_COMPILER_CLASSPATH`. Postman uploads must
use the compiled JSON, not the stub file.

**CQL Libraries are uploaded with their compiled ELM** (`feature/20261208-opensrp-library-elm.md`),
so the app does not compile the CQL on the phone on first use. Before any upload,
`push-to-fhir.sh` runs `compile-cql.sh library/ <tmp>` once; each Library is then PUT with
`{contentType: "application/elm+json", data: <base64>}` after its `text/cql` content. The ELM is
compacted first (no annotated CQL source, `localId` or `locator`; the `CqlToElmInfo` annotation
stays): about a tenth of the size, so the app can download all Libraries in one bundle.

- The translator is `info.cqframework:cql-to-elm` **3.8.0** with the options of the app's engine
  (android-fhir `FhirOperator`, cqf-fhir-cql 3.8 `CqlOptions.defaultOptions()`):
  `EnableAnnotations, EnableLocators, DisableListDemotion, DisableListPromotion`,
  `SignatureLevel.All`, compatibility level 1.5, error level Info. The engine compares these
  with the `CqlToElmInfo` annotation of the ELM and recompiles the CQL when they differ, so only
  change `FHIR_CQL_TRANSLATOR_VERSION` / `FHIR_CQL_OPTIONS` when the app changes.
- Includes (the Helper) are resolved from `library/` by each file's `library "<name>"` line.
- A Library that does not translate stops the package (`E_CQL_COMPILE`, translator messages
  with line:column); nothing is uploaded.
- No Java and no docker: a warning, and the Libraries go up as CQL only (as before).
  `SKIP_CQL_COMPILE=1` does the same on purpose. `CQL_ELM_DIR=<dir>` keeps the ELM.
- Jars resolve like the FML compiler: `FHIR_CQL_COMPILER_JAR`, `FHIR_CQL_COMPILER_CLASSPATH`,
  else pinned Maven Central jars cached in `~/.cache/tricc/cql-to-elm-compiler/<version>/`,
  `CompileCql.java` built with `javac` (`JAVA_HOME` first) or the `eclipse-temurin` image.

Settings are read from `.env`, then `.secrets` (later wins); a variable already set in the
environment wins over both, e.g. `FHIR_BASE_URL=… ./push-to-fhir.sh`.
Do **not** commit `.env` / `.secrets`.

`APP_ID` is the app id(s) of the package (comma-separated; the gateway `App-Id` header uses the
first). When the package is not tagged for `APP_ID`, the script warns: the upload works but the
app will not see it. `RETAG=1` replaces the app-id tags of every resource by `APP_ID` before
the PUT, to publish an export for another app without regenerating it:

```bash
APP_ID=bkm RETAG=1 ./push-to-fhir.sh
```

Template sources:
`tricc_oo/strategies/output/templates/opensrp/`.
---

## Architecture

### Class hierarchy

```
BaseOutPutStrategy
└── FHIRStrategy          (standard FHIR SDC — Questionnaire, Library, StructureMap, ValueSet, Binary)
    └── OpenSRPStrategy   (adds PlanDefinition+Task AD, StructureMap, Composition)
```

### Processing pipeline

The four `process_*` walks use the **shared** output callback contract
(`node`, `processed_nodes`, `stashed_nodes`, `process`, `warn`). OpenSRP extra
resources are **not** produced by that walk — they are assembled in `export()`
after the FHIR Questionnaire / CQL / StructureMap walks complete.

```
execute()
  ├── process_base()       → generate_base(node)      builds Questionnaire items
  │                         (authored next-node order; then sort by path_len)
  ├── process_relevance()  → generate_relevance(node)  adds enableWhenExpression (FHIRPath)
  ├── process_calculate()  → generate_calculate(node)  adds CQL defines + calculatedExpression
  ├── process_export()     → generate_export(node)     builds StructureMap rules
  ├── _sanitize_questionnaires() / _prune_unused_hidden_calculates()
  ├── _prune_empty_groups()  → drop `group` items left with no children
  └── export()
        ├── [FHIRStrategy] write questionnaire/, library/, structure-map/, ValueSet/, binary/
        └── [OpenSRPStrategy]
              ├── _prune_empty_questionnaires()     → drop Q with no answerable item
              ├── generate_intervention_plandefinition() → single PD, 1 action/process
              ├── generate_task_structuremap()      → Task map + next Task on done
              ├── _wire_questionnaire_extensions()  → cqlInputResources + planDefinitions on Q
              ├── generate_composition()            → Composition.json
              └── _write_image_binaries()           → binary/Binary-<uuid>.json
```

See `feature/20260824-output-walk-context.md`.

### Empty questionnaires are never emitted

A Questionnaire is **empty** when it holds no answerable item *at any depth*: `group` and
`display` items are structural, so a tree built only from them renders nothing. A page that
is just a start node produces exactly that shape — a single childless `group` — which also
violates FHIR invariant `que-1` ("Group items must have nested items").

`_prune_empty_questionnaires()` drops such a process before PlanDefinition, StructureMap and
Composition generation, together with its per-process CQL defines, Library, extraction map
and StructureMaps, and logs a warning naming the process. Nothing downstream can then
reference it. See `fix/20260909-opensrp-empty-main-questionnaire-dangling-library.md`.

---

## Boolean / yes-no questions

Visible `select_yesno` items (and a `select_one` whose two options are a yes/no
pair) export as native FHIR `boolean`. OpenSRP also attaches a rendering hint so
the app lays Yes and No **side by side**:

```json
{
  "url": "http://hl7.org/fhir/StructureDefinition/questionnaire-choiceOrientation",
  "valueCode": "horizontal"
}
```

Hidden booleans (calculates, proposed diagnoses, waits) do not get the
extension. Generic `FHIRStrategy` export is unchanged. See
`feature/20260819-boolean-choice-orientation.md`.

---

## Help and hint messages

Draw.io **help-message** and **hint-message** boxes (copied onto the question as
`help` / `hint`) become nested `display` children of that Questionnaire item:

| Authoring | Child `linkId` | `questionnaire-itemControl` |
|-----------|----------------|-----------------------------|
| help-message | `<question>-help` | `help` |
| hint-message | `<question>-hint` | `flyover` |

Those codes are display item-controls; they are **not** put on the question
itself. Hidden items (calculates, diagnoses, waits) get neither child. The
children are display-only and are not extracted. See
`feature/20260824-fhir-help-hint-itemcontrol.md`.

---

## Text and formatting

Labels are authored as formatted text (bold, italic, lists, line breaks, or Markdown typed
into the label: `**bold**`, `* item`) and loaded as a ProseMirror document
(`feature/20261120-prosemirror-display-text.md`). FHIR `text`, `prefix` and `Coding.display`
are plain strings, so the export renders the document twice:

- **plain text** in `text` / `display`: the data dictionary's own wording (a CodeSystem
  concept display or `help` / `hint` designation that is not just the label) when there is
  one, else the label without formatting, with each `${…}` token shown as `…`;
- **the formatted label** next to it on `_text` / `_display`, chosen by the strategy
  parameter `text_format`:

  | `text_format` | Extension | Value |
  |---------------|-----------|-------|
  | `"markdown"` (default) | `http://hl7.org/fhir/StructureDefinition/rendering-markdown` | `valueMarkdown` |
  | `"html"` | `http://hl7.org/fhir/StructureDefinition/rendering-xhtml` | `valueString`, an XHTML `div` |

This covers question and note text, the help / hint display children and answer options.
No extension is written when the label is already plain and equals the text. Translations
carry the data dictionary text as it is. LHC-Forms renders both extensions; kotlin-fhir-data-capture shows `text`
only. See `fix/20261120-fhir-text-format.md`.

Lines follow what draw.io shows: each `div` line is a line, a blank line (`<div><br></div>`,
`<br><br>`, a `<br>` opening a line) stays one blank line, a `<br>` closing a line adds
nothing. In XHTML, lines one after the other are one `p` with `<br/>`; a blank line starts a
new `p`.

---

## cpg-common-process Mapping

Each draw.io **activity** is mapped to a
[cpg-common-process](https://build.fhir.org/ig/HL7/cqf-recommendations/CodeSystem-cpg-common-process.html)
named event via the `process` attribute on `TriccNodeMainStart`.

The `get_process(node)` function (in `tricc_oo/visitors/tricc.py`) walks the
TRICC graph upward to find the process name for any node:

1. If the node itself is a `TriccNodeMainStart` → return `node.process`
2. If the node's activity root is a `TriccNodeMainStart` → return `root.process`
3. Recurse on the activity
4. Fallback: walk `prev_nodes`

Supported process names (from `tricc_oo/visitors/utils.py`):

```
registration, triage, clinical-assessment, determine-diagnosis,
guideline-based-care, dispense-medications, discharge-referral-of-patient,
record-and-report, monitor-and-follow-up-of-patient,
alert-reminder-education-of-patient, guideline-based-care,
dispense-medications, discharge-referral-of-patient,
record-and-report, monitor-and-follow-up-of-patient
```

---

## Expression System

### Relevance (enableWhen)

Relevance conditions from the TRICC graph are converted to **FHIRPath** using
`convert_expression_to_fhirpath()` and attached as an SDC
`enableWhenExpression` extension:

```json
{
  "url": "http://hl7.org/fhir/uv/sdc/StructureDefinition/sdc-questionnaire-enableWhenExpression",
  "valueExpression": {
    "language": "text/fhirpath",
    "expression": "%resource.item.where(linkId='age').answer.value >= 18"
  }
}
```

### Required

An input is required by default. At input load, `1` / `yes` / `true` and
`0` / `no` / `false` become a boolean. Any other value is a boolean expression.

A boolean is `Questionnaire.item.required`. An expression is the SDC
`requiredExpression` slice: `cqf-expression` on the `required` primitive
(`_required`), FHIRPath, not a second item extension. Display, group, hidden
and trigger items do not carry it. A constant-false relevance still hides the
item and leaves `required` in place. The data-capture renderer ignores
`required` while `enableWhen` or `enableWhenExpression` is false.

### Option relevance (answerOptionsToggleExpression)

A `relevance` on a **select option** (not the question) is emitted as SDC
`answerOptionsToggleExpression` on the parent choice item. The expression is FHIRPath;
when it is true the listed option is shown, otherwise it is hidden. Options without
relevance stay enabled.

```json
{
  "url": "http://hl7.org/fhir/uv/sdc/StructureDefinition/sdc-questionnaire-answerOptionsToggleExpression",
  "extension": [
    {"url": "option", "valueCoding": {"code": "demo.angry", "display": "Angry"}},
    {
      "url": "expression",
      "valueExpression": {
        "language": "text/fhirpath",
        "expression": "%resource.item.where(linkId='demo_filter').answer.where($this.exists()).value = true"
      }
    }
  ]
}
```

See `fix/20260813-option-relevance-toggle.md`.

### Unique `linkId`s and unused hidden calculates

**Updated 2026-08-21** (`fix/20260821-opensrp-questionnaire-duplicate-calculates.md`):
the output walk can re-stash a node every time a predecessor is processed (diamond /
fan-in). XLSForm ignores the extra visits; FHIR `generate_base` used to append another
sibling item each time, so a hub calculate such as `needs_test` was emitted tens of
thousands of times on the registration Questionnaire — same `linkId`, no expression,
never referenced. That is invalid SDC (`linkId` must be unique) and unusable on device.

Rules (still **one Questionnaire per CPG process** — registration is not split):

| Rule | Behaviour |
|---|---|
| One item per `linkId` per Questionnaire | A re-visit of the same node, or a clone that shares the export name, does not append |
| One StructureMap extract group per concept + repeat | Versions (`p_age_years`, `p_age_years_Vv_1`) share one group and write one Observation from the **first non-null** answer, newest first. Repeat slot 2 is a second group. Duplicate group names make Android HAPI throw `Multiple possible matches for rule 'extract_p_age_years'` (`fix/20260824-structuremap-duplicate-extract-groups.md`). |
| Expressions attach to the Questionnaire that **holds** the item | `generate_calculate` / `generate_relevance` use `_segment_for_item`, never `node.segment or "main"` (that field is often unset) |
| Unused hidden calculates are omitted | After expressions and extraction rules are attached, a hidden calculate-like item is dropped from **this** Questionnaire when nothing here reads its `linkId` and **this** process does not extract it. A CQL `initialExpression` alone is not a keep-reason (graph-routing calculates fall back to `true`). Diagnosis anchors and other calculates with no persistable mapping are omitted when unused. Another process can still keep its own copy. |

Visible questions, groups, displays, and calculates that a remaining expression in the
same form reads are kept. Hidden populate / `load_*` items stay only when this process
extracts them or something here reads them (`fix/20260824-prune-unused-initial-calculates.md`).

**Empty groups are not exported** (`fix/20260828-empty-group-pruning.md`). A FHIR SDC
`group` is a container: it has no `answer` and nothing of its own to render, so a
childless one is a dangling section header. `_prune_empty_groups()` runs right after the
unused-calculate prune (which is what empties groups in the first place) and before
StructureMap / CQL assembly, so those see the final tree. The test is depth-first, so a
group whose only content was itself empty groups goes too; `text`, `enableWhenExpression`
and media extensions do not save a childless group. Extraction rules and CQL defines are
resynced to the survivors through the same `_resync_segment_assets` helper the calculate
prune uses. A Questionnaire left with `item: []` is then dropped by the existing
`_prune_empty_questionnaires` pass — on `demo.drawio` that is what happens to `main`,
whose only content was one empty group.

**Updated 2026-08-23** (`fix/20260823-questionnaire-item-order.md`): items follow
flowchart order (first outgoing edge first). The walk used to push `next_nodes`
onto a stack in authored order, which **reversed** siblings — the registration /
clinician-script page landed last. FHIR also waits until previous nodes are
processed (same `is_ready_to_process` gate as XLSForm) and nests groups only
inside the same Questionnaire, then sorts by `path_len`.

**Updated 2026-08-21** (`fix/20260821-sdc-singleton-expressions.md`): each item may carry
**at most one** `calculatedExpression`, one `initialExpression`, and one
`enableWhenExpression`. A second copy crashes openSRP FHIR Data Capture at render
(uncaught in the SDK ViewModel). Re-visits of the same node replace the existing
extension instead of appending; a sanitizer collapses any leftover duplicates
before write. `answerOptionsToggleExpression` stays 0..* (one group of options per
expression).

### Calculations (calculatedExpression / initialExpression)

`calculatedExpression` **must be FHIRPath** — openSRP/FHIR-Core only evaluates CQL through
`initialExpression` (at `$populate` time). `generate_calculate()` picks the extension/language
per calculate node based on where its references live:

| At least one reference is an item in *this* Questionnaire | Extension | Language |
|---|---|---|
| Yes — value(s) can be read live via nested `%resource.item.where(linkId=...)` | `calculatedExpression` | `text/fhirpath` |
| No — depends only on data outside the form (e.g. observation history via the Helper) | `initialExpression` | `text/cql-identifier` |

In-form calculation (e.g. BMI from weight + height both answered in the same Questionnaire):

```json
{
  "url": "http://hl7.org/fhir/uv/sdc/StructureDefinition/sdc-questionnaire-calculatedExpression",
  "valueExpression": {
    "language": "text/fhirpath",
    "expression": "%resource.item.where(linkId='weight').answer.value / (%resource.item.where(linkId='height').answer.value * %resource.item.where(linkId='height').answer.value)"
  }
}
```

**Updated 2026-08-13** (`fix/20260813-fhirpath-choice-answers.md`):

- Item lookup uses a nested `%resource.item.where(linkId='<group>').item.where(linkId='<q>')`
  path when the item is on the Questionnaire (OpenSRP re-evaluates live expressions on
  every answer; `repeat(item)` would walk the whole tree each time). Unknown `linkId`s
  still use `%resource.repeat(item).where(linkId=...)`. See
  `fix/20260824-fhirpath-nested-item-path.md`.
- Choice / open-choice answers are stored as `valueCoding`. Membership
  (`SELECTED` / option `CONTAINS` / **`EQUAL` of a select to an option code**)
  emits `…answer.where($this.value.code = '<code>').exists()` (HAPI FHIRPath has no
  `valueCoding` child on `answer`, and `…answer.value.code = 'x'` is never true).
  `$this` keeps `value.code` on the current Answer so a `select_multiple` with
  several ticked options still matches. Do not use `'code' in …answer.valueCoding.code`
  or `.value.code = 'x'`. Repeating choice items (`select_multiple`, `repeats=true`)
  look up answers with a parent-scoped `repeat(item).where(linkId=…)` so sibling
  copies and nested wrappers are included; non-repeating `select_one` keeps the
  precise nested `item.where` path. See
  `fix/20260817-choice-membership-and-group-relevance.md`,
  `fix/20260824-fhirpath-choice-equality.md`, and
  `fix/20260824-fhirpath-select-multiple-membership.md`.
- The membership form is used whichever way the comparison is written
  (`question = 'code'` or `'code' = question`) and also when the operand only
  *forwards* the select's value — `GetRepeatedValue('<concept>')`, the
  multi-version inheritance union, a parenthesised reference. `NOT_EQUAL` adds
  `.not()`. See `fix/20260902-select-operand-coded-equality.md`.
- A **yes/no select is not a choice item**: it exports as a native `boolean`
  (see "Yes/no selects" above), so an authored code (`'yes'`, `'no'`, `'1'`,
  `'0'`, `'y'`, `'n'`) is emitted as the `true` / `false` literal —
  `…answer.where($this.exists()).value = true`, never `value = 'yes'`, which
  would never match. Same for `SELECTED` on such an item, and same in CQL
  (`Helper.GetObservationValue('<concept>') = true`).
- The membership form needs an operand that still yields `…answer` elements. An
  operand already reduced to a code — `COALESCE` unions `.value.code` members and
  takes `.first()` — keeps a plain `=`. The inheritance union keeps membership
  (its members are `.answer` collections).
- In **CQL** a select answer is an `Observation.value[x]` CodeableConcept, so
  comparing the Helper accessor with a code string is never true. That is a known
  gap, *not* yet fixed: see §8 of `fix/20260902-select-operand-coded-equality.md`
  (the emission has to be validated against the CQL translator first). Only the
  yes/no case is handled in CQL, where the answer is a `valueBoolean`.
- Page / activity groups take `enableWhenExpression` from `activity.relevance`
  (XLSForm begin-group relevant), not only the start node's own `relevance`.
- Branching on a **container** (an activity, a page/group, or a routing node that is
  not exported as an answerable item) does **not** emit `…answer…` for it — a `group`
  or `display` item has no `answer`, so the path would yield an empty collection and
  the item would stay disabled for the life of the form. The operand is replaced by
  that container's own relevance, inlined and parenthesised, so an item with
  conditions of its own gets `own and (container relevance)` and an item whose only
  condition is the container gets a verbatim copy of the container's
  `enableWhenExpression`. A container with no relevance inlines to `true`, and a
  relevance cycle fails open to `true` with a warning. `validate()` logs an error if
  any exported expression still reads `.answer` of a `group` / `display` item. See
  `fix/20260828-answer-reference-on-non-answerable-node.md`.
- Boolean / numeric / string items still use `.answer.value`.
- A calculate whose expression is boolean is emitted as Questionnaire `type: boolean`.
- A calculate whose expression is numeric (`AGE_MONTH`, `PLUS`, `COUNT`, …) is
  `integer` or `decimal`, not `string`. A string item compared with `>= 2` crashes
  HAPI (`Unable to compare values of type string and integer`). See
  `fix/20260821-fhirpath-numeric-compare.md`.
- Relational FHIRPath (`>`, `>=`, `<`, `<=`, `BETWEEN`) casts operands with
  `.toDecimal()` (literals as `2.0`) so leftover string answers still compare.
- Arithmetic FHIRPath (`+`, `-`, `*`, `/`, `mod`) uses the same numeric wrap.
  HAPI rejects `QuestionnaireResponse.item.answer * 30` (`opTimes`). See
  `fix/20260824-fhirpath-numeric-arithmetic.md`.
- `COALESCE(item, 0)` unions **decimal values**
  (`…answer.where($this.exists()).value.toDecimal() | 0.0`), not raw `.answer`
  collections and not integer `0` (HAPI rejects `decimal | integer`). A numeric
  COALESCE calculate is `integer` / `decimal`, not `string`.
- Casting a boolean (e.g. `COUNT(select) - SELECTED(opt_none)`) uses `iif(expr, 1, 0)`,
  not `.toDecimal()`.
- `CASE` / `IFS` become nested FHIRPath `iif()` (same shape as XLSForm nested `if()`),
  so in-form calculates such as `age_in_months` get a live `calculatedExpression`.
  See `fix/20260824-fhirpath-case-iif.md`.
- Single-value functions (`ROUND`, `ABS`, `LENGTH`) are emitted as
  `X.select($this.round())`, never as a bare `X.round()`. HAPI's math functions
  raise on an empty focus instead of returning empty, and openSRP evaluates every
  `calculatedExpression` at render time while all answers are still empty — one
  bare `.round()` makes the whole Questionnaire fail to render. `select()` skips an
  empty collection and gives the body a single-item focus without duplicating the
  (long) operand path. `ROUND` / `ABS` operands also take the numeric wrap above.
  See `fix/20260831-fhirpath-empty-safe-math.md`.
- A suffix call is only appended to a **single path or a parenthesised group**.
  FHIRPath navigation binds tighter than the binary operators, so
  `LENGTH(CONCATENATE(a, b))` has to emit `(a & b).select($this.length())`:
  emitted as `a & b.select($this.length())` it evaluates `string & integer`,
  HAPI raises, and the whole Questionnaire fails to render as soon as any answer
  exists. Same for `ROUND(a + b)`, `ABS(a - b)` and the `exists()` / `empty()`
  tests. See `fix/20260902-fhirpath-suffix-precedence.md`.

### Content version

`GetContentVersion()` is defined in the Helper library as the build version
(`%Y%m%d%H%M`, the same value the export logs). A calculate that calls it becomes a hidden
`string` item with a CQL `initialExpression`; in FHIRPath it is the version literal. `${version}`
alone is an XLSForm-only row and does not resolve here
(`fix/20261116-content-version-reference.md`).

### Dynamic display text (`${REF}` injection)

Text authored with `${field}` tokens — note labels, question labels, `hint` and `help`
(`feature/display-text-injection.md`, `feature/20261120-prosemirror-display-text.md`) — is stored as a
ProseMirror document, exported as plain text in `item.text` (see *Text and formatting*), and as a
**`cqf-expression` on the item's
`text` element**, which openSRP FHIR Data Capture evaluates against the in-progress
QuestionnaireResponse and shows instead of the static text:

```json
{
  "linkId": "note_age",
  "type": "display",
  "text": "Patient is … years old",
  "_text": {
    "extension": [
      {
        "url": "http://hl7.org/fhir/StructureDefinition/cqf-expression",
        "valueExpression": {
          "language": "text/fhirpath",
          "expression": "'Patient is ' & (%resource.item.where(linkId='age').answer.where($this.exists()).value).toString() & ' years old'"
        }
      }
    ]
  }
}
```

- `item.text` shows `…` where a `${…}` token stands, as a fallback for renderers without
  dynamic-text support — it is never the serialized expression.
- The expression **must be FHIRPath**: the renderer rejects any other language for item text, then
  takes a single primitive value from the result.
- Concatenation uses `&`, not `+` (`+` is arithmetic-only, and `&` renders an unanswered question
  as an empty string instead of failing). Non-string operands are wrapped as
  `(…).toString()`; `select_one` answers render `.value.display` (the option label) rather than
  `.value.code`.
- `select_multiple` (repeating) references are not injectable — several answers cannot collapse to
  one text value; the static text is kept and a warning is logged.
- Expressions are built in a pass after calculates, so references use the same nested
  `%resource.item.where(linkId=…)` paths as `calculatedExpression`, and an otherwise unused hidden
  calculate that a note displays is not pruned.

See `fix/20260831-fhir-dynamic-display-text.md`.

Out-of-form calculation (depends on data not captured in this Questionnaire, e.g. observation
history from a prior process) still routes through CQL, but as a one-time `initialExpression`
rather than a live `calculatedExpression`. A shared **Helper** library provides data access via
FHIR resources (e.g. `GetObservationValue("concept.code")`); per-process libraries are thin
wrappers that expose named defines, referenced by **simple define name** (no library-qualified
paths in the Questionnaire).

**Updated 2026-08-12** (`feature/20260812-intervention-order-and-dedup.md`): `GetObservationValue`
(and the functions that delegate through it — `GetObservation`, `GetRepeated`, `GetRepeatedValue`,
`GetNumberOfRepeat`) are now scoped to the **current encounter** via a library-level
`encounterid` parameter (populated by the client at `$populate` time; returns nothing when absent,
e.g. the visit's first process). The Helper library also auto-attaches a dedup
`initialExpression` to **answerable** Observation/Condition-typed items (never `group` or
`display` — SDC forbids `initial`/`initialExpression` on those types, and openSRP FHIR Data
Capture throws at `$populate` if they appear) with no author-authored
populate/calculate expression, so a later process in the same visit doesn't re-ask a question an
earlier one already captured. For an any-time/cross-encounter lookback, use
`GetHistoryObservationValue`/`GetHistoryConditionValue` instead (see "Concept repeat" below).

**Updated 2026-09-14** (`fix/20260914-cql-retrieve-codesystem.md`): the Helper retrieves match a
concept **by code, across any code system** — `[Observation] O where ObservationHasCode(O, code)`,
not `[Observation: Code code from "…"]`. The write side resolves a concept's system per concept
(whichever project CodeSystem holds it, else `{base_url}/CodeSystem/tricc`), so one form's
extraction map stamps several systems and a single declared code system on the read side matched
nothing — while `"http://snomed.info/sct"` and `~ "active"` were quoted CQL identifiers that no
declaration in the library resolved, so the Helper did not even translate. Consequences:

- the only quoted identifier in a generated `*-Helper.cql` is now the library's own name — no
  `codesystem` / `code` / `valueset` declaration is emitted, and none is needed;
- concept codes are assumed unique project-wide, which is what `lookup_codesystems_code` (the
  read path everywhere else in TRICC) already assumes;
- `HasCondition` tests clinical status as
  `exists(C.clinicalStatus.coding CS where CS.code = 'active')`;
- no public Helper function name or signature changed, so previously generated segment libraries
  keep resolving.

```json
{
  "url": "http://hl7.org/fhir/uv/sdc/StructureDefinition/sdc-questionnaire-initialExpression",
  "valueExpression": {
    "language": "text/cql-identifier",
    "expression": "Calc_bmi"
  }
}
```

Example generated CQL style (segment library):

```cql
include fhir_formHelper version '1.0.0' called Helper

define Calc_bmi: Helper.GetObservationValue("weight") / (Helper.GetObservationValue("height") * Helper.GetObservationValue("height"))
```

### Pre-loaded values (`populate`, and the legacy `input` alias)

**Updated 2026-08-21** (`fix/20260821-merge-input-into-populate.md`): `input` and `populate` were
two node classes for one concept — a value the form receives rather than asks for. There is now
one node type (`TriccNodePopulate`); the `input` keyword still parses, building the same node with
`context` defaulting to `encounter`. Consequences for this export:

- The node becomes a **hidden `string` item** with a CQL `initialExpression` (define named
  `Calc_<linkId>`), like any other populate node — previously an `input` node produced no item and
  no expression at all, while extraction still emitted a rule for it, so the StructureMap wrote
  back a `linkId` that existed in no Questionnaire.
- References to it from other expressions resolve through `resolve_populate_reference`, i.e. the
  accessor implied by its `context` (`GetEncounterValue` for the migrated default, which reduces
  to `GetObservationValue` / `GetRepeatedValue` in the Helper library).
- The `No FHIR item type mapping for TRICC type 'input'` warning is gone: nothing carries that
  type any more.

Encounter accessors are resource-specific, so a `Condition`-typed populate never reads an
Observation value:

| node | CQL emitted |
|---|---|
| `context=encounter`, Observation concept | `Helper.GetEncounterObservationValue('<code>', <slot>, <period>)` |
| `context=encounter`, Condition concept (`diagnosis` / `proposed_diagnosis`) | `Helper.GetEncounterConditionValue('<code>')` |
| `context=history`, Observation / Condition | `Helper.GetHistoryObservationValue(…)` / `Helper.GetHistoryConditionValue('<code>')` |
| `context=encounter`, Procedure concept (`procedure` / `intervention`) | `Helper.GetEncounterProcedureValue('<code>', <slot>)` → boolean |
| `context=history`, Procedure concept | `Helper.GetHistoryProcedureDate('<code>')` → date of the last one |

A Procedure counts only when `status = completed` and its `outcome` is not *Unsuccessful*
(`385671000`, matched by code across any system); a missing outcome counts (#74).

Both encounter accessors resolve to `GetObservationValue` / `GetConditionValue`, which filter on
the library's `encounterid` parameter through `GetObservations` / `GetConditions` — i.e. the value
recorded in *this* encounter. `GetEncounterValue` is kept only as a deprecated alias delegating to
the Observation form.

For CHT, the same node picks its binding from where the data comes from: `encounter` reads
`../inputs/contact/<field>` through the form `inputs` group (with a `load.`-prefixed calculate,
since the inputs field is named after the source document field), every other context reads
`instance('contact-summary')/context/<key>` and needs no inputs field.

A populate node reads its `source` concept (a code, or `{system, code}` in YAML; the draw.io
`source` attribute), else the concept named like the node: `t_weight` with `source: weight` reads
`weight` and keeps its own name.

### Project retrievals (`Retrieve('name')`, legacy `"#name"`)

`feature/20261109-project-retrievals.md`: a retrieval of the project dictionary that an
intervention uses becomes one `define "#name"` in the **Helper** library and a hidden item
`r_<name>` whose `initialExpression` is `Calc_r_<name>: Helper."#name"`. CQL references use
`Helper."#name"`; FHIRPath references read the `r_<name>` item.

Expressions save a retrieval as a call (`feature/20261125-requires-and-implied-retrievals.md`
§3): `Retrieve('age_months')` is the dictionary entry `#age_months` (the legacy `"#age_months"`
still reads it), and `Retrieve('weight', 'P3M' | null | 'encounter'[, field])` is an **implied**
read with no dictionary entry: the latest `weight` in the past 3 months (`null`: ever;
`'encounter'`: this encounter), `field` one of `value` (default), `date`, `exists`, `count`,
and for a drug `active` (its default), `dosage`, `drug`, `duration`, `quantity`, `dispensed`. It becomes the retrieval `#weight@P3M[.field]`, exported as `r_weight_P3M[_field]`
(`#weight@` → `r_weight_any`). Every argument must be a literal; errors:
`E_RETRIEVAL_STATIC`, `E_RETRIEVAL_IMPLIED_PERIOD`, `E_RETRIEVAL_IMPLIED_CONCEPT`,
`E_RETRIEVAL_READ_UNSUPPORTED` (a field the concept's resource does not offer: `date` for
Observation / Condition / Procedure / medication, the drug fields for MedicationRequest),
`E_RETRIEVAL_UNKNOWN`. A quoted `"#weight@P3M"` is not a read: `E_RETRIEVAL_QUOTED_IMPLIED`
(write `Retrieve('weight', 'P3M')`); the legacy `"#name"` still is.

**One read per record** (§4). The Helper retrieves each resource once per scope, in a define
every function reads: `"HistoryObservations"` / `"EncounterObservations"` (final, amended,
corrected), `"HistoryConditions"` / `"EncounterConditions"`, `"HistoryProcedures"` /
`"EncounterProcedures"` (done), `"HistoryMedicationRequests"` / `"EncounterMedicationRequests"`,
`"HistoryMedicationDispenses"` / `"EncounterMedicationDispenses"` (completed), `"Medications"`.
The timed retrievals of one concept, scope and window share one list,
`define "#weight@P3M:records"` (the concept's resources, latest first), and each retrieval's
define is a one-line read of it. A populate node, a required concept's encounter read and any
other item define made only of Helper calls name a generated Helper define (`Helper."@weight"`,
`"@weight@P1Y"` for a history populate) rather than calling a Helper function, so the engine's
define cache applies.

| function | CQL of `define "#name"` |
|---|---|
| `AgeInDays` / `AgeInMonths` / `AgeInYears`, `AgeInWeeks` | `AgeInDays` / `AgeInMonths` / `AgeInYears`, `CalculateAgeInWeeks(PatientBirthDate)` |
| `DateOfBirth`, `Sex` | `PatientBirthDate`, `PatientGender` |
| `DeceasedDateTime`, names, `Telecom`, `Photo` | read from `PatientRecord` (`deceased`, `name`, `telecom`, `photo.url`) |
| `PatientValue` | the `PatientGender` / `PatientBirthDate` / `AgeInYears` define for those concepts, else `GetPatientValue('<code>')` |
| `FacilityValue` / `PractitionerValue` / `LocationValue` | `GetFacilityValue('<code>')` / … |
| `Latest` (encounter / history) | Observation: `ValueAs<type>(First("<records>").value)`; Condition / Procedure / MedicationDispense: `exists("<records>")`; a drug (MedicationRequest): `active`, a valid prescription exists, `exists("<records>")` |
| `Exists`, `Count` | `exists("<records>")`, `Count("<records>")` (a drug: valid prescriptions) |
| `LatestDate` | Observation `effective`, Condition `onset` else `recordedDate`, Procedure `performed`, MedicationRequest `authoredOn`, MedicationDispense `whenHandedOver`: the latest of `"<records>"` |
| `Dosage`, `Drug`, `Duration`, `Quantity`, `Dispensed` | a drug: `MedicationRequestDosage` / `MedicationRequestCode` / `MedicationRequestDuration` (days) / `MedicationRequestQuantity` / `MedicationRequestDispensed` of `First("<records>")`, the latest valid prescription; `Dispensed` sums the completed MedicationDispense `quantity` whose `authorizingPrescription` is that request |
| `custom` | its `text/cql` expression; `{{code}}` → `"<code>"`, `{{period}}` → `30 days` |

`<records>` is `#<concept>@<period>:records` (history; no period: `#<concept>@:records`) or
`#<concept>@encounter:records`; the resource follows the concept's `conceptType` (`diagnosis` →
Condition, `procedure` → Procedure, `drug` / `medication` / `treatment` → MedicationRequest,
`dispense` → MedicationDispense, else Observation). Medication codes match
`medicationCodeableConcept` or the referenced `Medication.code`, across any system. A drug's
records are its **valid** prescriptions (`IsValidMedicationRequest(M, start, end)`): status
`active`, and the dose period (R4 `dosageInstruction.timing.repeat.boundsPeriod`; R5
`effectiveDosePeriod`), else `dispenseRequest.validityPeriod`, contains now (no window,
encounter) or overlaps `[Now() - <period>, Now()]` (a window), to the day; an open start / end is
unbounded (`feature/20261125-populate-read-date.md`, `feature/20261125-populate-medication.md`).
`<type>` follows the `dataType` of the concept read (`coded` / text: string). A period with
several units (`P1Y6M`) cannot fill `{{period}}` in CQL.

### Inherited values (a question asked on several paths)

**Updated 2026-08-20** (`fix/20260820-opensrp-inherited-value.md`): when the same question or
calculate is reachable through several paths, TRICC keeps one item per occurrence ("versions",
exported as `name_Vv_1`, `name_Vv_2`, …) and merges their values with `GET_INHERITED_VALUE`.
XLSForm/CHT serialise that as `coalesce(…)`; openSRP cannot, because only versions captured in
the *current* Questionnaire are reachable from `%resource`, and versions answered in another
process are already prefilled by the encounter dedup `initialExpression`.

| Situation | What is exported |
|---|---|
| At least one version is an item of this Questionnaire | FHIRPath union of **those** versions, newest first, reading the winning answer: `(…linkId='fever_Vv_2'.answer \| …linkId='fever_Vv_1'.answer).where($this.exists()).first().value.code`. Versions from other processes are dropped from the union. |
| The item carrying the expression is itself one of the versions | It contributes as `$this` (the FHIR analogue of ODK's `coalesce(., …)`), never as a self `linkId` reference. |
| No version is an item of this Questionnaire | No `calculatedExpression`. A calculate falls back to the CQL `initialExpression`, where all versions collapse to one concept-keyed Helper accessor (no `Coalesce(x, x)`); a relevance simply gets no `enableWhenExpression` (the item stays visible) since `enableWhenExpression` is FHIRPath-only. |

The trailing value suffix follows the item type (`.value.code` for choice/open-choice, `.value`
otherwise), which is what lets `SELECTED` / `CONTAINS` re-append
`.where($this.value.code = '<code>').exists()` on top of the merged value.

### An activity called more than once

**Added 2026-11-17** (`feature/20261117-activity-procedure-dedup.md`, RFC #81). An activity
runs at most once per encounter for a given repeat slot, as in XLSForm / CHT:

- **In one Questionnaire**, an activity group's `enableWhenExpression` is its own condition
  (applicability and sequence logic) AND "no earlier group of the same activity, same repeat,
  is shown". *Earlier* is the order of the groups in the Questionnaire. It is the
  `get_prev_instance_skip_expression` rule of the XLSForm group `relevant`.
- **Across Questionnaires** (an activity called from two processes), each of them gets, per
  activity code and repeat slot:

  | item (hidden boolean) | expression |
  |---|---|
  | `<code>_done_prev` | CQL `initialExpression` `ActivityDone_<linkId>` = `Helper.GetEncounterProcedureValue('<code>', <slot>)` |
  | `<code>_done` | `calculatedExpression` = one of the activity's groups here is shown (their whole `enableWhenExpression`) |

  The negation of `<code>_done_prev` is ANDed into each of those groups, and `<code>_done`
  is extracted as a `Procedure` (table under *StructureMap*). Whichever process runs first in
  the visit records the activity; the other skips it, and records nothing since its group is
  not shown. `<code>` is the activity's name (its start node); a code not in the project
  terminology uses `{base_url}/CodeSystem/tricc` like any other concept. Slot `n != 1` adds
  `_Rr_<n>` before `_done`.

An activity whose calls are all in one Questionnaire gets neither item.

### Concept repeat (FHIR / CQL)

When a TRICC node has `repeat != 1`, export adds:

- **Questionnaire item extension** — `https://fhir.tricc.io/StructureDefinition/questionnaire-concept-repeat` (`valueInteger`)
- **Helper CQL functions** — current-encounter-scoped `GetRepeated`, `GetRepeatedValue`,
  `GetNumberOfRepeat`; any-time `GetHistoryObservation`, `GetHistoryObservationValue` (renamed
  from `GetHistory`/`GetHistoryValue` 2026-08-12 to disambiguate from the new Condition family);
  populate accessors `GetPatientValue`, `GetFacilityValue`, `GetLocationValue`,
  `GetPractitionerValue`, `GetEncounterValue` (see `populate_helper.py`); Condition equivalents
  `GetConditionValue`/`GetHistoryConditionValue` (see `repeat_helper.py`)
- **StructureMap extraction rule** — a real executable FML rule (not just a comment, fixed
  2026-08-12) sets the `https://fhir.tricc.io/StructureDefinition/observation-repeat-index`
  extension on the extracted Observation

CQL references to repeated concepts use `Helper.GetRepeatedValue("code", n)` when `n != 1`;
default slot (`repeat=1`) uses `Helper.GetObservationValue("code")`.

Authoring surface: `repeat` on capture nodes or `activity_start` in draw.io / YAML.
Same-slot skip-if-already-asked is applied on display **enableWhen** (not on calculate items);
path/bridge expressions OR “already captured” so later items still enable. See
[TRICC Elements — Concept repeat](./tricc-elements.md#concept-repeat) and
`fix/20260914-skip-display-not-path.md`.

---

## PlanDefinition

**One** `PlanDefinition` resource is exported per intervention — see
`feature/careplan-intervention-plandefinition.md` for the nesting rationale. With
`tricc.yaml` `interventions`, each intervention is its own package. On-demand
eligibility (`start.condition`, `on: demand`) is a CQL applicability `condition` on
the wrapper action. Follow-up (`on: event` or `on: task`) adds a nested action with
`relatedAction` + an ActivityDefinition (`kind: Task`). See
`feature/20260915-intervention-start.md`. Drawing-level CarePlan orchestration in
`feature/careplan.md` is superseded.

An earlier revision also exported a second, wrapping `{form_id}-available-care-catalog`
PlanDefinition (top action triggered by `available-care`, single child action linking down to
the Intervention PD). **Removed 2026-08-12**: fhircore's `NamedEventInterventionService`
resolves a linked PlanDefinition's child actions unconditionally (no applicability check), so
the catalog produced one extra, unfiltered "Start care" list entry per process action instead
of a single clean one. See §8 "Findings" trail in `feature/careplan-intervention-plandefinition.md`.

### Intervention PlanDefinition

**Updated 2026-08-12** (`feature/20260812-intervention-order-and-dedup.md`): one PlanDefinition
for the whole project, with a single **wrapper action** carrying the `available-care` trigger
once, nested with **one child `action` per non-empty process**
(**1 process = 1 action = 1 Questionnaire**):

- **status**: `active`
- **library**: references to every process's CQL Library
- **action[0]** (wrapper): `trigger` = `[{named-event, "available-care"}]` only — this is what
  `NamedEventInterventionService` discovers, not the per-process children directly. This is
  same-resource nesting (`action.action`), not a second linked PlanDefinition — same-resource
  children still get their own applicability check in fhircore, unlike the removed catalog PD.
- **action[0].action[]** (one per process): `trigger` = the process's own named-event
  (cpg-common-process name when known); **two new extensions**:
  - `tricc-process` (`valueString`, the process name)
  - `tricc-process-order` (`valueInteger`, a fixed order — 10, 20, 30… by the canonical
    cpg-common-process list order in `tricc_oo/visitors/utils.py: PROCESS_ORDER`; unrecognized
    process names get the next free slot past the table's max). Comparable across different
    PlanDefinitions, so a client juggling several selected Interventions can pick "whichever
    unlocked action has the lowest order."
  - **definitionCanonical**: **Questionnaire** absolute URL (launch form **now**)
- **condition** on the wrapper: CQL from `start.condition` when `on: demand` (omitted = always)
- **condition** on a process action an End of an earlier form can skip: the Helper define
  `not-skipped-<process>` = `not SkippedProcess('<process>')` (`text/cql-identifier`); `SkippedProcess(process)` is true when `MaxEnd()` is above `ProcessOrder(process)`.
  An End item holds the order of the process it sends to (an End without process or `pause`: 1000,
  after every process) when reached; `MaxEnd()` is the highest End value of the visit's completed
  QuestionnaireResponses, read by the Helper through `[VisitEncounter -> QuestionnaireResponse]`
  (`encounterid` required; without it the condition holds). In the forms, an item of a later
  activity is gated by "End > its process order is not true"; an activity called after an End
  in the same segment is gated too, as the XLSForm groups (`fix/20261227-fhir-end-node-process-skip.md`).
  See `feature/20261210-fhir-session-cql-and-intervention-skip.md` and `docs/nodes/end.md`.
- **No** contained Task ActivityDefinition / **no** `transform` on the Start-care path

Follow-up interventions (`start.on: event`) append a nested action with
`relatedAction` (`after-end` + `offsetDuration` = `due`), optional CQL `condition`,
timing bounds from `window`, and `definitionCanonical` → `ActivityDefinition/{…}`
written under `activity-definition/` of the package. Start-care actions still must point at a
Questionnaire; only follow-up actions may point at an ActivityDefinition.

A **Create task** node (`create_task`: `intervention`, `condition`, `delay`) adds the same action
to the form it is in, for its target (`start.on: task`): `condition` = the Helper define
`task.<target>` (the node's hidden calculate, recorded true within the last day), offset = the
node's `delay`, window = the target's `start.window`. Every follow-up ActivityDefinition sets
`Task.instantiatesCanonical` to the target Intervention PlanDefinition and `Task.focus` to its
first Questionnaire. See `feature/20261208-create-task-fhir.md`.

Empty questionnaires (`"item": []`) are **removed** from the package (no action, no library
entry for that process).

### Task-wrapped Questionnaire (planning — not due now)

**Follow-up tasks** use ActivityDefinition (`kind: Task`) as above. A separate
**planning** path (form not due now, StructureMap → Task) remains available for
experiments; it is **not** used for Start care.

Optional Task StructureMaps may still be written under `structure-map/` for multi-process
experiments; they are **not** wired as the Intervention PD's `definitionCanonical` for
available-care.

See **`feature/opensrp-register.md`** §2.1 and **`feature/opensrp-export-hygiene.md`** §4.

```json
{
  "resourceType": "PlanDefinition",
  "id": "…-uuid… (Intervention PD)",
  "status": "active",
  "library": ["https://fhir.tricc.io/Library/…"],
  "action": [
    {
      "id": "available-care",
      "title": "… – Available care",
      "trigger": [{ "type": "named-event", "name": "available-care" }],
      "action": [
        {
          "title": "Registration",
          "trigger": [{ "type": "named-event", "name": "registration" }],
          "extension": [
            { "url": "https://fhir.tricc.io/StructureDefinition/tricc-process", "valueString": "registration" },
            { "url": "https://fhir.tricc.io/StructureDefinition/tricc-process-order", "valueInteger": 30 }
          ],
          "definitionCanonical": "https://fhir.tricc.io/Questionnaire/…"
        },
        {
          "title": "Triage",
          "trigger": [{ "type": "named-event", "name": "triage" }],
          "extension": [
            { "url": "https://fhir.tricc.io/StructureDefinition/tricc-process", "valueString": "triage" },
            { "url": "https://fhir.tricc.io/StructureDefinition/tricc-process-order", "valueInteger": 10 }
          ],
          "definitionCanonical": "https://fhir.tricc.io/Questionnaire/…"
        }
      ]
    }
  ]
}
```

---

## Questionnaire Extensions (openSRP wiring)

The `_wire_questionnaire_extensions()` method adds these openSRP-specific
extensions to each Questionnaire:

### `cqf-library`

**Updated 2026-09-29** (`feature/20260929-cql-populate-wiring.md`,
`fix/20260929-cql-initial-expression-on-device.md`). The only extension fhircore reads to
evaluate the Questionnaire's `text/cql-identifier` `initialExpression`s — nothing reads
`cqlInputResources`. Emitted when the process has a generated Library **and** at least one
item carries a CQL expression:

```json
{
  "url": "http://hl7.org/fhir/StructureDefinition/cqf-library",
  "valueCanonical": "https://fhir.tricc.io/Library/<project>-<process>"
}
```

Library canonicals end in the **CQL library name**, not the UUID `id`: the CQL engine
(cqf-fhir-cr, on HAPI and on device) derives the library identifier from the last URL
segment. `id` stays the UUID used for REST addressing. Segment Libraries declare
`relatedArtifact: depends-on` the Helper, and every Library declares the `encounterid`
input parameter, which fhircore fills from the Encounter in the launch context.

Every define an item's `initialExpression` names returns **that item's type** — fhircore
copies the result into `item.initial` unchanged and the SDK refuses a mismatch ("Unable to
load form"). Helper accessors return `Observation.value[x]`, so they are wrapped in
`Helper.ValueAsString / ValueAsDecimal / ValueAsInteger / ValueAsBoolean / ValueAsDate /
ValueAsCoding` (null when the stored value cannot be that type). Items with `answerOption`
get no CQL `initialExpression` (`initial` next to `answerOption` breaks que-11), and an
`initialExpression` naming no define is removed at export — one unknown name fails every
prefill of the form.

**Deployment, not export** — for fhircore to evaluate a Library:

- it must be listed in the **app manifest** (`Composition?identifier=<app id>`, e.g. a
  "Libraries" section with `focus: Library/<id>`); a Library downloaded by the data sync
  alone is not loaded into the CQL engine. The package `Composition.json` TRICC writes is not
  that manifest;
- after a Library changes on the server, run **Settings → Sync configuration** on the device:
  re-login does not refresh it when the data sync already stored the new version.

### `cqlInputResources`

Points to the CQL Library for this process:

```json
{
  "url": "http://hl7.org/fhir/uv/sdc/StructureDefinition/sdc-questionnaire-cqlInputResources",
  "valueReference": { "reference": "https://fhir.tricc.io/Library/<process-library-id>" }
}
```

**Emitted only when that Library exists.** The per-process Library is generated only when
the process has calculates, so the reference is resolved from the assembled libraries — it
is never computed from the process name as a fallback. A process with no CQL simply gets no
`cqlInputResources`; pointing at a never-generated Library would leave fhircore with a
reference that is absent from disk, from `Composition`, and from anything `push-to-fhir.sh`
uploads. `PlanDefinition.library` is filtered the same way. See
`fix/20260909-opensrp-empty-main-questionnaire-dangling-library.md`.

### `planDefinitions`

References the shared **Intervention** PlanDefinition (every process's Questionnaire points
at the same one — see "PlanDefinition" above):

```json
{
  "url": "http://hl7.org/fhir/uv/sdc/StructureDefinition/sdc-questionnaire-planDefinitions",
  "valueReference": { "reference": "https://fhir.tricc.io/PlanDefinition/<intervention-pd-id>" }
}
```

---

## StructureMap (Extraction)

Each process gets a QuestionnaireResponse → transaction `Bundle` StructureMap
(under `structure-map/`, referenced from the Questionnaire via SDC
`targetStructureMap`). HAPI / OpenSRP run the compiled JSON `group[]`, not the
narrative in `text.div`. The export `.map` is compiled at push time. Classification uses the CodeSystem `conceptType` property
(the same class `xml_to_tricc.get_concept_type` writes), then the node's
`concept_type`, then a node-type fallback.

| Codesystem `conceptType` / node | Extracted resource | Notes |
|---|---|---|
| `Symptom-Finding`, `Question`, `finding`, `observation`, `vital`, `lab`, `test` | `Observation` (`status=final`) | Answer copied to `value[x]` |
| `proposed_diagnosis` / `Diagnosis` (proposed node) | `Condition` | `clinicalStatus=active`, `verificationStatus=provisional` (only when the hidden boolean is true) |
| AcceptDiag (`pre_final.{code}`) | `Condition` | Accept → `verificationStatus=confirmed`; Reject → `refuted` + `clinicalStatus=inactive`. Same concept code as the proposed diagnosis. |
| Node with `repeat != 1` | Observation extension | `https://fhir.tricc.io/StructureDefinition/observation-repeat-index` (`valueInteger`) |
| Hidden `<code>_done` (an activity shown, see below) | `Procedure` (`status=completed`) | Only when true; `code` = activity code, `performed` = authored, same repeat extension when `repeat != 1`. Group `extract_procedure_<code>`. |
| `Calculation` (`final.{code}`), `InteractSet` (notes), `Value` (options), diagnosis anchors | *(not extracted)* | Confirmed status is the AcceptDiag extract (and CQL `HasConfirmedCondition`) |

`final.{code}` stays an in-form calculate (FHIRPath from Accept/manual) for the
determine-diagnosis Questionnaire. Later processes read confirmation through
Helper CQL (`HasConfirmedCondition` / `GetConditionValue`, which ignore
`refuted`). Optional Task StructureMaps (`*-task`) remain planning-only and are
**not** the Questionnaire `targetStructureMap`.

---

## Artifact mode (JSON only)

OpenSRPStrategy writes **FHIR JSON only**. Dual-writing hand-built JSON plus FSH was
dropped because SUSHI-generated resources were incomplete relative to the Python export.
The FSH serializer remains available for other tooling; OpenSRP packages do not emit `fsh/`.

## FHIR resource ids

HAPI / openSRP require legal FHIR R4 ids: **`[A-Za-z0-9.-]{1,64}`** (no underscores).

Server-facing resource **`id`** values are **UUIDs** (openSRP-style REST addressing),
generated deterministically with UUID5 from form id + resource type + process/role so
re-exports stay stable for PUT upserts. Human-readable tokens stay in **`name`** /
**`title`**, CQL library names, and **on-disk filenames**.

| Concern | Source |
|---------|--------|
| REST URL | `PUT {base}/{resourceType}/{json.id}` (UUID) |
| Package file | `PlanDefinition-demo-tricc-main-PD.json` (from `name`) |

`push-to-fhir.sh` skips `contract/`, ignores filename stems for URLs, and fails early
if any resource `id` is invalid. Re-export cleans stale UUID-named files from older builds.

---

## Testing

```bash
# Run all tests (project venv recommended)
.venv/bin/python -m unittest discover -s tests -p "test_*.py" -v

# FHIR / OpenSRP focused tests
.venv/bin/python -m unittest tests.test_strategies.test_opensrp_strategy tests.test_fhir_repeat -v

# Full integration test (requires a draw.io file)
.venv/bin/python tests/build.py \
  -i tests/data/demo.drawio \
  -o tests/output/opensrp/ \
  -O FHIRStrategy \
  -l i

.venv/bin/python tests/build.py \
  -i tests/data/demo.drawio \
  -o tests/output/opensrp/ \
  -O OpenSRPStrategy \
  -l i
```

---

## Key Files

| File | Purpose |
|---|---|
| `tricc_oo/strategies/output/opensrp.py` | `OpenSRPStrategy` class |
| `tricc_oo/strategies/output/templates/opensrp/` | `push-to-fhir.sh`, FML / CQL compilers, `env.fhir.example` (copied into export) |
| `tricc_oo/converters/fhir/related_person.py` | RelatedPerson contract helpers (PI identifier, roles) |
| `feature/opensrp-register.md` | Flexible client register + available-care export contract |
| `tricc_oo/strategies/output/fhir_form.py` | `FHIRStrategy` base class |
| `tricc_oo/converters/fhir/questionnaire_item_mapper.py` | Node type → FHIR item type mapping |
| `tricc_oo/converters/fhir/concept_mapper.py` | Concept type → FHIR resource mapping |
| `tricc_oo/converters/fhir/structuremap.py` | QuestionnaireResponse extraction StructureMap / FML |
| `tricc_oo/converters/fhir/fsh_serializer.py` | FHIR dict → FSH text serializer |
| `tricc_oo/converters/fhir/repeat_helper.py` | Concept repeat extensions + Helper CQL block |
| `tricc_oo/visitors/tricc.py` | `get_process()` graph walker |
| `tricc_oo/strategies/__init__.py` | Eager strategy registration imports |
| `tests/test_strategies/test_opensrp_strategy.py` | OpenSRP / FHIR unit + smoke tests |
| `tests/test_fhir_repeat.py` | Repeat-aware FHIR/CQL export tests |

---

## References

- [FHIR R4 Specification](https://hl7.org/fhir/R4/)
- [SDC Implementation Guide](https://hl7.org/fhir/uv/sdc/)
- [CPG Implementation Guide](https://build.fhir.org/ig/HL7/cqf-recommendations/)
- [OpenSRP FHIR-Core Documentation](https://docs.opensrp.io/fhir-core/)
- [FHIR Shorthand (FSH)](https://build.fhir.org/ig/HL7/fhir-shorthand/)
- [SUSHI Compiler](https://fshschool.org/docs/sushi/)
