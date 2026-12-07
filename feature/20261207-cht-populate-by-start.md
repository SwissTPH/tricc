# CHT: where a form reads its populate values depends on how it is started

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented (approved 2026-12-07, in conversation) |
| **Branch target** | `feature/cht-populate-by-start` → `develop` |
| **Scope**         | `models/project_config` (one start), `models/calculate` (`TriccNodePopulate.inputs_group`), `converters/fhir/populate_helper` (`populate_uses_inputs_group`, `get_cht_contact_summary_key`), `converters/tricc_to_xls_form` (`get_export_name`), `XLSFormCHTStrategy` (`inputs_group_contexts`, `route_populates`, `write_contact_summary_keys`, `_follow_up_contact_names`), `XLSFormCHTHFStrategy` (`inputs_group_contexts`) |
| **Related** | `fix/20261207-start-on-task.md` (#160: `on: demand / event / task`), `feature/20261204-requires-derived-calculates.md` (#159: `REQUIRED_DATA` → `content.contact`), `feature/20261125-requires-and-implied-retrievals.md`, `feature/populate-context.md` (contexts), `feature/20260915-intervention-start.md`, review comments on #159 (2026-12-07) |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Business description

### The problem

In CHT a form gets outside values two ways: from the contact it is opened on (and what the task
that opened it adds), or from the contact summary (computed from the patient's reports). Which
way works depends on how the form is opened:

- **From a task** (`on: event`, a rule; `on: task`, raised by a Create task node): the task can
  hand values over, and the form is opened on the patient's contact.
- **On demand** (a button): nothing is handed over; only the contact summary has past data.

Today the CHT export ignores the start. A value required from an earlier form (`requires`) is
always read from what a task hands over, so an on-demand form reads nothing. Patient and location
values are always read from the contact summary, even when the task could hand them over.

### What changes for an author

Nothing to write: the populate node's context (patient, location, encounter, history…) and the
intervention's start decide it. TRICC trusts the populate: a value is treated as patient or
location data only if a populate node says so (a project that asks the sex in its own
registration, like Global ALMANACH, keeps it as a question).

| Value | Form started by a task (`event`, `task`) | Form started on demand |
| ----- | ---------------------------------------- | ---------------------- |
| Required from an earlier form (`requires`) | handed over by the task: a hidden field, no calculation; the task JS puts it in | read from the contact summary, recorded within the last day (`P1D`) |
| Patient populate | from the contact the form is opened on | contact summary (as today) |
| Location / facility populate | CHT: contact summary (it can look up the patient's places); CHT-HF: the contact, which is the facility | same |
| Standard retrievals, history | contact summary (as today) | contact summary (as today) |

An intervention has **one** start: a form opened both on demand and from a task would read its
values two ways, unclear for a reader; with segments, a second intervention for the other start
is cheap.

### Out of scope

- FHIR / OpenSRP (`Task.input`): a later spec.
- ODK / CDSS: no task, no contact summary; empty rows (#161).
- Writing the contact-summary or task code of the deployment: TRICC lists the keys it needs
  (`<form>.contact-summary.json`) and writes the task JS, as today.

---

## Part II — Technical specification

### 1. Design

- **One start.** `TriccInterventionConfig.start` keeps its list form but holds at most one item
  (`ValueError` "an intervention has one start"). `task_started()`: the start is `event` or
  `task`.
- **Routing.** `XLSFormCHTStrategy.route_populates()` (first step of `execute`) sets
  `TriccNodePopulate.inputs_group` on every populate of the form (not retrievals, not `derived`):
  True when its context is in `inputs_group_contexts()`:
  - CHT, task-started: `encounter`, `patient`; on demand: none.
  - CHT-HF adds `location`, `facility` (the form is opened on the facility).
  `populate_uses_inputs_group(node)` returns `inputs_group` when set, else the context rule of
  today (other strategies unchanged).
- **Inputs group rows** (unchanged code): a `hidden` field in `inputs/contact` named after the
  concept, no calculation, and `load_<name>` (or `<name>_Vv_1`) reads `../inputs/contact/<name>`.
- **Contact summary.** An `encounter` read not in the inputs group reads
  `instance('contact-summary')/context/<name>_P1D` (`get_cht_contact_summary_key`) and is listed in
  `<form>.contact-summary.json` as a `history` read with window `P1D`. Patient and location
  populates read `<name>` (today).
- **Export names.** An `encounter` populate keeps `load_<name>` wherever it is read, so it never
  meets a built-in field (`data_load`).
- **Task JS.** `REQUIRED_DATA` lists only the `encounter` reads (`_follow_up_contact_names`); the
  patient fields are fields of the contact document.

### 2. Validation and errors

- An intervention with more than one start: refused (project config).

### 3. Tests

`tests/test_cht_populate_by_start.py`, on the `requires` fixture with a patient populate:

- consult started on `event`: `weight`, `muac`, `p_sex` are fields of `inputs/contact`, `weight`
  has no calculation, `weight_Vv_1` / `load_muac` / `load_p_sex` read `../inputs/contact/…`;
  `REQUIRED_DATA` lists `weight` and `muac`, not `p_sex`.
- consult on demand: none of them in `inputs/contact`; `weight_Vv_1` and `load_muac` read the
  contact summary `…_P1D`, `p_sex` reads `p_sex`; the contact-summary JSON lists `weight` and
  `muac` with window `P1D`.
- two starts: refused.

`tests/test_requires.py::test_required_concept_is_the_first_version_cht` (consult on demand) now
expects the contact summary. Global ALMANACH (9356e51): CHT 5/5 validated, OpenSRP 5/5.

### 4. Phases

1. CHT (this spec).
2. FHIR / OpenSRP: `Task.input` for task-started forms (later).

---

## Decisions

- 2026-12-07: one start per intervention; trust the populate (patient or location only when a
  populate says so); an on-demand form reads `requires` from the contact summary within `P1D`;
  location in CHT from the contact summary, in CHT-HF from the contact (the facility); `event` and
  `task` routed alike.
