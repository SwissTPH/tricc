<!-- rfc: slug=fhir-session-cql-and-intervention-skip -->

# FHIR: read the visit's responses in CQL, and skip the forms after an End

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Approved (2026-12-10, in conversation) |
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
define function SessionAnswer(questionnaires List<String>, linkId String): …  // latest authored first
```

- A plain `[QuestionnaireResponse]` returns nothing in Patient context (the engine takes `author`
  as the patient path); the related-context retrieve searches `encounter=`, which is indexed.
- The null guard is required: a null context throws.
- Nested items: a fixed-depth flatten (`R.item`, `R.item.item`, …) matched on linkId (unique in a
  Questionnaire); `Descendents()` does not translate on FHIR types.
- `_cql_node_reference` reads a value of an earlier form with `SessionAnswer` instead of the
  Observation accessor; the value is then never recorded for CQL either.

**B. End value: the order of its target process** (suggested by the user, 2026-12-10). An End item
holds the order of the process it sends to (`PROCESS_ORDER`, an End without process: after the
last), not a boolean. One question answers "skipped?" for any form: its process order is below
the highest End value of the visit.

- Items: `_end_skip_expression` becomes one comparison per segment, `%resource` / carried End
  values `> <process order>`, instead of one term per End.
- Forms: the Intervention PlanDefinition gets, on each process action, an applicability condition
  `MaxEnd() <= <process order>`, with `MaxEnd()` the highest End value of the visit's responses
  (helper A). The app does not propose a form whose condition is false.

### 2. Validation and errors

- An End sending to an earlier process than its own is a warning (it skips nothing).

### 3. Tests

- Helper A on the app's engine (desk test kept in fhircore-bkm `SessionAnswerCqlTest`).
- `session_values` fixture: End values are integers; the PlanDefinition process actions carry the
  condition; the gates compare with the process order.

### 4. Phases

1. End value as process order (tricc), gates rewritten; `%session` route unchanged.
2. Helper A; CQL reads of earlier forms through it.
3. PlanDefinition applicability; check the app honours it for each process action (fhircore
   `PlanDefinition` applicability on Start care).

---

## Open questions

1. Does the app evaluate a per-process action's applicability before proposing the form, or only
   the top `available-care` action? Recommendation: check in fhircore-bkm before phase 3.
2. Keep the FHIRPath `%session` reads (fast, no CQL compile) next to helper A, or move everything
   to CQL? Recommendation: keep both; FHIRPath in forms, CQL for the PlanDefinition and other
   engines.

## Decisions

- 2026-12-10: written from the desk check of route B (CQL) during `20261209-fhir-session-values.md`.
- 2026-12-10: approved for implementation; Tailored care evaluates the PlanDefinition and its actions' conditions, so an End test there skips the form (user).
