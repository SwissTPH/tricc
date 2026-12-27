# Global ALMANACH with segments and dispatch: editor expressions, unreachable pages, unused-table warning

| Field             | Value                                                                                   |
| ----------------- | --------------------------------------------------------------------------------------- |
| **Status**        | Implemented (approved 2026-12-27, in conversation)                                      |
| **Branch target** | `fix/dmn-dispatch-global` → `feature/dmn-dispatch` (#208)                               |
| **Scope**         | `YamlStrategy`, `converters/segments`, `strategies/input/base_input_strategy`, `converters/decision_table` |
| **Related**       | `feature/20261224-dmn-dispatch.md` §2.1, §2.2; tricc-frontend `format/schema/expression.ts` (feature/20260825-guided-authoring.md §4) |

---

## Part I — Issue analysis

### Symptoms

The Global ALMANACH project, exported from the TRICC platform, did not build with segments and dispatch:

- XLSForm: `node None from page Calculations (child) doesnot have a valid link: calculation`.
- CHT and FHIR: `node None from page Registration (patient record) doesnot have a valid link: registration-fhir`.

Both activities exist and are reached by a kept segment or the chosen dispatch target. Earlier in the log:
`Invalid YAML activity definition: … nodes.7.calculate Input should be a valid string … {'intent': …}`.

Once that was past, the walkthrough hung with "Stashed node list was unchanged" (a Wait for the segment
page `child__1200_alerts_reminders_education`), which names nothing the author can fix.

### Who is affected

Every output, for any YAML project whose authors wrote an intent next to an expression in the editor, and
any project with a page whose start node has no edge.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| `calculate: {intent, expression}` (the editor's format) reads as its expression | The whole activity is rejected; a link to it fails later with a misleading message |
| A page whose start node leads nowhere is reported by name | The walk hangs, then "Stashed node list was unchanged" |
| A dispatch table used by `segments:` is not reported | `decision table '…' is not called by any expression` |

### How to reproduce

1. `tests/data/projects/segments_global`, built with XLSForm, CHT and FHIR (before the fix: the targets
   are rejected and the build fails).
2. `tests/data/projects/segment_root_unconnected` (before the fix: the walk hangs).

### Out of scope

- The project's content problems (a page with no start edge, facility values that no segment populates):
  reported to the author, not worked around in tricc_oo.
- An activity called by Go to from two segment / start pages deadlocks the walk. Pre-existing on
  `develop`, not hit by Global; its own issue.

---

## Part II — Fix approach

### 1. Root cause

- `YamlNode.relevance / calculate / expression / constraint`, `YamlOption.relevance` and
  `YamlActivity.applicability` are `Optional[str]`. The editor writes an authored expression as a CQL string
  or `{intent, expression}` (tricc-frontend `expressionSchema`). Pydantic rejects the object; `load()` logs
  and drops the activity, so a Go to that names it later has no target. The segment planner was not at
  fault: it adds the chosen target's file and keeps activities that a kept segment also reaches.
- A page whose root has no outgoing edge, and no calculate with no incoming edge (a diagnosis, a populate:
  the activity's other way in), is never entered. Its end is never reached, and whatever waits for it never
  resolves. Nothing checked it before the walk.
- `check_project_tables` counts only expression calls; a dispatch of `segments:` is resolved before the build.

### 2. Fix

- `expression_text(value)`: `{intent, expression}` (keys a subset of those two) reads as `expression`; an
  intent with no expression reads as no expression, with a warning naming where; anything else is unchanged.
  Applied in `YamlStrategy.load` before validation (node fields above, option `relevance`, activity
  `applicability`) and in the segment scan (`applicability`). The ERROR for a rejected activity names its id.
- `check_page_roots(project)`, in `link_project` before the walk: a page with an end, whose root has no
  outgoing edge (by `next_nodes` or the page's edges) and that has no dangling calculate other than an
  injected bridge, is `E_PAGE_ROOT_UNCONNECTED`, naming every such page and its root.
- A table named by a `dispatch` entry of the intervention's `segments:` is not reported as unused.

### 3. Code checklist

- [x] `strategies/input/yaml.py`: `AUTHORED_EXPRESSION_FIELDS`, `expression_text`, `_normalize_expressions`
- [x] `converters/segments.py`: `_scan_yaml` reads the applicability through `expression_text`
- [x] `strategies/input/base_input_strategy.py`: `check_page_roots`, called by `link_project`
- [x] `converters/decision_table.py`: segment dispatch tables are used

### 4. Tests

`tests/test_segments_global.py` (fail before the fix: the fixture's build fails, the unconnected page hangs):
dispatch targets not in `activity:`; an activity reached from a kept segment and from a left-out target; editor
expressions on calculate, relevance, constraint and option relevance; a drawn `start` page used as a segment
with a run-time applicability; a page entered through its diagnosis (no root edge, still valid); no unused
warning for the dispatch table; `E_PAGE_ROOT_UNCONNECTED`; `expression_text` cases.

### 5. Acceptance criteria

- The Global project builds for XLSForm, CHT and FHIR once its content problems are corrected.
- The unmodified project stops with `E_PAGE_ROOT_UNCONNECTED` naming `general-feeding-recommendations`.

---

## Open questions

None.
