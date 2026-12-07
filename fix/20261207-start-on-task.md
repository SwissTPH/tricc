# Bug: `start: on: task` / `on: event` are refused (only `follow_up` is read)

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented (approved 2026-12-07, user decisions relayed by the tricc-frontend and tricc-ab sessions; the editor's spelling of the static start is still to confirm; issue / PR to open) |
| **Branch target** | `fix/start-on-task` → `develop` |
| **Scope**         | `models/project_config` (`StartOn`, `TriccInterventionStart`, `follow_up_starts`) |
| **Related**       | `feature/20260915-intervention-start.md` (`on: follow_up`, renamed here), tricc-frontend `fix/20261123-follow-up-start-lost.md` (branch `fix/108-follow-up-start-rework`, PR tricc-frontend#108; asks for this mirror), tricc-frontend RFC #105 (Create task: the dynamic trigger, unchanged) |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

The follow-up start is split in two (user, 2026-12-07): `event`, a rule on another
intervention (the old `follow_up`), and `task`, raised by a create_task node of another
intervention. tricc_oo manages both the same way (as `follow_up` today); they differ only in the
inputs the frontend sends and, later, in the export. The editor already writes `on: task`
(tricc-frontend#127). tricc_oo accepts only `demand` and `follow_up`: such a project is refused
(`start.on` validation error).

### Who is affected

Every project with a follow-up intervention saved by the editor; all strategies that build the
follow-up (CHT task, OpenSRP PlanDefinition action).

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| `start: {on: event or task, intervention, condition, due, window}` builds the follow-up as `on: follow_up` did | `on` must be `demand` or `follow_up`: the project is refused |

### How to reproduce

1. A `tricc.yaml` with `start: {on: task, intervention: parent, due: 0 d}` (or `on: event`); load it.

### Out of scope

- The Create task node (dynamic trigger, tricc-frontend RFC #105): it stays a separate trigger.
- Where the required values of a task-started form come from (task JS / `Task.input` vs contact
  summary): a separate RFC.

---

## Part II — Fix approach

### 1. Root cause

`StartOn = Literal["demand", "follow_up"]` in `models/project_config.py`; the checks and
`follow_up_starts()` compare with `"follow_up"`.

### 2. Fix

Rule: `on: event` and `on: task` are both follow-up starts, with the fields and checks
`follow_up` had, and are built alike (`follow_up_starts()`). `on: follow_up` is still read, as
`event`, with `W_START_FOLLOW_UP_DEPRECATED` (hand-written YAML and older projects have it).

- `StartOn = Literal["demand", "event", "task"]`, `FOLLOW_UP_STARTS = ("event", "task")`; the
  `before` validator maps `follow_up` to `event`.
- `_on_constraints` and `follow_up_starts()` test `FOLLOW_UP_STARTS`.
- Not here: the export difference (a `task` start gets its required values from the task: CHT
  task JS, FHIR `Task.input`) and linking a `task` start to its create_task node.

### 3. Code checklist

- [x] `models/project_config.py`.
- [x] Tests use `on: event` and `on: task`; `follow_up` kept in one test (the alias).
- [x] Docs: `docs/tricc.yaml.template`, `docs/cli-and-inputs.md`, `docs/open-srp-export.md`.

### 4. Tests

`tests/test_project_config.py`: `test_follow_up_is_read_as_event` (alias and warning),
`test_task_start_from_yaml_on_key` (the editor's YAML: `on` read as the boolean key),
`test_event_and_task_are_follow_ups`. The follow-up tests use `on: event`
(`test_project_config`, `test_care_orchestration`) and `on: task` (`test_opensrp_strategy`);
they fail on `develop`.

### 5. Acceptance criteria

- A project with `on: event` or `on: task` builds its follow-up (CHT task, OpenSRP action) as
  with `follow_up`.
- A project with `on: follow_up` still builds, read as `event`, with the warning.

---

## Open questions

1. The editor (tricc-frontend#127) writes the static start as `on: task`; with the split it
   should be `on: event`. Recommendation: the editor writes `event` for the rule and keeps `task`
   for create_task targets. Either way this fix builds both.
