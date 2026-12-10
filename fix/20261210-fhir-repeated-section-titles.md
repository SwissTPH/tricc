<!-- fix: slug=fhir-repeated-section-titles -->

# FHIR: an activity split by a call repeats its title (empty "Treatment" headers)

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented |
| **Branch target** | `feature/fhir-session-values` → `develop` |
| **Scope**         | `FHIRStrategy` (Questionnaire layout: sections) |
| **Related**       | `feature/20261120-questionnaire-pages.md` (sections and pages) |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

Global ALMANACH, Treatment form on the openSRP app: about ten "Treatment" headers one after the
other, all empty. The Treatment activity calls one activity per drug; each call is a section, so
Treatment's own items are cut into a new section after every call, each with the title. A section
whose items are all off still shows its title.

### Who is affected

FHIR / OpenSRP forms with an activity that calls others in the middle of its flow (not paged).

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| The activity's title once | The title on every section of the activity |

### How to reproduce

`tests/data/yaml/split_section_titles.yaml`: a note, a call, a note in one activity.

### Out of scope

- Hiding a section whose items are all off (an "any item shown" condition: about 170–280 kB more
  FHIRPath per Treatment form).
- One section for the activity with the called ones nested (`asGroup: false` inlining currently
  fails on Global's treatment activities: an unresolved dependence; its own fix).

---

## Part II — Technical specification

### Root cause

`FHIRStrategy` layout (`open_section`) gives each section of a unit the unit's `text`.

### Fix approach

Rule: only the first section of a unit carries its `text` (and `_text`); a continuation section has
an empty text. A page keeps its title (each page is shown on its own).

### Code checklist

- [x] `tricc_oo/strategies/output/fhir_form.py`: `open_section`.

### Tests

- [x] `tests/test_fhir_split_section_titles.py`: the first section titled, the continuation not,
      items unchanged.

### Acceptance criteria

- Global ALMANACH child Treatment: one "Treatment" header.

---

## Open questions

None.

## Decisions

- 2026-12-10: titles only on the first section now; nesting the called activities is a later fix
  (user).
