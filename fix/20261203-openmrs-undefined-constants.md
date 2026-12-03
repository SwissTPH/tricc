# Bug: OpenMRS output fails with NameError (undefined constants)

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented |
| **Issue**         | #129 |
| **Branch target** | `fix/129-openmrs-undefined-constants` → `refactor/code-quality` |
| **Scope**         | `OpenMRSStrategy` (`tricc_oo/strategies/output/openmrs_form.py`) |
| **Related**       | Found by pyflakes (F821) during the develop merge of `feature/logic-library-retrievals` (#127). Reproduced on `origin/develop` at `1b225c6` and again on `origin/refactor/code-quality` at `a291493`. Same "abstract class cannot be built" defect as `DHIS2Strategy` in #117; registry hygiene in #118. |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

`openmrs_form.py` uses `UUID_NAMESPACE`, `CIEL_YES` and `CIEL_NO` in 13 places, but none of them is defined or imported. The OpenMRS output cannot be built at all: today it stops even earlier, with `TypeError: Can't instantiate abstract class OpenMRSStrategy with abstract methods generate_relevance, validate`; once that is past, the first use of a constant raises `NameError`. Past that, a form with an end node or a yes/no branch stops on `AttributeError: 'NoneType' object has no attribute 'replace'`.

### Who is affected

Builds with the OpenMRS output strategy (`-O OpenMRSStrategy`), since May 2026.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| The OpenMRS form is generated, with stable UUIDs and the CIEL yes/no concepts. | `TypeError: Can't instantiate abstract class OpenMRSStrategy …`; behind it `NameError: name 'UUID_NAMESPACE' is not defined` (or `CIEL_YES` / `CIEL_NO`); behind that, on `edge_labels.yaml`, `AttributeError` on a `None` label. |

### How to reproduce

1. `flake8 --select=F821 tricc_oo/strategies/output/openmrs_form.py` → 13 undefined names.
2. `python tests/build.py -i tests/data/yaml/minimal_decision.yaml -o out -I YamlStrategy -O OpenMRSStrategy` → the `TypeError` above.

### Out of scope

- The strategy's low test coverage (~36 %) in general.
- Operators OpenMRS does not write (`get_inherited_value`, `get_repeated_value`): those builds stop with a clear `NotImplementedError`.
- What the O3 form engine makes of the generated form (concepts, skip logic): see the end-to-end check below; each finding goes to its own issue.

---

## Part II — Fix approach

### 1. Root cause

Three defects in `openmrs_form.py`, all from earlier refactors:

- Commit `ceb31d7` (2026-05-26, strategy registry) deleted the module constants while adding `@register_output_strategy` (the diff removes them right above the class):

  ```python
  UUID_NAMESPACE = uuid.UUID('12345678-1234-5678-9abc-def012345678')
  CIEL_YES = "1065AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
  CIEL_NO = "1066AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
  ```

  They are still used in `__init__`, `generate_id`, `generate_question` and the boolean writers (`tricc_operation_equal`, `…_istrue`, `…_isfalse`, …). `import uuid` is still there.
- `OpenMRSStrategy` does not implement two abstract methods of `BaseOutPutStrategy`: `generate_relevance` (its `execute` has `process_relevance` commented out; relevance is written in `generate_question` as `hide.hideWhenExpression`) and `validate`. So `run_grouped_export` (`runner.py`) cannot instantiate it, which hides the `NameError`.
- `generate_question` reads the label with `getattr(node, 'label', '').replace(…)` in two places. The default only applies when the attribute is missing; nodes without a label (`TriccNodeEnd`, `TriccNodeActivityEnd`, `TriccNodeExclusive`: calculate-like nodes that become hidden calculated fields) have the attribute set to `None`, so `.replace` fails.

### 2. Fix

Rules:

- `openmrs_form.py` has no undefined names (`flake8 --select=F821` clean).
- UUIDs are `uuid5` of the namespace `12345678-1234-5678-9abc-def012345678` (the one used before `ceb31d7`, so form, encounter-type and concept UUIDs of earlier builds stay the same); yes / no answers use CIEL `1065AAAA…` / `1066AAAA…`.
- `OpenMRSStrategy` is concrete.
- A field written for a node without a label has the label `""`, never `null`.

Change: restore the three constants after `logger`; add `generate_relevance(self, node, processed_nodes=None, **kwargs)` returning `None` (docstring: relevance is written by `generate_question`) and `validate(self)` (the written form is JSON with a `pages` list, no OpenMRS server call); add `OpenMRSStrategy.clean_label(node)` = `(node.label or '')` with the no-break-space replace and strip, used at both label places.

**Why `""` and not the existing empty-label handling.** There is no `EMPTY_LABEL` constant in `tricc_oo`. The nearest things are:

- `get_empty_label()` on `XLSFormStrategy` (`"---"`) and `XLSFormCHTStrategy` (`"NO_LABEL"`). It is not on `BaseOutPutStrategy`, and it fills the label of a *visible* field ODK requires one for (the "more info" opt-in select, `serializers/xls_form.py:get_more_info_select`).
- `"NO_LABEL"` written by `visitors/xform_pd.py` on rows it turns into hidden fields, and the unused `NO_LABEL = "__NO_LABEL__"` in `visitors/tricc.py`.

The nodes that hit the crash are calculate-like nodes that OpenMRS writes as hidden calculated fields (`hide.hideWhenExpression: "true"`); XLSForm writes the same nodes as `calculate` rows with an empty label. A placeholder text would only matter if it were shown, and the O3 form engine does not require a label on a hidden field (checked end to end, see below). So the fix keeps the empty string, like the XLSForm calculate rows and like `fhir_form.py` (`label = label or ''`), and does not pull the XLSForm placeholder into OpenMRS.

### 3. Code checklist

- [x] Restore `UUID_NAMESPACE`, `CIEL_YES`, `CIEL_NO` with the old values.
- [x] `OpenMRSStrategy.generate_relevance` (no-op, documented) and `validate`.
- [x] `OpenMRSStrategy.clean_label`: `None` label → `""` in `generate_question` (both places).
- [x] `flake8 --select=F821` clean for this file.

### 4. Tests

`tests/test_strategies/test_openmrs_constants.py` (new):

- `test_openmrs_module_has_no_undefined_names`: pyflakes `UndefinedName` on the module is empty (skipped if pyflakes is missing). Failed before (13 names).
- `test_openmrs_constants`: the three values above. Failed before (`AttributeError`).
- `test_openmrs_is_instantiable`: no abstract methods. Failed before (`{'generate_relevance', 'validate'}`).
- `test_build_openmrs_yes_no[minimal_decision.yaml, edge_labels.yaml]`: `tests/build.py … -O OpenMRSStrategy` exits 0, writes one JSON form with the CIEL yes concept and no `null` label. Failed before (exit 1); `edge_labels.yaml` still failed with only the constants and methods fixed (`None.replace`).

### 5. Acceptance criteria

- `-O OpenMRSStrategy` builds `minimal_decision.yaml`, `flat_sections.yaml`, `xlsform_pages.yaml`, `edge_labels.yaml`; yes / no answers carry the CIEL concepts.
- UUIDs equal those of a build made before `ceb31d7` for the same form id.
- New tests, the full suite and `flake8` on the touched files pass.

### 6. End-to-end check (O3 3.8.0, form engine app 13.0.1)

`edge_labels.yaml` built with this fix, loaded into a local O3 (concepts, encounter type, form and `JSON schema` resource through REST) and filled in a patient chart with Playwright (`workplace_openmrs` skill `tricc-openmrs-form`):

- Works: the form loads in the form builder and the Clinical forms workspace; pages, sections, labels, numeric fields, yes/no answers on CIEL 1065 / 1066, skip logic on numbers and on yes/no, hidden calculated fields with an empty label; the encounter saves with its obs once the issues below are worked around by hand.
- Does not work, each for its own issue (not this fix):
  1. A `select_one` / `select_multiple` condition is written `cough.includes('no')` (option name), but the field's value is the answer concept UUID: everything after "Cough = No" stays hidden, and while the select is empty the expression throws and the field is shown.
  2. `select_one` is rendered `select` (dropdown) and `select_multiple` `multiCheckbox` (searchable multi-select): the page freezes (endless re-evaluation) as soon as a hidden calculated field reads one of them. `radio` / `checkbox` renderings work.
  3. `version()` is not a form-engine function (console error, value null).
  4. Integer and decimal both become `rendering: number`; the server needs `allowDecimal` on the concept for decimals.

---

## Open questions

None.

## Decisions

- 2026-12-03: approved in conversation (@delcroip).
- 2026-12-03: Open question 1 (`None` label in `generate_question`): recommendation accepted, extended on request to check the existing empty-label handling; `""` kept, see §2.
- 2026-12-03: Open question 2 (`validate`): recommendation accepted — JSON with `pages`, no server call.
