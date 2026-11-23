# `${name}` in a note's text blocks the whole form when the name has no processed node (`${version}`)

| Field             | Value                                                                                   |
| ----------------- | --------------------------------------------------------------------------------------- |
| **Status**        | Implemented                                                                             |
| **Approval**      | Approved (2026-11-23, in conversation)                                                  |
| **Issue**         | #<n>                                                                              |
| **Branch target** | `fix/<n>-injection-blocks-processing` → `develop`                                       |
| **Scope**         | `visitors/tricc` (`process_operation_reference`, `load_calculate`), `DrawioStrategy`, `XLSFormStrategy` → `XLSFormCHTStrategy`, `OpenMRSStrategy`, `FHIRStrategy` → `OpenSRPStrategy` |
| **Related**       | b0ebfd5 (`${ref}` display text injection), 80d9b97 (message trees), `feature/display-text-injection.md`, `feature/20260909-display-message-ast.md`, `fix/20261116-content-version-reference.md` |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

The Global ALMANACH young-infant form (`build_yi.py`, DrawioStrategy, current `develop`) stops at
the start with "Stashed node list was unchanged: loop likely or unresolved dependence". The
report shows `[version] depends on [version]`, the disclaimer note waiting on `version`, and
the age questions and everything after them waiting on the disclaimer. It built before text
injection (released 1.7.3 gets past this point).

### Who is affected

Any form whose texts inject a name that no processed node provides: fields the export adds
itself (`version`, added by the XLSForm export), or a name that only matches a note or another
node that never gets processed.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| `${version}` shows the form version, as before injection (the XLSForm resolves it to the `version` field) | The note waits for a node named `version` forever |
| An injected name that resolves to nothing is reported and kept as text | The whole form stalls, or `exit(1)` when codesystems are loaded |

### How to reproduce

`global-almanach` `main` 3981d62: `python build_yi.py`. The disclaimer hint on page
Registration (`L2/yi/yi_signs_symptoms_formatted.drawio`, node `fr01A1T6n1-azY_XXQLg-50`)
ends with `${version}`; the only node named `version` is an unlinked note on page "Overall".

### Out of scope

- References in expressions (relevance, calculations): they stay strict.
- The drawings' own errors met after this point (see Part II §5).

---

## Part II — Fix approach

### 1. Root cause

`process_reference` resolves display text (`TEXT_INJECTION_FIELDS` of a
`TriccNodeDisplayModel`) through `process_operation_reference`, the same path as expressions.
There a name is hard:

- a same-activity node of that name that is not processed yet returns `False` (defer) — any
  node kind, a note included, and an unlinked node is never processed;
- a name found nowhere returns `False` without codesystems, forever; with codesystems it
  defers when a concept of that code exists (notes have concepts) and calls `exit(1)` otherwise.

`version` has no value-bearing node: the XLSForm export adds its row after processing
(`inject_version`). So the disclaimer defers forever, and every node after it waits.

### 2. Fix (rules)

References in display text are **soft** (`process_operation_reference(display_text=True)`):

1. Targets are value-bearing nodes only (`is_display_reference_target`): questions
   (`TriccNodeInputModel`), displayed calculates (`TriccNodeDisplayCalculateBase`: calculate,
   add, count, diagnoses…), rhombuses and populates. Notes, select options, flow anchors and
   gotos are not targets.
2. A processed target (same activity first, then the last processed version anywhere)
   resolves as before.
3. The node defers (`False`) only while a target of that name is still to come: an unprocessed
   one in its activity, or a name in `display_targets`, the names of every *linked*
   (`prev_nodes`) target of the project, collected once after linking
   (`collect_display_reference_targets`) and passed by `DrawioStrategy.process_pages` →
   `load_calculate` → `process_reference`. Unlinked nodes are never walked, so they are left out.
4. Otherwise the `${name}` stays a `TriccReference` in the message: never `exit(1)`, never a
   deferral. It is logged once per node: `info` when an export provides the name, else
   `warning` "kept as text". Later passes (output strategies, no `display_targets`) skip it the
   same way.
