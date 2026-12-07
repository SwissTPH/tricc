# Bug: XLSForm / ODK CDSS forms reference encounter reads that have no row

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented (approved 2026-12-06, in conversation; issue / PR to open) |
| **Branch target** | `fix/cdss-populate-rows` → `develop` |
| **Scope**         | `XLSFormStrategy` (`export_inputs`, `inject_encounter_reads`, `process_export`), `XLSFormCDSSStrategy` (`process_export`) |
| **Related**       | `feature/populate-context.md` (§10: a hidden `calculate` per populate node), `feature/20261125-requires-and-implied-retrievals.md` ("XLSForm / CDSS read no database"), `feature/20261204-requires-derived-calculates.md` |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

A project whose forms read earlier data (`requires`, populate nodes) builds for CHT but not
for plain XLSForm or ODK CDSS. pyxform rejects the form:

```
XLSForm validation failed: [row : 164] On the 'survey' sheet, the 'relevance' value is invalid.
Reference variables must contain a name from the 'survey' sheet. Could not find the name 'load_CHE_B17_DE22'.
```

Global ALMANACH (`feature/global-tricc` 9356e51) with `XLSFormCDSSStrategy`: 4 of 5 forms fail
(child 4 missing names, yi 1, child_after_test 166, yi_after_test 56: `load_<concept>` and
`<concept>_Vv_1`); only `facility`, which reads nothing, builds.

### Who is affected

`XLSFormStrategy` and `XLSFormCDSSStrategy` (ODK). CHT, CHT-HF, FHIR and OpenSRP are not.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| Each populate node / encounter read has one hidden `calculate` row; ODK reads no record, so the value is empty and a question asked again is not prefilled | No row: the references to `load_x` / `x_Vv_1` point at nothing and pyxform refuses the form |

### How to reproduce

1. `tests/data/projects/requires`, build with `XLSFormCDSSStrategy` (or `XLSFormStrategy`).
2. `consult.xlsx` references `${weight_Vv_1}` and `${load_muac}`, which have no row.

### Out of scope

- Reading the values in ODK (e.g. from ODK Central Entities): a feature, not this fix.

---

## Part II — Fix approach

### 1. Root cause

Populate nodes and `requires` encounter reads are not walked by `activity_export`. Only
`XLSFormCHTStrategy.get_cht_input` writes them (in the `inputs` group, from
`XLSFormCDSSStrategy.export_inputs`). `XLSFormCDSSStrategy.process_export` and
`XLSFormStrategy.process_export` never call `export_inputs`, so their forms have no row for them.

### 2. Fix

Rule: in an XLSForm export without a data source, each populate node that is not a retrieval
(retrievals have their own rows) and not a derived populate is one hidden `calculate` row with
calculation `''`, placed before the walked rows. A name already in the survey keeps its row.

- `export_inputs` moves from `XLSFormCDSSStrategy` to `XLSFormStrategy` (unchanged; CHT still
  inherits it).
- New `XLSFormStrategy.inject_encounter_reads(activity)`, called at the end of
  `XLSFormStrategy.process_export` and `XLSFormCDSSStrategy.process_export`.
  `XLSFormCHTStrategy.process_export` does not call it: CHT keeps its `inputs` group.

### 3. Code checklist

- [x] `XLSFormStrategy.export_inputs` (moved), `inject_encounter_reads`, `process_export`.
- [x] `XLSFormCDSSStrategy.process_export` calls `inject_encounter_reads`.

### 4. Tests

`tests/test_cdss_encounter_reads.py` on the `requires` fixture:

- `XLSFormStrategy` and `XLSFormCDSSStrategy`: `weight_Vv_1` and `load_muac` are one
  `calculate` row each with `''`, before their first reference; the references are unchanged;
  pyxform converts the form. Both fail on `develop` (`KeyError: 'weight_Vv_1'`).
- CHT: `weight_Vv_1` still reads `../inputs/contact/weight`, once.

### 5. Acceptance criteria

- The `requires` fixture and Global ALMANACH build with `XLSFormCDSSStrategy`, every form
  converted by pyxform and accepted by ODK Validate.
- CHT output unchanged.

---

## Open questions

None.
