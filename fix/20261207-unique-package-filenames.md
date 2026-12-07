# Bug: two resources with a long name get the same file in the FHIR / OpenSRP package

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented (approved 2026-12-07, in conversation) |
| **Branch target** | `fix/unique-package-filenames` → `develop` |
| **Scope**         | `converters/fhir/ids` (`readable_resource_filename`); used by `strategies/output/opensrp` and `strategies/output/fhir_form` |
| **Related**       | `push-to-fhir.sh` (OpenSRP package upload) |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

Uploading the OpenSRP package of `global.tricc` (`child_after_test`) to a HAPI server fails on
the package Composition:

```
HAPI-1094: Resource StructureMap/d4dac286-69fc-5904-9856-c1c3add5b0d9 not found, specified in path: Composition.section.entry
```

The Questionnaire of the process "monitor and follow-up of patient" also points at that
StructureMap (`targetStructureMap`), so the form cannot extract its answers on the device.

### Who is affected

FHIR and OpenSRP exports of a project whose form id plus process name is long. In `global.tricc`
it is `imci_icrc_global_child_after_test` with `monitor-and-follow-up-of-patient`. Every resource
written with a readable file name can be hit: StructureMaps, Libraries, PlanDefinitions,
Questionnaires.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| Each resource of the package is written to its own file | The extract and the task StructureMap of the process get the same file name; the second overwrites the first |
| The upload sends every resource the Composition links | The extract StructureMap is missing from the package; the Composition upload is refused |

### How to reproduce

1. Two resources whose `name` is the same for its first 64 characters (after FHIR id
   cleaning) and differs only after, e.g. `<long form id>_<long process>_extract` and
   `..._task`.
2. `readable_resource_filename()` returns the same file name for both.

### Out of scope

- The resource `id` (UUID5 of the full key) and all references are correct; only the file on
  disk is lost.
- The `name` element of the resources may still be the same for both (it is cut at 64
  characters); it is a label, not an identity.

---

## Part II — Fix approach

### 1. Root cause

The StructureMap `name` is already cut to 64 characters where it is built
(`to_fhir_id(form_id, process, role)` in `converters/fhir/structuremap.py` and the OpenSRP task
map), and `readable_resource_filename()` then builds the stem with `to_fhir_id(name)`, also cut
at 64 characters. For `imci_icrc_global_child_after_test_monitor_and_follow_up_of_patient_extract`
and `..._task`, the cut falls before the role suffix, so both stems are
`imci-icrc-global-child-after-test-monitor-and-follow-up-of-patie`. The writers
(`OpenSRPStrategy._write_structure_maps`, `fhir_form` extract StructureMaps) then write both to
`StructureMap-…-patie.json` (and `.map`), and the second write replaces the first.

### 2. Fix

Rule: a readable file name is unique per resource whenever the name may have been cut. When the
cleaned name reaches the 64-character limit (cut here, or already cut upstream), the stem keeps a shorter prefix of the name and ends
with the first 8 characters of the resource `id`: `<prefix>-<id[:8]>`, still at most 64
characters. Short names are unchanged, so existing packages keep their file names.

### 3. Code checklist

- [x] `readable_resource_filename()`: for a name at the 64-character limit, append `-<id[:8]>`
      (when the resource has an `id`), keep the stem within 64 characters.
- [x] Docstring updated.

### 4. Tests

- `tests/test_converters/test_fhir_ids.py`:
  - two resources whose names differ only after 64 characters get different file names (fails
    before the fix);
  - two resources whose names were already cut to the same 64 characters upstream get different
    file names (the real case of `global.tricc`; fails before the fix);
  - a short name is unchanged;
  - a long name without `id` is still cut as before.
- The OpenSRP strategy tests stay green.

### 5. Acceptance criteria

- Re-exporting `global.tricc` with the OpenSRP strategy writes both StructureMaps of
  "monitor and follow-up of patient" in `child_after_test`, and the package uploads without
  HAPI-1094.
