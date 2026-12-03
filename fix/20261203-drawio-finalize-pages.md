# Bug: draw.io input passes `project.pages` instead of the project when there are several start pages

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented (approved 2026-12-03, in conversation) |
| **Branch target** | `fix/119-drawio-finalize` → `refactor/code-quality` |
| **Scope**         | `DrawioStrategy` (`tricc_oo/strategies/input/drawio.py`, `finalize`) |
| **Related**       | Found by the code quality pass (`refactor/code-quality`, report and `docs/codebase-summary.md` §10). Reproduced on `origin/develop` at `1b225c6` by a unit test (`tests/test_strategies/test_drawio_finalize.py`); not reachable from a real draw.io file today (see Part II §1). |
| **Issue**         | #119 |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

When the draw.io input finishes a project without a main flow, it hands the list of pages to
the step that links each start page, where that step expects the whole project. The step would
stop at once with an error (the list has none of the project's settings).

Today a draw.io file never gets there: when there is no main start page, the input always
builds one main flow that chains the processes, and takes the other path. The faulty path is
dead code that duplicates, with the bug, the shared code the YAML input and mixed builds use.

### Who is affected

No draw.io build, by design: a draw.io file without a project intervention is one single
intervention, so the input always wraps its start pages in a generated "main" start. The faulty
branch can only be reached if that wrapper is removed; it is dead code to delete, not a path
to repair.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| Every start page is processed with the project, as in the main-flow branch. | `process_pages` receives `project.pages` (a dict); `project.call_state` on it raises `AttributeError`. |
| draw.io, YAML and mixed builds finish a project the same way. | draw.io has its own copy of the finishing code, without the project-wide call state set up first. |

### How to reproduce

1. Unit level: call `DrawioStrategy.finalize` with `execute_linked_process` returning `None`
   and `start_pages` holding two processes → `process_pages` is called with `project.pages`.
2. A draw.io file with two start processes and no main process does **not** show it: a main
   flow is built and the build succeeds. (The original step 1–2 in this issue does not
   reproduce.)

### Out of scope

- `execute_linked_process` raises `IndexError` when no start page belongs to a known process
  (`base_input_strategy.py:77`). Separate issue if wanted.
- The other defects found by the same pass have their own issues.

---

## Part II — Fix approach

### 1. Root cause

`tricc_oo/strategies/input/drawio.py:157`, `DrawioStrategy.finalize`. In the
`elif project.start_pages` branch, lines 172 and 174 call
`self.process_pages(page, project.pages)`, but `process_pages(self, start_page, project)`
(line 61) reads `project.call_state`, `project.pages`, `project.code_systems` and so on.

The branch is reached only when `execute_linked_process` (`base_input_strategy.py:31`) returns
a falsy value. It never does: with `"main"` in `start_pages` it returns that page; without it,
it builds and returns the `a-main` activity, or raises `IndexError` when no page has a known
process. So the bug is latent.

The same logic exists, correct, in `BaseInputStrategy.link_project`
(`base_input_strategy.py:296`): it also sets one `CallState` per project before the walks
(`feature/20261125-calculate-functions.md` §2.6), which `finalize` does not. `YamlStrategy.finalize`
(`yaml.py:720`) and the mixed-input path (`runner.py:282-285`, which uses a `DrawioStrategy` as
linker) already call `write_terminology` then `link_project`.

### 2. Fix

Rule: every input strategy finishes a project through `BaseInputStrategy.link_project`;
`process_pages` always gets the project.

Change: `DrawioStrategy.finalize` keeps its log line and `write_terminology`, then
`return self.link_project(project)`. The duplicated branches go.

Behaviour difference: with no start page at all, `finalize` returned `None`; `link_project`
returns the project when it has pages. Both callers (`execute`, `runner.py:280`) pass the result
on, and the main-flow path already returns the project, so nothing reads the `None`.

### 3. Code checklist

- [x] `strategies/input/drawio.py` `finalize`: `write_terminology` then `return self.link_project(project)`.
- [x] Docstring on `finalize` pointing to `link_project`.

### 4. Tests

- `tests/test_strategies/test_drawio_finalize.py::test_finalize_without_main_passes_project`
  (patch `tricc-119.test.patch`): `execute_linked_process` patched to return `None`, two
  processes in `start_pages`; asserts every start page is processed in order with the project.
  **Seen failing** on `1b225c6`: `process_pages` got `project.pages`. Passes with either the
  one-word fix or the `link_project` change.
- Full suite (draw.io regression builds) stays green: with the `link_project` change applied on a
  scratch copy, 2019 passed, 147 skipped (the 2018 of `1b225c6` plus the new test).
  On `refactor/code-quality` (`36180f5`): seen failing before the change, then 2187 passed,
  147 skipped with it.

### 5. Acceptance criteria

- The regression test passes; the full suite stays green.
- `DrawioStrategy.finalize` and `YamlStrategy.finalize` both end in `link_project`.

---

## Open questions

None.

---

## Decisions

- 2026-12-03: Part I corrected: the faulty branch is not reachable from a draw.io file today (a main flow is always built), so the original reproduction steps do not show it; reproduced at unit level. (analysis)
- 2026-12-03: the generated "main" start is intended: draw.io without a project intervention means a single intervention (@delcroip). So the `elif project.start_pages` branch is dead by design; the fix removes it and delegates to `link_project`.
- 2026-12-03: approved in conversation (@delcroip).
- 2026-12-03: open question 1 (minimal fix or delegate to `link_project`): recommendation accepted, delegate.
- 2026-12-03: implemented on `refactor/code-quality`, where the bug was still present; the item is removed from the known debt list in `docs/codebase-summary.md` §10. (implementation)
