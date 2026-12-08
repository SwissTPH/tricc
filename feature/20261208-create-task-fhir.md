# Create task node: a FHIR Task for the target intervention's PlanDefinition

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented (approved 2026-12-08, in conversation: PlanDefinition action; `on: task` raised only by its nodes) |
| **Branch target** | `feature/create-task-fhir` → `develop` |
| **Scope**         | `strategies/input/yaml` (`create_task` node), `models` (`TriccNodeCreateTask`), `visitors` (trigger calculate), `models/project_config` (`on: task` start), `OpenSRPStrategy` (`link_follow_up`, `link_create_task`), `FHIRStrategy` (the trigger item) |
| **Related** | tricc-frontend RFC #105 (flow nodes: Create task, the dynamic trigger), `fix/20261203-yaml-flow-node-types.md` (`create_task` read as a merge point, `W_CREATE_TASK`), `fix/20261207-start-on-task.md` (`on: event` / `on: task`), `feature/20260915-intervention-start.md` (the static follow-up: PD action + ActivityDefinition `kind: Task`) |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Business description

### The problem

A Create task node raises a task for another intervention when the flow reaches it, under its
condition, due after its delay (RFC #105). In Global ALMANACH the Order test block ends with two
of them: the task of `child_after_test` or of `yi_after_test`, depending on the block call.
`tricc_oo` reads the node as a merge point and builds nothing (`W_CREATE_TASK`), so Global
declares the same follow-up a second time as a static start (`on: follow_up`, `"test_ordered" is
true`), which loses where and why it was raised.

### What changes for an author

- A Create task node builds, in FHIR / OpenSRP, a Task for its intervention: the Task names the
  target intervention's PlanDefinition and opens its first Questionnaire, due after the delay.
- The target intervention's start is `on: task`: it is started by the Create task nodes that
  target it, not by a rule. Its `window` sets how long the task is visible. `on: event` stays the
  rule (static) start.
- Global ALMANACH: the after-test interventions switch to `on: task`; the Order test block's
  nodes raise them.

### Out of scope

- CHT (a task from the source report): a second phase, same trigger calculate.
- Passing values to the target: it reads what the source saved (`requires`, #97).

---

## Part II — Technical specification

### 1. Design

**Node.** `create_task` (alias `continue_with`, `W_CONTINUE_WITH_DEPRECATED`) becomes
`TriccNodeCreateTask` (`intervention`, `condition`, `delay`), a flow node: it passes the flow on
like a bridge. `W_CREATE_TASK` goes.

**Trigger.** Each node is the hidden boolean calculate `task.<target>` of the source form: the
node's `condition` (`true` without one), on the path to the node. The node's own `relevance`
gates it (a block call's parameter picks which task: Global's Order test): a relevance decided
by literals when read (`'child_after_test' = 'yi_after_test'`) makes the trigger `false` and the
node raises nothing; another relevance is ANDed. It is always extracted (Observation, code
`task.<target>`), so the trigger is evaluated where the node is, with the form's answers. Several
nodes for one target are versions of the calculate; the Helper read takes the latest.

**FHIR / OpenSRP.** Per target, in the source Intervention PlanDefinition, an action as the
static follow-up builds today (`link_follow_up`):

- `condition` (applicability, CQL): `Helper."task.<target>"`, a Helper define true when the
  trigger was recorded true within the last day (the PlanDefinition is applied after the form,
  outside its encounter);
- `relatedAction` `after-end` with `offsetDuration` = the node's `delay` (ISO-8601 or UCUM; the
  shortest when several nodes differ, `W_CREATE_TASK_DELAYS`); timing bounds and
  `tricc-window-before` from the target's `start.window`;
- `definitionCanonical` → an ActivityDefinition `kind: Task`, `dynamicValue`:
  - `instantiatesCanonical` = the target's Intervention PlanDefinition canonical (new: the
    link to the intervention);
  - `focus` = its first Questionnaire (as today, what the client opens);
  - `reasonReference` = `%questionnaire-response` (as today).

The static follow-up (`on: event`) gets `instantiatesCanonical` too, so both Tasks look alike.

**Package.** The follow-up actions are added once every intervention is built; the rewritten
PlanDefinition, the ActivityDefinitions and the Composition go into the package folder (they
went one folder up, so the package kept the PlanDefinition without its follow-up actions; this
also fixes the `on: event` follow-up).

**Starts.** `on: task` no longer builds a static action in FHIR / OpenSRP: its Create task nodes
do. Its `intervention` / `condition` / `due` become optional; CHT still builds them as a rule
(phase 2 moves CHT to the nodes). An `on: task`
intervention that no node targets: `W_TASK_START_UNUSED`. A node targeting an intervention whose
start is `event` (the same pair built twice): `W_CREATE_TASK_ALSO_STATIC`, both built (RFC #105).
A node targeting an unknown intervention: `E_CREATE_TASK_INTERVENTION`.

### 2. Validation and errors

`E_CREATE_TASK_INTERVENTION`, `W_TASK_START_UNUSED`, `W_CREATE_TASK_ALSO_STATIC`,
`W_CREATE_TASK_DELAYS`; `delay` an ISO-8601 period or a UCUM quantity (`E_CREATE_TASK_DELAY`); a
relevance that is not valid CQL (`E_CREATE_TASK_RELEVANCE`: Global's Order test wrote
`'{{after_test}}'`, which renders `''child_after_test''`; a choice parameter renders quoted, write
`{{after_test}} = 'child_after_test'`).

### 3. Tests

A fixture: intervention `visit` with a Create task node behind a question, condition and delay
`P2D`, targeting `recheck` (`on: task`, window 1 d). The `visit` PlanDefinition has one action
for `recheck`: applicability on `task.recheck`, offset 2 d, ActivityDefinition with
`instantiatesCanonical` = the `recheck` PlanDefinition and `focus` its first Questionnaire; no
static action. The `task.recheck` calculate reads the path and the condition. The warnings and
errors above. The CQL translates (cql-to-elm). Global ALMANACH with `on: task` after-test
starts: OpenSRP builds one Task action per after-test intervention in `child` / `yi`.

### 4. Phases

1. FHIR / OpenSRP (this spec).
2. CHT: the task JS from the source report, on the same trigger calculate.

---

## Open questions

1. Raise the Task through the PlanDefinition (`$apply`, as the static follow-up) or through the
   source Questionnaire's extraction (StructureMap writes the Task, as RFC #105 says)?
   Recommendation: the PlanDefinition. fhircore creates follow-up Tasks from PlanDefinition
   actions, the delay and window map to `relatedAction` / timing, and the static follow-up
   already works this way; a StructureMap would need the condition in FML and computes no due
   date.
