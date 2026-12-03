# Bug: `SingletonLangClass()` resets its translations on every call

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented (approved 2026-12-03, in conversation) |
| **Branch target** | `fix/116-118-120-121-122-bundle` → `refactor/code-quality` |
| **Scope**         | `models` (`tricc_oo/models/lang.py`) |
| **Related**       | Found by the code quality pass (`refactor/code-quality`, report and `docs/codebase-summary.md` §10). Reproduced on `origin/develop` at `1b225c6` by `tests/test_lang_singleton.py`. |
| **Issue**         | #122 |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

`SingletonLangClass.__new__` returns the single instance, but `__init__` still runs on every
`SingletonLangClass()` and replaces `self.po_file` with a new empty `POFile()`. The messages
collected so far for the `.po` file are lost. The loaded language catalogues (`languages`) are
kept: only the message list is reset.

A message seen before the reset is never added again, because the list of seen messages is kept
apart from the `.po` file and is not reset.

### Who is affected

Any code that collects messages for a `.po` file (`to_po_file`) while the class is instantiated
more than once. Six modules create it at import time, and
`serializers/xls_form_translations.py` creates it again for every translated text, so the
message list is emptied during an XLSForm build.

No build writes the `.po` file today (the call in `tests/build.py` is commented out), so no
current output is wrong. The bug blocks using `to_po_file` again.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| One message list for the whole build. | Each `SingletonLangClass()` call starts an empty list. |
| A message used again after a second call is in the list. | It is missing for good. |

### How to reproduce

1. `a = SingletonLangClass(); a.get_trads("Hello"); b = SingletonLangClass()` → `a is b`, and
   `a.po_file` is empty.
2. `b.get_trads("Hello")` → `b.po_file` is still empty.

### Out of scope

- `join_trads` in the same class is also broken (no `self`, merges `trads_1` with itself). It
  has no caller; leave it for a clean-up.
- The other defects found by the same pass have their own issues.

---

## Part II — Fix approach

### 1. Root cause

`tricc_oo/models/lang.py`, class `SingletonLangClass` (lines 4–15):

- `__new__` (line 12) caches the instance on the class, but Python calls `__init__` on the
  returned object after every `SingletonLangClass()`. `__init__` (line 9) sets
  `self.po_file = POFile()` each time.
- `entries` (line 6) is a class attribute list. `get_trads` (lines 36–38) adds a message to
  `po_file` only when it is not in `entries`. After a reset `entries` still holds the old
  messages, so they are never written to the new `po_file`.

`serializers/xls_form_translations.py:57` (`_gettext`) calls `SingletonLangClass()` for each
text, so the reset happens during every XLSForm build with languages.

The Part I statement that "translations" were dropped was not exact: `languages` is an instance
attribute set by `add_trad` and `__init__` does not touch it. Only `po_file` is reset.

### 2. Fix

Rule: `SingletonLangClass()` builds its state once. Later calls return the same instance with
`po_file`, `entries` and `languages` unchanged. A message is in `po_file` once it has gone
through `get_trads`.

Change: create the state in `__new__` when the instance is first made, and remove `__init__`.
Make `entries` an instance attribute created together with `po_file`, so the two stay in step.
Rename the `__new__` parameter to `cls`.

### 3. Code checklist

- [x] `models/lang.py`: `__new__(cls)` creates the instance once and sets `po_file = POFile()`,
      `entries = []`, `languages = None` on it; remove `__init__`.
- [x] Remove the class-level `entries = []` and `po_file = None`.
- [x] Docstring on the class saying it is a process-wide singleton.

### 4. Tests

- `tests/test_lang_singleton.py` (added to the tests PR #128 created; its `langs` fixture now also resets `po_file`):
  - `test_second_call_keeps_po_file`: a message added before a second `SingletonLangClass()` is
    still in `po_file`. **Seen failing** on `1b225c6`: `po_file` is `[]`.
  - `test_message_seen_before_a_second_call_is_still_written`: a message used before and after a
    second call is in `po_file`. **Seen failing**: `po_file` is `[]`.
- Full suite stays green (2018 passed at `1b225c6`).

### 5. Acceptance criteria

- Both regression tests pass.
- `SingletonLangClass() is SingletonLangClass()` and its `po_file` keeps every message.
- No change in any XLSForm or FHIR output (no build writes the `.po` file).

---

## Open questions

None.

---

## Decisions

- 2026-12-03: Part I corrected: only the `.po` message list is reset, not the language catalogues; `add_trad` does not touch it; no build writes the `.po` file today. (analysis)
- 2026-12-03: approved in conversation (@delcroip).
- 2026-12-03: Open question 1 (a `reset()` class method for tests): recommendation accepted, not in this fix; the regression tests use unique message ids. (@delcroip)
- 2026-12-03: Root cause re-checked on `refactor/code-quality` (PR #128): unchanged (`models/lang.py:4-15`). #128 added `tests/test_lang_singleton.py`; the two regression tests are added to it. Its `langs` fixture reset `languages` and `entries` but relied on this bug to empty `po_file` (`test_each_message_enters_the_catalogue_once` fails once `po_file` is kept, checked), so the fixture now also resets `po_file`. `docs/codebase-summary.md` §10 updated. (implementation)
