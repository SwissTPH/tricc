# Bug: PlanDefinition conditions are inline CQL; task-only interventions are offered by Start care

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented (approved 2026-12-08, in conversation) |
| **Branch target** | `fix/pd-condition-identifier` → `develop` (stacked on `feature/create-task-fhir`, #169) |
| **Scope**         | `OpenSRPStrategy` (`generate_intervention_plandefinition`, `_add_task_action`, `_assemble_cql_libraries`) |
| **Related**       | `feature/20260915-intervention-start.md` (the `on: demand` condition), `feature/20261208-create-task-fhir.md` (the Task actions, `on: task`) |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

Global ALMANACH on the BKM app (fhircore, cqf-fhir-cr 3.8):

- With `start.condition: AgeInDays() > 61` on `child` (`<= 61` on `yi`), Tailored care never lists
  them: the app runs `$apply` on the PlanDefinition, which never finishes (cancelled when the
  screen is left, memory full).
- `child_after_test` / `yi_after_test` (started from a task) are listed by Tailored care; opened
  without a test order, their forms are empty.

### Cause

- The Intervention PlanDefinition writes its conditions as inline CQL (`text/cql`): the start
  condition, and the Create task action's `Helper."task.<target>"`. The client evaluates a
  non-FHIRPath condition with `$apply`; the engine compiles an inline expression in a library
  that includes every library of the PlanDefinition (all the process libraries).
- The wrapper action carries the `available-care` named-event for every intervention, also one
  started only from a task or an event.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| A condition names a define of the PlanDefinition's primary library; no CQL in the JSON | `text/cql` with the expression inline |
| Start care offers the interventions an author can start (`on: demand`) | It also offers `on: task` / `on: event` ones |

---

## Part II — Fix approach

Rule: in the FHIR JSON a condition is an identifier (`text/cql-identifier`) of a define in the
PlanDefinition's primary library, never CQL.

1. The start condition (`on: demand`) becomes the Helper define `"available-care"`, added before
   the libraries are written. The wrapper action's applicability names it.
2. The Create task action's applicability names the Helper define `task.<target>` (already built
   by #169).
3. `PlanDefinition.library` lists the Helper first: `$apply` resolves the identifiers in the
   primary library and compiles only it (and what it includes).
4. The wrapper action gets the `available-care` trigger only when the intervention has an
   `on: demand` start (or no `tricc.yaml` start). The validator's missing-trigger warning follows.
5. The Task ActivityDefinitions (built after the package is stamped) get the app-id tag, so
   the app's tag sync downloads them.
6. Left inline, with `W_PD_CONDITION_INLINE`: the rule of an `on: event` start (read from
   `tricc.yaml` once the parent's Helper is written), and a start condition of a form without any
   CQL library.

### Tests

- `tests/test_strategies/test_opensrp_strategy.py`: the start condition is the identifier
  `available-care`, the Helper is `library[0]`; the define is added to the Helper; an `on: task`
  intervention has no trigger and no condition.
- `tests/test_create_task_fhir.py`: the Task action names `task.recheck`; the Helper is
  `library[0]` of the source PlanDefinition; `recheck` (`on: task`) has no `available-care`
  trigger, `visit` keeps it; the Task ActivityDefinition carries the app-id tag.
