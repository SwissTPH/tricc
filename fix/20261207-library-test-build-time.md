# Bug: the library-form test fails when its two builds fall in different minutes

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented (approved 2026-12-07, in conversation; PR to open) |
| **Branch target** | `fix/library-test-build-time` → `develop` |
| **Scope**         | `tests/test_logic_library_retrievals.py` (test only) |
| **Related**       | `feature/20261125-logic-library-retrievals.md` (the test), `GetContentVersion` (build-time content version) |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

CI fails now and then, on any Python version (seen on 3.11, PR #161; the other 3.11 run of the
same commit passed):

```
FAILED tests/test_logic_library_retrievals.py::test_the_project_in_library_form_builds_to_the_same_output
AssertionError: FHIRStrategy/.../Library-functions-Helper.json  At index 30752 diff: b'x' != b'w'
```

The base64 CQL differs by its content version: `202612071020` vs `202612071021`.

### Who is affected

CI only; no output changes.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| The two builds compared byte for byte are equal | They differ when the second build starts in the next minute |

### How to reproduce

1. Run the test across a minute boundary.

### Out of scope

- Reproducible builds in general (a fixed build time, e.g. `SOURCE_DATE_EPOCH`).

---

## Part II — Fix approach

### 1. Root cause

The output strategies stamp the content version with `datetime.datetime.now()` to the minute
(`base_output_strategy`, `xls_form`, `xlsform_cht`, `fhir_form`); the test builds the project
twice and compares every file.

### 2. Fix

An autouse fixture freezes `datetime.datetime.now()` in those modules (2026-01-01 12:00) for
every test of the file.

### 3. Code checklist

- [x] `tests/test_logic_library_retrievals.py`: `_frozen_build_time`.

### 4. Tests

`test_the_project_in_library_form_builds_to_the_same_output` asserts that the frozen time is in
the output.

### 5. Acceptance criteria

- The two tests comparing builds pass whatever the minute.

---

## Open questions

None.
