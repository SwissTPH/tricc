# Bug: DHIS2 strategy cannot be selected by name; drop the Spice strategy

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented (approved 2026-12-03, label `fix:approved`) |
| **Issue**         | #117 |
| **Branch target** | `fix/117-drop-spice-register-dhis2` → `refactor/code-quality` (PR #128) |
| **Scope**         | `DHIS2Strategy` (`tricc_oo/strategies/output/dhis2_form.py`), `tricc_oo/strategies/output/spice.py`, `capabilities/` (`spice/`, `README.md`), `.github/workflows/publish-capabilities.yml`, `scripts/bootstrap-capabilities-npm.sh`, `tests/test_output_capabilities.py` |
| **Related**       | Found by the code quality pass (`refactor/code-quality`, report and `docs/codebase-summary.md` §10). Reproduced on `origin/develop` at `1b225c6`. Same registry as #118 (`base-output-registration`); same "abstract class cannot be built" defect as OpenMRS in #129. `feature/20261125-output-capabilities.md` (the capability packages). |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

`-O DHIS2Strategy` stops with `ValueError: Unknown output strategy 'DHIS2Strategy'`. The DHIS2 writer exists and is documented (`docs/cli-and-inputs.md`, `docs/getting-started.md`, `docs/pipeline.md`), but it is not registered. `SpiceStrategy` is not registered either; it is not maintained and is to be removed altogether (decision of @delcroip, 2026-12-02).

### Who is affected

Anyone selecting the DHIS2 output by name (CLI, runner, platform). Spice has no users.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| `DHIS2Strategy` is listed by `list_output_strategies()` and `-O DHIS2Strategy` writes `<form>_metadata.json`; `spice.py`, its capability package and its references are gone. | `DHIS2Strategy` is missing from the registry; `spice.py` and `capabilities/spice/` are dead code that tests and the publish workflow still touch. |

### How to reproduce

1. `python tests/build.py -i tests/data/yaml/basic_flow_with_calc.yaml -o out -I YamlStrategy -O DHIS2Strategy` → `ValueError: Unknown output strategy`.
2. `list_output_strategies()` has neither name.

### Out of scope

- The quality of the DHIS2 metadata itself.
- `HTMLStrategy` and `OpenMRSStrategy`, which are registered but abstract (OpenMRS: #129).
- The other defects found by the same pass have their own issues.

---

## Part II — Fix approach

### 1. Root cause

Two defects in `dhis2_form.py`:

- `class DHIS2Strategy(BaseOutPutStrategy)` has no `@register_output_strategy("DHIS2Strategy")` (on `refactor/code-quality` the unused decorator import was also removed by the dead-import cleanup). `tricc_oo/strategies/__init__.py` imports the module, so registering it is all the lookup needs.
- Registration alone is not enough: `DHIS2Strategy` does not implement the abstract `BaseOutPutStrategy.validate`, so `DHIS2Strategy.__abstractmethods__ == {'validate'}` and `run_grouped_export` (`runner.py:391`) would raise `TypeError: Can't instantiate abstract class`. With both added (tried in the worktree), the YAML fixture builds and writes `basic_flow_metadata.json` with `programs`, `programStages`, `programRules`, … .

`SpiceStrategy` (`spice.py:192`) is unregistered and abstract four times over (`generate_base`, `generate_calculate`, `generate_relevance`, `validate`); only `tests/test_output_capabilities.py::_strategy_class` imports it, through a hand-made `unregistered` map that also covers `DHIS2Strategy`. Its capability package `capabilities/spice/` is listed in `capabilities/README.md`, `.github/workflows/publish-capabilities.yml:61` and `scripts/bootstrap-capabilities-npm.sh:11`.

### 2. Fix

Rules:

- Every concrete output writer in `tricc_oo/strategies/output/` is registered under its class name and can be instantiated.
- There is no Spice output: no module, no capability package, no reference.

Change:

- `dhis2_form.py`: add `@register_output_strategy("DHIS2Strategy")` and a `validate(self) -> bool` that checks the metadata file exists and parses as JSON with a non-empty `programs` list (no server call). `DHIS2Strategy.execute` overrides the base flow and skipped `validate()`; it now calls it after `export`, like the base.
- Delete `tricc_oo/strategies/output/spice.py` and `capabilities/spice/`.
- `tests/test_output_capabilities.py::_strategy_class`: drop the `unregistered` map; use `get_output_strategy(name)` only.
- Remove `spice` from `publish-capabilities.yml` and `bootstrap-capabilities-npm.sh`; drop the Spice row and the "not registered" sentence for DHIS2 / Spice in `capabilities/README.md` (keep the `HTMLStrategy` note).

### 3. Code checklist

- [x] `DHIS2Strategy`: `@register_output_strategy("DHIS2Strategy")`, `validate`, called from `execute`.
- [x] Delete `spice.py`, `capabilities/spice/`.
- [x] `tests/test_output_capabilities.py`: no direct imports of `DHIS2Strategy` / `SpiceStrategy`.
- [x] `publish-capabilities.yml`, `scripts/bootstrap-capabilities-npm.sh`, `capabilities/README.md`.
- [x] `.vscode/launch.json`: drop the "Spice Strategy Test" entry (it named a test that does not exist).
- [x] `docs/codebase-summary.md`, `docs/codebase-inventory.md` (code-quality reports): Spice entries replaced by a one-line "removed by #117" note; DHIS2 marked registered.
- [x] Old specs (`feature/20261125-output-capabilities.md`, `20261008-intervention-name-replaces-form-id.md`, `20260824-output-walk-context.md`) stay as written (history); no edit.
- [x] `CHANGELOG.md` (`[Unreleased]`): "DHIS2Strategy selectable by name; Spice output removed".

### 4. Tests

`tests/test_strategies/test_dhis2_registration.py` (new; patch `tricc-117.test.patch`):

- `test_dhis2_is_registered`: `get_output_strategy("DHIS2Strategy") is DHIS2Strategy`.
- `test_dhis2_is_instantiable`: no abstract methods left.
- `test_spice_is_removed`: no `SpiceStrategy` in the registry, `tricc_oo.strategies.output.spice` does not import, no `capabilities/spice/`.
- `test_build_dhis2_by_name`: `tests/build.py … -O DHIS2Strategy` on `basic_flow_with_calc.yaml` exits 0 and writes one `*_metadata.json` with `programs`.

All four fail on `develop` today (unknown strategy; `{'validate'}`; the module imports; build exits 1).

### 5. Acceptance criteria

- `-O DHIS2Strategy` builds; `list_output_strategies()` lists it.
- `grep -ri spice` in the repo finds only the dated specs under `feature/`, the CHANGELOG entry and the "removed by #117" notes in the two code-quality reports.
- `tests/test_output_capabilities.py` still passes with the DHIS2 statement checked through the registry.
- New tests, the full suite and `flake8 tricc_oo` pass.

---

## Open questions

None.

## Decisions

- 2026-12-03: approved in conversation (@delcroip).
- 2026-12-02: Spice is not maintained and is removed altogether, not registered (@delcroip).
- 2026-12-03: OQ1 (npm): the package is **not** deprecated or unpublished from this PR; `npm deprecate @tricc/capabilities-spice "Spice output removed from tricc_oo"` is left to the user, once, if it is published (@delcroip).
- 2026-12-03: OQ2 `validate`: recommendation accepted (file exists, parses as JSON, has a `programs` list; no DHIS2 server call).
- 2026-12-03: OQ3 frontend: recommendation accepted (no frontend change).

---

## Appendix — DHIS2 test bed and the display of text that is not a data element

Requested with the fix (2026-12-03): import the generated metadata in a real DHIS2, fill the
program in the standard capture app, and compare how notes and help texts can be shown. The
defects below and the recommendation were then fixed in the same PR:
`fix/20261203-dhis2-export-defects.md`.

### Test bed

`dhis2/core:2.42.7` + `postgis/postgis:16-3.4` in Docker (compose project `tricc-dhis2`,
`127.0.0.1:8095`), web Capture app 107.8.1. Fixture: start → integer with `help` / `hint` →
`select_one` → `select_yesno` → rhombus → two notes (yes / no) → calculate. The test bed
(compose file, fixture, scripts, screenshots) is kept outside the repo, under the workspace
`.bug-analysis/dhis2-testbed/`.

- `-O DHIS2Strategy` builds and `validate()` passes.
- `POST /api/metadata?importMode=VALIDATE`: 29 of 30 objects valid. The one error: the
  HIDEFIELD action generated for the calculate `is_heavy` points `dataElement` at a program rule
  variable id (E4045 / E5002). Imported with `atomicMode=NONE`.
- The export assigns the program to no organisation unit; one was created and assigned by hand.
- In Capture the event form opens, is filled (date, weight, cough, symptom) and saved; the event
  is stored with its data values. **The program can be filled.**

Defects seen in the generated metadata (outside #117; proposed as follow-up issues):

1. **HIDEFIELD rules are inverted.** The rule condition is the node's relevance, and DHIS2 hides
   the field when the condition is true: the node is hidden exactly when it should show. On an
   empty form the "Negative" note is already hidden.
2. **Conditions on select answers never match.** `#{has_symptom} == true` is written for a
   yes/no question exported as `TEXT` with an option set; the rule variable gives the option
   *name* (`Yes`, `useCodeForOptionSet` false) and the stored value is the option *code*, which
   is a generated UID (`tHnsoqUxhir`). A `DISPLAYTEXT` test rule fired only once its condition
   was rewritten to `#{has_symptom} == 'Yes'`.
3. HIDEFIELD on a calculate is rejected at import (above).
4. **Notes are exported as `LONG_TEXT` data elements**: the note text is the label of an empty,
   editable text area, and whatever is typed is stored as data. The current code has no path
   that puts notes into section titles; section names come from activity / group labels only.
5. `help` and `hint` are dropped (no `description` on the data element).
6. Minor: `cough_kind` is compulsory although the fixture does not set `required`; the yes/no
   data element has an option set but no `optionSetValue`.

### Options for notes and help texts

Checked in the web Capture app (screenshots in the test bed) unless marked otherwise. Android
facts come from the DHIS2 Android docs ("Program rules supported in Android Capture app") where
cited; nothing was run on Android.

| Option | What the user sees (web Capture) | Conditional? | Android | Cost for TRICC |
| ------ | -------------------------------- | ------------ | ------- | -------------- |
| A. Note as `LONG_TEXT` data element (today) | Label + empty editable text box; typed text is saved | HIDEFIELD | Same (a field) | None now; pollutes the data model, misleading UI |
| B. Note as a section name (the remembered hack) | Section header | HIDESECTION (supported on Android per docs) | Section header | One section per note, breaks the grouping of real questions, long notes make long headers |
| C. Section `description` | Info line (ⓘ + text) under the section title, always visible | Only by hiding the whole section | Not verified | Small: one field on the section |
| D. Data element `description` | ⓘ icon next to the label (tooltip) | With the field | Not verified | Small: fits `help` / `hint` |
| E. Program rule `DISPLAYTEXT` (location `feedback`) | Text in the **Feedback** panel at the right of the form, appears / disappears with the condition | Yes, by design | Supported: event programs show it as the last element of the last section and in the Indicators tab | One rule + action per note; TRICC already writes rules (needs defects 1–2 fixed) |
| F. Custom form (HTML `dataEntryForm` on the stage) | Free HTML between fields: note paragraphs, inline help, own layout; inputs bound by id `<stageId>-<dataElementId>-val` | Fields: yes (HIDEFIELD still applies). Free text: no (static, no script) | Not supported as far as known (Android draws section / default forms); not confirmed in the docs fetched | High: generate and keep in sync an HTML form per stage; required asterisks and section structure are lost; one HTML text, no per-locale translation |

### Recommendation

Do not build the custom form. It only helps the web app, its free text cannot react to answers,
it gives up the Android app (a frequent DHIS2 field client) and translations, and it is a second
renderer to maintain. Use the standard metadata instead:

1. `help` / `hint` → data element `description` (D).
2. Conditional notes (the usual TRICC case: a note behind a rhombus) → a `DISPLAYTEXT` program
   rule with the note's relevance as condition (E); stop exporting notes as data elements.
3. Unconditional notes at the start of an activity → the section `description` (C).
4. Before any of this, fix defects 1–3 (rule polarity, option conditions, rules on
   calculates); otherwise no conditional display works.

A custom form can come later as an opt-in for web-only deployments, if a project needs a
specific layout.
