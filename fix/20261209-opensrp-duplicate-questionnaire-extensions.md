<!-- fix: slug=opensrp-duplicate-questionnaire-extensions -->

# OpenSRP Questionnaires link their StructureMap twice, so nothing is extracted

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented |
| **Branch target** | `fix/opensrp-duplicate-questionnaire-extensions` → `develop` |
| **Scope**         | `OpenSRPStrategy` (`_wire_questionnaire_extensions`) |
| **Related**       | `fix/20261208-fhir-cross-questionnaire-reads.md` (#174: the next form reads the extracted Observations) |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

On the openSRP app (BKM), Global ALMANACH: after the Registration of a sick child, History and
Physical opens blank. No error is shown or logged. The app has no Observation for the child: the
Registration saved its answers and the Encounter, and nothing else.

### Who is affected

Every OpenSRP export with an extraction StructureMap: no Questionnaire of the package extracts
anything on the app, so every value a later form reads from an earlier one is missing.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| Each Questionnaire links its StructureMap once; the app extracts the Observations / Conditions. | Each Questionnaire links it twice (and its CQL Library twice); the app extracts nothing. |

### How to reproduce

1. Export Global ALMANACH with the OpenSRP strategy.
2. Any `questionnaire/*.json`: two `sdc-questionnaire-targetStructureMap` and two `cqf-library`
   extensions with the same value.
3. On the app, submit the Registration: no Observation is saved.

### Out of scope

- Other duplicate extensions (none found in the Global export).

---

## Part II — Technical specification

### Root cause

`FHIRStrategy.execute` links each Questionnaire to its extraction map and Library
(`_attach_target_structuremap_extensions`, `_attach_cqf_library_extensions`, through
`_set_questionnaire_extension`, which replaces by URL). `OpenSRPStrategy._wire_questionnaire_extensions`
then **appends** the same two extensions again.

android-fhir data-capture reads the link with
`extension.singleOrNull { it.url == TARGET_STRUCTURE_MAP }` (`MoreQuestionnaires.kt`): with two
entries it returns null, `ResourceMapper.extract` takes the definition-based path, and a TRICC
Questionnaire has no `definition`s, so the Bundle is empty, without an error. The duplicate
`cqf-library` is harmless today (the app reads a list) but is the same bug.

Run locally with HAPI `StructureMapUtilities` on the Registration answers from the phone, the same
map produces 9 resources.

### Fix approach

Rule: a Questionnaire-level extension that `FHIRStrategy` already sets is set by URL in the OpenSRP
wiring, never appended. `_wire_questionnaire_extensions` uses `_set_questionnaire_extension` for
`cqf-library` and `targetStructureMap`.

### Code checklist

- [x] `tricc_oo/strategies/output/opensrp.py`: `_wire_questionnaire_extensions` sets
      `cqf-library` and `targetStructureMap` with `_set_questionnaire_extension`.

### Tests

- [x] `tests/test_strategies/test_fhir_structuremap.py`:
      `test_extensions_already_set_by_fhir_strategy_are_not_duplicated` (FHIRStrategy attach, then
      the OpenSRP wiring: one of each). Fails on `develop` with two of each.

### Acceptance criteria

- Global ALMANACH OpenSRP export: every Questionnaire has one `targetStructureMap` and at most one
  `cqf-library`.
- On the app, the Registration extracts its Observations and History and Physical reads them.

---

## Open questions

None.

## Decisions

- 2026-12-09: only the two extensions `FHIRStrategy` also sets are de-duplicated;
  `cqlInputResources` and `planDefinitions` are OpenSRP-only and keep their append.
