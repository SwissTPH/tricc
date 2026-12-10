<!-- fix: slug=fhir-populate-derived-not-recorded -->

# FHIR: values computed from populated data are recorded and read back instead of recomputed

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented |
| **Branch target** | `fix/opensrp-duplicate-questionnaire-extensions` → `develop` |
| **Scope**         | `FHIRStrategy` (`generate_export`, `_cql_node_reference`, `_encounter_carry_item`, new `_is_populate_derived`) |
| **Related**       | `fix/20261208-fhir-cross-questionnaire-reads.md` (carry items), `fix/20261209-fhir-patient-age-calculate.md` |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

Global ALMANACH on the openSRP app: the registration computes `age_in_months = AgeInMonths()`
and `yi`, `child` from it, records them as Observations, and History and Physical reads them
back from the encounter. When the registration's value is missing, History has nothing; and a
generated value is stored as if it were collected.

### Who is affected

FHIR and OpenSRP exports with calculates computed only from populated data (patient data,
populate nodes, retrievals) and read by a later form.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| Not recorded; each form computes it from the same populated data. | Recorded as an Observation (`carried`), read back with `GetObservationValue`. |

### How to reproduce

`tests/data/projects/populate_derived`: the registration StructureMap extracts `age_in_months`
and `yi`; History reads them with `Helper."@age_in_months"`.

### Out of scope

- Diagnoses and Create task triggers computed from populated data: still recorded (a clinical
  record, a Task trigger read from the history).
- A calculate with no reference and no stored-data read (a constant): unchanged.

---

## Part II — Technical specification

### Root cause

The cross-questionnaire carry (#174) treats every calculate as a collected value: it forces its
extraction (`carried=True`) and reads it back from the encounter. A value computed only from
populated data can be computed again in the next form from the same data.

### Fix approach

Rule (user, 2026-12-09): a value computed only from populated data is carried as a populate, not
saved. `FHIRStrategy._is_populate_derived(node)`: a plain calculate (not a diagnosis, not a Create
task) whose references are all populate nodes, retrievals (`#…`) or populate-derived calculates,
or that has no reference and reads stored data (`AgeInMonths()`). For such a node:

1. `generate_export`: no extraction rule (and so no `Dedup_` read).
2. `_cql_node_reference`: its own expression, converted to CQL (recursively), not an
   Observation read.
3. `_encounter_carry_item`: the carry item's CQL is that expression; it is not added to the
   carried (recorded) link ids nor to the populate reads.

### Code checklist

- [x] `tricc_oo/strategies/output/fhir_form.py`: `_value_expression`, `_is_populate_derived`
      (cached per node id); the three uses above.

### Tests

- [x] `tests/test_fhir_populate_derived.py` on `tests/data/projects/populate_derived`: the
      registration map records neither `age_in_months` nor `yi` but records `weight` and
      `low_weight` (it reads an answer); History's `enc_yi` / `enc_age_in_months` compute
      `Helper.AgeInMonths`, `enc_low_weight` reads the encounter. Fails on the branch before the
      change (`age_in_months` extracted).

### Acceptance criteria

- Global ALMANACH: the registration does not record `age_in_*`, `yi`, `child`; History and
  Physical computes them from the patient and shows its questions.

---

## Open questions

None.

## Decisions

- 2026-12-09: requested by the user ("all the populate should be carried over from form to form
  as populate; it does not make sense to save something generated").
- 2026-12-09: diagnoses and Create task triggers are still recorded even when computed from
  populated data.
