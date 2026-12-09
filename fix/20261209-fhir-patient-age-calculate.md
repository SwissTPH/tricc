<!-- fix: slug=fhir-patient-age-calculate -->

# FHIR: a calculate `AgeInDays()` (no argument) is dropped and read from an old Observation

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented |
| **Branch target** | `fix/opensrp-duplicate-questionnaire-extensions` → `develop` |
| **Scope**         | `FHIRStrategy` (CQL operators `age_day`, `age_month`, `age_year`; calculate emission) |
| **Related**       | `fix/20261209-opensrp-duplicate-questionnaire-extensions.md` (found in the same device test), `feature/20261109-project-retrievals.md` (patient functions) |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

Global ALMANACH registration (FHIR patient data): the calculates `age_in_days = AgeInDays()`,
`age_in_months = AgeInMonths()`, `age_in_years = AgeInYears()` are empty on the openSRP app.
History and Physical, which shows its questions for a child from `age_in_months`, stays blank.
The export gives no warning.

### Who is affected

FHIR and OpenSRP exports with a calculate using `AgeInDays()`, `AgeInMonths()` or
`AgeInYears()` without an argument (the patient's age).

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| The item is filled with the patient's age (`Calc_age_in_days: Helper.AgeInDays`). | The item reads an earlier Observation `age_in_days` (`Dedup_age_in_days`), none for a new visit. |

### How to reproduce

1. `tests/data/yaml/patient_age_calculate.yaml`: a calculate `AgeInDays()`.
2. FHIR export: `IndexError` (or, in a larger project, the calculate is skipped and the item gets
   `Dedup_age_in_days`).

### Out of scope

- `AgeInDays(<date>)` with an argument (unchanged).

---

## Part II — Technical specification

### Root cause

`FHIRStrategy.tricc_operation_age_day` / `_age_month` / `_age_year` return
`AgeInDays({ref_expressions[0]})`: with no argument (`functions.json` declares `params: []`) it
raises `IndexError`. The calculate emission catches the error, logs it at debug level and emits
nothing; the item is then extracted as an Observation and `_attach_dedup_initial_expression`
gives it a read of the same code from an earlier form.

### Fix approach

Rules:

1. With no argument, `AgeInDays()` / `AgeInMonths()` / `AgeInYears()` are the Helper defines
   of the same name (`Helper.AgeInDays`…, from the Patient's birthDate), like the patient
   retrievals (`RETRIEVAL_PATIENT_CQL`). With an argument, unchanged.
2. A calculate whose expression does not convert to CQL is a warning, not a debug line.

### Code checklist

- [x] `tricc_oo/strategies/output/fhir_form.py`: the three operators handle no argument.
- [x] Same file: the calculate conversion failure is logged as a warning.

### Tests

- [x] `tests/test_fhir_patient_age_calculate.py` with `tests/data/yaml/patient_age_calculate.yaml`:
      the operators give the Helper defines; the export writes `Calc_age_in_days: Helper.AgeInDays`
      (and months, years) and no `Dedup_age_in_days`. Fails on `develop` with `IndexError`.

### Acceptance criteria

- Global ALMANACH OpenSRP export: the registration's `age_in_*` items read `Helper.AgeIn*`.
- On the app, the registration shows the ages and History and Physical shows its questions.

---

## Open questions

None.

## Decisions

- 2026-12-09: the Helper defines, not the CQL built-ins, as the Helper's own age helpers say
  ("from PatientBirthDate, not the implicit Patient singleton").
