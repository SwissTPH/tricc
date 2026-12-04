# Bug: OpenMRS: the concepts and encounter type the form uses are not created

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented |
| **Issue**         | #146 |
| **Branch target** | `fix/143-146-openmrs-bundle` → `develop` |
| **Scope**         | `OpenMRSStrategy` (`tricc_oo/strategies/output/openmrs_form.py`), deployment |
| **Related**       | #129 (PR #140, end-to-end check in O3 3.8.0, spec `fix/20261203-openmrs-undefined-constants.md` §6); same bundle: `fix/20261204-openmrs-version-function.md` (#145), `fix/20261204-openmrs-select-conditions.md` (#143), `fix/20261204-openmrs-dropdown-freeze.md` (#144); skill `tricc-openmrs-form` in `workplace_openmrs` (branch `skill/tricc-openmrs-form`) |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

The form refers to uuid5 concepts and an encounter type that the server does not have, so it cannot save an encounter until they are created by hand. TRICC writes nothing that creates them. Integer and decimal fields both become `rendering: number`, so a concept also needs `allowDecimal` for decimals.

### Who is affected

Anyone deploying a TRICC OpenMRS form to a server.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| TRICC writes the metadata the form needs (concepts with datatype / answers / `allowDecimal`, encounter type), e.g. as an Initializer / OCL file or a REST payload. | Only the form JSON is written. |

### How to reproduce

Load a generated form into a fresh O3 3.8.0 and save an encounter: it fails on the unknown concepts. The `tricc-openmrs-form` skill's loader in `workplace_openmrs` created them over REST for tests, guessing datatypes from the renderings.

### Out of scope

- Concept mappings (CIEL, SNOMED) for TRICC questions: TRICC has no mapping to write yet.
- Hidden obs fields (diagnoses written as hidden `obs` without a concept): the O3 form engine does not submit hidden fields.

---

## Part II — Fix approach

### 1. Root cause

`OpenMRSStrategy.export()` writes only `<form_id>.json`. The question concepts (`generate_id(get_export_name(node))`), the answer concepts (`answer_concept(option.name)`) and the encounter type (`uuid5(<form_id>_encounter_type)`) are UUIDs computed at build time and never described anywhere else. The datatype, the answers and whether decimals are allowed are only known to the strategy (`node.tricc_type`), so a loader can only guess them from the rendering (it cannot tell integer from decimal). Also, the form is written with `"published": false`, and the O3 patient chart lists published forms only, so a loaded form cannot be opened without editing it.

### 2. Fix

Rule: the OpenMRS output is deployable as written: next to the form, TRICC writes the metadata the form needs in the format of the OpenMRS **Initializer** module (`openmrs-module-initializer`, shipped in the O3 reference application; 2.12.1 in O3 3.8.0), which loads it at startup.

```
<output>/<form_id>.json                         the form (unchanged location)
<output>/configuration/ampathforms/<form_id>.json   the same form, for Initializer
<output>/configuration/encountertypes/<form_id>.csv Uuid, Void/Retire, Name, Description
<output>/configuration/concepts/<form_id>.csv       Uuid, Void/Retire, Fully specified name:en, Short name:en,
                                                    Description:en, Data class, Data type, Answers, Allow decimals
```

- Copy `configuration/` into the server's configuration directory (`/openmrs/data/configuration` in the O3 Docker images) and restart OpenMRS. No REST payload and no hand step.
- Encounter type: the form's `encounterType` UUID, named as the form's `encounter` value, which Initializer's `ampathforms` loader looks up.
- Concepts: one per `obs` question that has a concept (`Question` class), datatype from the rendering (`number` → Numeric, `radio` / `checkbox` → Coded, `text` → Text, `date` / `datetime`), `Answers` = the answer concept UUIDs in option order, `Allow decimals` = `Yes` for `decimal`, `No` for `integer`. Generated answer concepts (`Misc`, `N/A`) come first. CIEL 1065 / 1066 are expected on the server and not redefined. Fully specified names are `TRICC <question id>` / `TRICC answer <option name>` (unique, as OpenMRS requires); the label is the short name.
- The UUIDs are unchanged (same uuid5 functions), so concepts created earlier by hand are updated in place.
- Integer questions get `questionOptions.disallowDecimals: true`: the server refuses a decimal on an integer concept on save; the engine now refuses it on entry.
- The form is written with `"published": true`.
- Initializer keeps one form per version (the form uuid is derived from name and version, and the older version of the same name is retired); with #145 each build is a new version.

### 3. Code checklist

- [x] `add_concepts(node, question)` called from `generate_question` for obs questions; `answer_concepts` / `question_concepts` collected.
- [x] `export_metadata(form_id)` called from `export()`: `configuration/ampathforms`, `encountertypes`, `concepts`.
- [x] `DATATYPE_BY_RENDERING`, `CONCEPT_COLUMNS`.
- [x] `disallowDecimals` on integer questions; `"published": true`.
- [x] README `OpenMRSStrategy` section.
- [x] Regression tests.
- [x] Skill loader (`workplace_openmrs`, `tricc-openmrs-form/load_form.py`) installs `configuration/` through Initializer instead of creating concepts over REST.

### 4. Tests

In `tests/test_strategies/test_openmrs_form_output.py`, all failing before the change:

- `test_initializer_configuration_is_written`: the `ampathforms` copy equals the form; the encounter type row is (`encounterType`, `encounter`).
- `test_initializer_concepts` (`edge_labels.yaml`): every obs concept is defined with a datatype that fits its rendering and the form's answers in order; integers do not allow decimals; answers are `N/A` and come before the questions; CIEL is not redefined; names are unique.
- `test_decimal_concept_allows_decimals` (`as_group_page_wins.yaml`, `m_temp`): Numeric, `Allow decimals` Yes.
- `test_form_is_published`, `test_integer_fields_disallow_decimals`.
- `test_openmrs_constants.py::test_build_openmrs_yes_no` (#129) now looks for the form at the top of the output folder only, since `configuration/ampathforms/` holds a copy.

### 5. Acceptance criteria

- On O3 3.8.0 with only the TRICC output copied into the configuration directory and a restart, `edge_labels` opens in the patient chart, can be filled and saves an encounter with its obs. Checked on 2026-12-04 (see the PR / session summary for the run).

---

## Open questions

None.

## Decisions

- 2026-12-04: approved in conversation (@delcroip).
- 2026-12-04: Initializer CSV + `ampathforms` rather than an OCL export or a REST payload (recommendation accepted): it is the reference application's own loading path, it handles updates through checksums, and it needs no credentials at build time.
- 2026-12-04: forms are written as published (recommendation accepted): an unpublished form cannot be opened from the patient chart, which made a hand edit necessary.
- 2026-12-04: integer questions get `disallowDecimals` (found in the end-to-end run: the save failed with "Assigning decimal value to numeric concept").