5. Each output strategy lists the names it provides (`provided_text_references`):

   | Strategy | Names | Rendering |
   | --- | --- | --- |
   | `XLSFormStrategy`, `XLSFormCDSSStrategy` | `version` | `${version}` → hidden `version` row |
   | `XLSFormCHTStrategy`, `XLSFormCHTHFStrategy` | `version`, `contact_id`, `facility_id`, `external_id`, `data_load`, `created_by`, `created_by_person_uuid`, `created_by_place_uuid`, `created_by_place_uuid_user`, `patient_uuid`, `patient_sex`, `patient_name` | `${name}` → the `inputs` / calculate rows (ambiguous `name`, `_id`, `source_id` left out) |
   | `OpenMRSStrategy` | `version` | hidden `version` question |
   | `FHIRStrategy`, `OpenSRPStrategy` | `version` | the build version literal in the text's FHIRPath (`CONTENT_VERSION`) |
   | `HTMLStrategy` | — | |

   Any other kept name renders as the text `${name}`.

### 3. Code checklist

- [x] `visitors/tricc.py`: `DISPLAY_REFERENCE_TARGETS`, `is_display_reference_target`,
      `collect_display_reference_targets`, `log_kept_display_reference`;
      `process_operation_reference(display_text, display_targets)`; `process_reference` and
      `load_calculate` pass `display_targets`; the log-once set is cleared with the walk caches.
- [x] `strategies/input/drawio.py`: `display_targets` for `load_calculate` (YAML reuses it).
- [x] `visitors/text_injection.py`: `export_provided_text_references()` (name → strategies).
- [x] Output strategies: `provided_text_references` on `BaseOutPutStrategy`, `XLSFormStrategy`,
      `XLSFormCHTStrategy`, `OpenMRSStrategy`, `FHIRStrategy`;
      `FHIRStrategy._fill_provided_text_references` for the dynamic text.
- [x] Docs: `docs/tricc-elements.md`, `docs/testing/transformation-test-coverage.md`.

### 4. Tests

`tests/test_display_reference_soft.py`, fixtures `tests/data/yaml/display_ref_*.yaml`:

- `display_ref_export_field.yaml` — `${version}` in a note: processing completes; XLSForm label
  `Content release ${version}` with the `version()` row; FHIR text expression holds the build
  version literal, no `linkId='version'`. **Fails before the fix** (`SystemExit` from the stall).
- `display_ref_note_only.yaml` — `${remark}` where `remark` is only an unlinked note: kept as
  text with a warning. **Fails before the fix** (`SystemExit`).
- `display_ref_calculate_order.yaml` — `${double_age}`, a calculate the walk reaches after the
  note: the note label holds the calculate node and `path_len` is not lower (guard; passes
  before and after).
- Unit: a pending name in `display_targets` defers; an empty index keeps the text; a processed
  calculate in another activity resolves.

### 5. Acceptance criteria

- The young-infant draw.io build gets past registration: met. `${version}` is left to the
  export, `${tests_display}` (an unlinked calculate on `yi_signs_symptoms`) is kept as text with
  a warning.
- The build then stops in the common treatment calculates
  (`L2/common/ALMLBY_Calculations_formatted.drawio`) with `Reference not found in codesystems:
  final.CHE.B23.DE31 in tetracycline_ointment_diag`: they reference child-only diagnoses
  (`final.CHE.B23.DE14/20/25/26/28/31/37/44/45/47/48/60`, and in the stall report DE06, 17, 18,
  19, 30, 32–35, 38, 40, 42, 52, 56, 59, 62, 64, 66, 70) that `build_yi.py` does not load
  (`L2/child` excluded). Drawing issue, not fixed here.

---

## Open questions

1. FHIR / OpenSRP: `${version}` in text now shows the build version, where
   `fix/20261116-content-version-reference.md` decided not to reserve `version`. The rule is
   limited to display text with no node of that name (expressions still need
   `GetContentVersion()`), and keeps the legacy drawings working in every export.
   **Recommendation:** keep; drop the FHIR row of the table if the reservation must stay XLSForm-only.
2. A kept unknown `${name}` in an XLSForm label makes pyxform reject the form at conversion.
   **Recommendation:** keep it visible (the build warns and the author must fix the drawing);
   do not silently drop the token.

## Decisions

- 2026-11-23: display references are soft; notes are not targets; export-provided names listed
  per strategy (brief, in conversation).
