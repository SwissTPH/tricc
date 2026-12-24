<!-- rfc: slug=fhir-session-cql-and-intervention-skip -->

# FHIR: read the visit's responses in CQL, and skip the forms after an End

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented (2026-12-10; app side: phase 4 open) |
| **Branch target** | `feature/fhir-session-cql` → `develop` |
| **Scope**         | `FHIRStrategy` → `OpenSRPStrategy` (Helper library, PlanDefinition), `visitors/tricc` (End value) |
| **Related**       | `20261209-fhir-session-values.md` (the FHIRPath `%session` route this completes) |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Business description

### The problem

`20261209-fhir-session-values.md` lets a form read the earlier forms of the visit through an
app-specific launch context (`%session`). Two needs remain:

- **Standard FHIR only.** A CQL engine (a CDS service, another FHIR app, `$apply` on a server)
  knows nothing of `%session`. Values a later form reads through CQL are still recorded as
  Observations.
- **Skip the forms, not only their items.** An End hides the rest of the intervention, but the
  app still opens each later form, now empty. After "Refer now" or "tests ordered" the forms of
  the remaining processes should not be proposed at all.

### What changes for an author

- An End sends the visit to a process (as today). Every form of an earlier process is skipped
  once it is reached; an End without process skips all the remaining forms.
- Nothing else: the same content works with the app's `%session` and with any CQL engine.

### Out of scope

- Visits spread over several Encounters.

---

## Part II — Technical specification

### 1. Design

**A. CQL helper reading the visit's responses** (checked on the desk with the app's engine:
cql 3.12, cqf-fhir 3.8):

```cql
define "VisitEncounter":
  if encounterid is null then null else FHIR.Encounter { id: FHIR.id { value: encounterid } }
define "SessionResponses":
  if "VisitEncounter" is null then List<FHIR.QuestionnaireResponse>{}
  else [VisitEncounter -> QuestionnaireResponse] R where R.status.value = 'completed'
define function SessionAnswer(itemId String, forms List<String>): …  // latest authored first
define function SessionCodes(itemId String, forms List<String>): …   // a select_multiple
define function MaxEnd(): Max("SessionEndValues")                     // highest End value
```

Written by `tricc_oo/converters/fhir/session_helper.py` (`cql_helper_session_block`) at the end of
the Helper library when a CQL define reads an earlier form or the project has End items.

- A plain `[QuestionnaireResponse]` returns nothing in Patient context (the engine takes `author`
  as the patient path); the related-context retrieve searches `encounter=`, which is indexed.
- The null guard is required: a null context throws.
- Nested items: a fixed-depth flatten (`R.item`, `R.item.item`, …) matched on linkId (unique in a
  Questionnaire); `Descendents()` does not translate on FHIR types.
- `_cql_node_reference` reads a value of an earlier form with `SessionAnswer` instead of the
  Observation accessor, cast to the item's answer type (`(… as FHIR.decimal).value`, a choice by
  its code); the value is then never recorded for CQL either, and its item stays in its form
  (`_session_reads`).

**B. End value: the order of its target process** (suggested by the user, 2026-12-10). An End item
holds the order of the process it sends to (`PROCESS_ORDER`; an End without process or `pause`:
`END_OF_INTERVENTION_ORDER` = 1000, after every process, custom ones included; 10000 since `PROCESS_ORDER` is in hundreds, feature/20261224-dmn-dispatch.md), not a boolean.
The item is `integer`: FHIRPath `iif(<reached>, <order>)`, a constant when always reached, else
CQL `if <reached> then <order> else null`. One question answers "skipped?" for any form: its process order is below
the highest End value of the visit.

