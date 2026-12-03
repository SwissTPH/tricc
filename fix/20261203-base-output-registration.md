# Bug: `BaseOutPutStrategy` registration decorates a helper function, not the class

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented (approved 2026-12-03, in conversation) |
| **Branch target** | `fix/116-118-120-121-122-bundle` → `refactor/code-quality` |
| **Scope**         | `tricc_oo/strategies/output/base_output_strategy.py`, `tricc_oo/strategies/registry.py` |
| **Related**       | Found by the code quality pass (`refactor/code-quality`, report and `docs/codebase-summary.md` §10). Reproduced on `origin/develop` at `1b225c6`. Same registry as #117 (`drop-spice-register-dhis2`); #129 (OpenMRS is registered but abstract). |
| **Issue**         | #118 |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

`@register_output_strategy("BaseOutPutStrategy")` sits on `def _wrapped(expr)` (line 10–11) instead of `class BaseOutPutStrategy` (line 47); commit 68fadb5 inserted `_wrapped` and `bracket_arithmetic` between the decorator and the class. `get_output_strategy("BaseOutPutStrategy")` returns a function and `list_output_strategies()` lists `_wrapped`; the error message for an unknown strategy offers both as "available strategies".

### Who is affected

Tools that list or look up output strategies (CLI help, platform, capability statements); anyone selecting by name (`-O _wrapped` or `-O BaseOutPutStrategy` fails with an unrelated `TypeError`).

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| The registry holds strategy classes only; the abstract base is not offered as a strategy. | A plain function is registered under two names (`BaseOutPutStrategy`, `_wrapped`). |

### How to reproduce

1. `python -c "import tricc_oo.strategies as s; print(s.list_output_strategies()['_wrapped'])"` → `<function _wrapped …>`.

### Out of scope

- `HTMLStrategy` and `OpenMRSStrategy`, registered but abstract (Open question 1; OpenMRS in #129).
- Registering `DHIS2Strategy` (#117).

---

## Part II — Fix approach

### 1. Root cause

`base_output_strategy.py:10`: `@register_output_strategy("BaseOutPutStrategy")` was written above `class BaseOutPutStrategy`. Commit `68fadb5` (2026-11-24, one zscore operator / `bracket_arithmetic`) inserted `_wrapped` and `bracket_arithmetic` right under the decorator, so it now decorates `_wrapped` (`:11`). `register_output_strategy` (`registry.py:73-91`) accepts any object: it stores it under the given name and, through `setdefault(cls.__name__, cls)`, under `_wrapped` too. The input and test decorators have the same gap.

Before `68fadb5` the abstract base itself was registered, which was no more useful: it cannot be instantiated.

### 2. Fix

Rules:

- Only strategy classes are registered. `register_input_strategy`, `register_output_strategy` and `register_test_strategy` raise `TypeError` when given anything but a class.
- An abstract base (`BaseOutPutStrategy`, `BaseInputStrategy`) is not registered.

Change: delete the decorator line at `base_output_strategy.py:10` (do not move it to the class), and the then unused `register_output_strategy` import (`:5`). In `registry.py`, add `if not isinstance(cls, type): raise TypeError(...)` at the top of each decorator's inner function.

### 3. Code checklist

- [x] `base_output_strategy.py`: remove `@register_output_strategy("BaseOutPutStrategy")` and the import.
- [x] `registry.py`: class check in the three decorators.
- [x] Optional cleanup in the same file: `get_input_strategy` / `get_output_strategy` test `name_or_cls in …` twice (the "fallback" branch is dead); remove the duplicate. Already done by PR #128.

### 4. Tests

`tests/test_strategy_registry.py` (added to the registry tests PR #128 created):

- `test_every_output_strategy_is_a_strategy_class[<name>]`: each value is a subclass of `BaseOutPutStrategy`. Fails today for `BaseOutPutStrategy` and `_wrapped`.
- `test_every_input_strategy_is_a_strategy_class[<name>]`: same for input (passes today; guard).
- `test_abstract_base_and_helpers_are_not_registered`: no `_wrapped`; `get_output_strategy("BaseOutPutStrategy")` raises `ValueError`. Fails today.
- `test_registering_a_function_is_refused[input|output|test]`: decorating a function raises `TypeError`. Fails today (3 cases).

### 5. Acceptance criteria

- `list_output_strategies()` lists only `BaseOutPutStrategy` subclasses, without `BaseOutPutStrategy` and `_wrapped`.
- A decorator placed on a function fails at import time.
- New tests, the full suite and `flake8 tricc_oo` pass.

---

## Open questions

None.

---

## Decisions

- 2026-12-03: approved in conversation (@delcroip).
- 2026-12-03: Open question 1 (refuse abstract classes too): recommendation accepted, not in this fix; `HTMLStrategy` / `OpenMRSStrategy` stay registered, OpenMRS is #129 and DHIS2 registration is #117. (@delcroip)
- 2026-12-03: Root cause re-checked on `refactor/code-quality` (PR #128): unchanged. #128 already removed the duplicate `name_or_cls in …` lookup (optional checklist item, nothing left to do) and added `tests/test_strategy_registry.py`; the regression tests are added to that file instead of a new one. Two pre-existing flake8 E302 in `registry.py` (overload stubs) fixed. `docs/codebase-summary.md` §5 and §10 updated. (implementation)
