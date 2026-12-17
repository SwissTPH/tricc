# CHT age functions do not read the patient's date of birth from the contact

| Field             | Value                                                                   |
| ----------------- | ----------------------------------------------------------------------- |
| **Status**        | Implemented                                                             |
| **Approved**      | 2026-12-17, in conversation                                             |
| **Branch target** | `fix/cht-age-from-contact` → `develop`                                  |
| **Scope**         | `XLSFormCHTStrategy` (and `XLSFormCDSSStrategy` for the argument crash) |
| **Related**       | `fix/` cht-hf-age-handlers (#116), `feature/20261207-cht-populate-by-start.md` |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

In a CHT form, `AgeInDays()`, `AgeInMonths()` and `AgeInYears()` compute the age from a field
named `birthday`. CHT's own date of birth, the `date_of_birth` field of the person contact,
is never read. The age is only right when the project happens to have a `birthday` field filled
by the deployment's contact summary. Without that field the age is empty and every age-based
condition is false.

Found when building Global ALMANACH for CHT from the platform: the age came from a project
`birthday` populate (contact summary `context/birthday`), not from the contact.

Also, `AgeInMonths("some_field")` with a field crashed the CDSS and CHT exports with
`AttributeError: 'str' object has no attribute 'value'`.

### Who is affected

`XLSFormCHTStrategy` exports of any project that uses an age function without a field.
`XLSFormCDSSStrategy` and `XLSFormCHTStrategy` exports that give an age function a field.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| In CHT, the age functions read the patient's `date_of_birth`, which CHT hands to the form in `inputs/contact`. | They read `${birthday}`, which only exists when the project defines it. |
| `AgeInMonths("x")` computes from field `x`. | The export crashes. |

### How to reproduce

Build any project with a `calculate: AgeInMonths()` node with `-O XLSFormCHTStrategy`. The
calculation is `int((today()-date(${birthday})) div 30.25)`, and `inputs/contact` has no
`date_of_birth`.

---

## Part II — Fix

### Root cause

`XLSFormCDSSStrategy.tricc_operation_age_*` use `"birthday"` as the default field, and
`XLSFormCHTStrategy` inherits them. The CHT injection of the `date_of_birth` input and of the
`patient_dob` calculate was commented out in `get_contact_inputs` and
`get_contact_inputs_calculate` (it removed a drawn field with the same name). The argument
branch read `ref_expressions[0].value`, but `_tricc_operation_expression` hands over
expressions already serialized as strings.

### The fix, as a rule

- An age function with no field reads `default_dob_expression()`. That is `${birthday}` in
  CDSS (unchanged) and `${patient_dob}` in CHT.
- When a CHT form uses an age function with no field, it gets:
  - a hidden `date_of_birth` in the `inputs/contact` group, unless the group already has one;
  - a `patient_dob` calculate, `../inputs/contact/date_of_birth`, in the header before the
    form's own rows.
- A field of the same name drawn in the form is kept: nothing is injected over it. For
  `date_of_birth`, tricc logs a warning naming the clash.
- No age function with no field means no injection, so other forms are unchanged.
- With a field, the age is computed from that field's serialized expression.
- `XLSFormCHTHFStrategy` still rejects the age functions (#116).

### Code checklist

- [x] `xlsform_cdss.py`: `default_dob_expression()`, `_days_since_birth()`; the three
      `tricc_operation_age_*` use them; the argument is the serialized expression.
- [x] `xlsform_cht.py`: `CONTACT_DOB_FIELD`, `PATIENT_DOB`, `default_dob_expression()` sets
      `_age_from_contact`; `process_export` resets it per form; `get_contact_inputs` and
      `get_contact_inputs_calculate` inject when it is set; `_drawn()` keeps drawn fields.

### Regression tests

`tests/test_cht_age_from_contact.py`:

- the age functions read the contact's date of birth (fails on `develop`);
- `patient_dob` comes before the age calculations (fails on `develop`);
- no age function, no injection;
- an explicit field is kept (crashed on `develop`);
- CDSS keeps the `birthday` default.

`tests/test_strategies/test_cht_hf_age.py::test_cht_still_writes_age_operator` now expects
`${patient_dob}`.

### Acceptance criteria

- [x] Global ALMANACH, CHT: child, child_after_test, yi and yi_after_test compute the age from
      `../inputs/contact/date_of_birth`. The facility form has no age and is unchanged.
- [x] Full suite passes.

### Open questions

None. An empty or missing `date_of_birth` leaves the age empty (no `today()` fallback, which
would make every patient a newborn).