- Items: `_end_skip_expression` tests each End that can skip the segment with
  `(End > <process order>) is not true` (`%resource` or the carried `enc_` item), and-joined.
  Same selection as before (source S <= P, same form: only after the End's activity); an End
  whose value is <= P is left out at build time.
- Forms: the Intervention PlanDefinition gets, on each process action an End of an earlier process
  can skip, the applicability condition `text/cql-identifier` `not-skipped-<process>`, a Helper
  define `not SkippedProcess('<process>')`; the Helper function `SkippedProcess(process)` is
  `Coalesce(MaxEnd() > ProcessOrder(process), false)` (the PD conditions name Helper defines,
  `fix/20261208-pd-condition-identifier.md`). The app does not propose a form whose condition is
  false.
- A process not in `PROCESSES` gets its order once per export (`visitors/utils.process_order`, in
  Questionnaire order): the PlanDefinition, the End values and the gates agree.

### 2. Validation and errors

- An End sending to its own or an earlier process is a warning `W_END_TO_EARLIER_PROCESS` (it
  skips nothing).

### 3. Tests

- Helper A on the app's engine (desk test kept in fhircore-bkm `SessionAnswerCqlTest`).
- `tests/test_fhir_session_values.py` on `tests/data/projects/session_values`: End values are
  integers (1000 / 70); the gates compare with the process order; `long_cough` (testing, `Max()`,
  so CQL) reads `cough_weeks` (history) with `SessionAnswer`, `cough_weeks` is not extracted; the
  PlanDefinition process actions history / testing carry `not-skipped-*`, registration none; the
  libraries translate with cql-to-elm when `TRICC_CQL_TRANSLATOR_CP` is set.

### 4. Phases

1. End value as process order (tricc), gates rewritten; `%session` route unchanged.
2. Helper A; CQL reads of earlier forms through it.
3. PlanDefinition applicability; check the app honours it for each process action (fhircore
   `PlanDefinition` applicability on Start care).
4. fhircore-bkm: pass the visit Encounter id as `encounterid` when Start care re-evaluates the
   PlanDefinition conditions (see Open question 1).

---

## Open questions

1. Does the app evaluate a per-process action's applicability before proposing the form, or only
   the top `available-care` action? **Answered (read in code):** each child action's
   `text/cql-identifier` condition is evaluated in `PlanDefinition.library[0]` (the Helper), and
   Start care re-evaluates after each submitted form (`NamedEventInterventionService`
   `collectFromPlanDefinition`, `ConfigExtensions.resolveNextBatch`). **But** the evaluation passes
   only `patient`, not `encounterid`: `MaxEnd()` is then null and every form stays proposed (no
   regression, no skip) until the app passes the session's Encounter id (phase 4).
2. Keep the FHIRPath `%session` reads (fast, no CQL compile) next to helper A, or move everything
   to CQL? Recommendation: keep both; FHIRPath in forms, CQL for the PlanDefinition and other
   engines.

## Decisions

- 2026-12-10: the condition is a Helper function `SkippedProcess(process)` (user), readable and
  reusable outside the PlanDefinition.

- 2026-12-10: written from the desk check of route B (CQL) during `20261209-fhir-session-values.md`.
- 2026-12-10: approved for implementation; Tailored care evaluates the PlanDefinition and its actions' conditions, so an End test there skips the form (user).
- 2026-12-10 (implementation): an End without process or `pause` holds `END_OF_INTERVENTION_ORDER`
  = 1000 (`visitors/utils.py`), above every process including custom ones (`process_order`
  assigns them 160, 170… in Questionnaire order, shared by the PlanDefinition and the gates).
- 2026-12-10: the gate stays one `(End > P) is not true` term per End that can skip the segment,
  not one `max()` comparison: `max()` is not in the FHIRPath of the app's R4 engine. Same Ends
  selected as before (Global: same gated items and terms in every form).
- 2026-12-10: a process action gets a condition only when an End of an earlier process can skip
  it (registration and the `*_after_test` interventions get none); the define is
  `not-skipped-<process>` in the Helper, named with `text/cql-identifier` as the existing PD
  conditions are.
- 2026-12-10: `SessionAnswer(itemId, forms)` takes the linkId first (the generated Helper define
  reading it is then `"@<linkId>"`); the parameters are renamed from the desk helper
  (`itemId`, `forms`). cql-to-elm 3.8 gives 3 "operand identifier hiding" warnings on the nested
  helper calls, no error.
- 2026-12-10: an End always reached (constant `true`) is a FHIRPath constant (`1000`) instead of a
  CQL define (Global `end_facility`, `end_tests_ordered`).
- 2026-12-10: when a build has no CQL define at all, no Helper is written and the process actions
  get no condition (the forms still gate their items). Not changed here.
- 2026-12-10: the PD conditions are inert in the app until it passes `encounterid` (phase 4):
  `MaxEnd()` is then null and every form stays proposed, as today.
