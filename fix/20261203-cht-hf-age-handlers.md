# Bug: CHT HF `age_*` operators raise TypeError instead of a clear 'not supported'

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented (approved 2026-12-03, in conversation) |
| **Branch target** | `fix/116-118-120-121-122-bundle` → `refactor/code-quality` |
| **Scope**         | `XLSFormCHTHFStrategy` (`tricc_oo/strategies/output/xlsform_cht_hf.py`), `XLSFormCDSSStrategy` (`xlsform_cdss.py`, `tricc_operation_has_qualifier`) |
| **Related**       | Found by the code quality pass (`refactor/code-quality`, report and `docs/codebase-summary.md` §10). Reproduced on `origin/develop` at `1b225c6`. `capabilities/xlsform-cht-hf/statement.json` already removes `AGE_*` / `AgeIn*` for this output (`feature/20261125-output-capabilities.md`). |
| **Issue**         | #116 |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

Using `AgeInDays()`, `AgeInMonths()` or `AgeInYears()` in a CHT health-facility build stops the build with `TypeError: XLSFormCHTHFStrategy.tricc_operation_age_month() takes 2 positional arguments but 3 were given` instead of a clear "not supported" message.

### Who is affected

CHT health-facility builds (`XLSFormCHTHFStrategy`) of projects that use the age functions and have no active capability statement for this output (with an active statement, the capability check rejects the function earlier with `E_OUTPUT_UNSUPPORTED`). The same defect hits a has-qualifier operation in every XLSForm CDSS / CHT / CHT HF build.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| The build stops with "AgeInMonths is not supported by XLSFormCHTHFStrategy" (`NotImplementedError`). | A `TypeError` about argument counts. |

### How to reproduce

1. A calculate `AgeInMonths() < 2`, no capability statement active.
2. Build with `-O XLSFormCHTHFStrategy`.

### Out of scope

- Supporting the age functions in CHT HF (the capability statement says they are not; Open question 1).
- The other defects found by the same pass have their own issues.

---

## Part II — Fix approach

### 1. Root cause

`XLSFormStrategy.get_tricc_operation_expression` (`tricc_oo/strategies/output/xls_form.py:539-541`) calls every handler as `callable(ref_expressions, original_references)`. Three handlers in `XLSFormCHTHFStrategy` (`xlsform_cht_hf.py:30-37`: `tricc_operation_age_day`, `_age_year`, `_age_month`) are declared `(self, exps)`, so Python raises `TypeError` on the call before their `NotImplementedError` runs. `AgeIn*()` parses to `AGE_DAY` / `AGE_MONTH` / `AGE_YEAR` (`tricc_oo/lang/functions.json`, `FUNCTION_MAP` in `cql_to_operation.py`), so any such expression reaches them.

The same signature defect is in `XLSFormCDSSStrategy.tricc_operation_has_qualifier(self, ref_expressions)` (`xlsform_cdss.py:142`); it only repeats what `BaseOutPutStrategy.tricc_operation_has_qualifier` (`base_output_strategy.py:268`) already does with the right signature.

`tests/test_output_capabilities.py::_call` hides the defect: on a "positional argument" `TypeError` it retries with one argument, so the probe sees the `NotImplementedError` and the statement check passes.

### 2. Fix

Rule: every `tricc_operation_<operator>` handler takes `(self, ref_expressions, original_references=None)`. A handler for an operator the output does not support raises `NotImplementedError` naming the function and the strategy.

Change:

- `xlsform_cht_hf.py`: give the three age handlers the dispatcher signature; message `f"AgeInDays is not supported by {type(self).__name__}"` (and Months / Years).
- `xlsform_cdss.py`: delete the redundant `tricc_operation_has_qualifier` (the base class one applies).
- `tests/test_output_capabilities.py::_call`: drop the one-argument fallback, so a wrong signature fails the statement test from now on.

### 3. Code checklist

- [x] `XLSFormCHTHFStrategy.tricc_operation_age_day/_month/_year(self, ref_expressions, original_references=None)` with the clear message.
- [x] Remove `XLSFormCDSSStrategy.tricc_operation_has_qualifier`.
- [x] `tests/test_output_capabilities.py::_call`: call `method(refs, originals)` only.
- [x] Run `tests/test_output_capabilities.py` (statements unchanged: HF still rejects `AGE_*`).

### 4. Tests

`tests/test_strategies/test_cht_hf_age.py` (new; patch `tricc-116.test.patch`):

- `test_cht_hf_age_operator_is_not_supported[age_day|age_month|age_year]`: `get_tricc_operation_expression(TriccOperation(AGE_*))` on `XLSFormCHTHFStrategy` raises `NotImplementedError` naming the strategy. Fails today with the `TypeError`.
- `test_cdss_has_qualifier_is_not_supported`: same for `HAS_QUALIFIER` on `XLSFormCDSSStrategy`. Fails today with the `TypeError`.
- `test_cht_still_writes_age_operator[...]`: `XLSFormCHTStrategy` still writes `${birthday}` (guard; passes today).

### 5. Acceptance criteria

- A CHT HF build with `AgeInMonths()` and no capability statement stops with a `NotImplementedError` that names the function and `XLSFormCHTHFStrategy`.
- No `tricc_operation_*` handler in `tricc_oo` has a signature other than `(self, ref_expressions, original_references=None)` (`grep -nE "def tricc_operation_\w+\(self(, *\w+)?\)" tricc_oo` is empty).
- New tests, `tests/test_output_capabilities.py`, the full suite and `flake8 tricc_oo` pass.

---

## Open questions

None.

---

## Decisions

- 2026-12-03: approved in conversation (@delcroip).
- 2026-12-03: Open question 1 (support the age functions in CHT HF instead): recommendation accepted, keep the rejection; supporting them is an RFC. (@delcroip)
- 2026-12-03: Root cause re-checked on `refactor/code-quality` (PR #128): unchanged (`xlsform_cht_hf.py:30-37`, `xlsform_cdss.py:142`, `tests/test_output_capabilities.py::_call`). Without the `_call` fallback, the old handlers make `test_operators_match_the_writer` / `test_functions_match_the_writer` fail for `xlsform-cht-hf` (checked). Two pre-existing flake8 nits in `xlsform_cdss.py` (E301, W293) fixed with the deletion. (implementation)
