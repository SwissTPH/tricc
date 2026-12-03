# A YAML project's process pages are not chained when a called activity is loaded first

| Field             | Value                                                                 |
| ----------------- | --------------------------------------------------------------------- |
| **Status**        | Implemented (approved 2026-12-03, in conversation)                    |
| **Branch target** | `fix/yaml-called-activity-not-main` → `develop`                       |
| **Scope**         | `strategies/input/yaml.py` (`_build_activity`, `_assign_start_page`, `_collect_dangling_calculates`), `visitors/tricc.py` (`set_prev_next_node`, `replace_node`) |
| **Related**       | `fix/20261203-simplify-operations.md` (Global ALMANACH builds); SwissTPH/tricc#97 (after-test forms); global-almanach `global.tricc` |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

The Global ALMANACH YAML project (`global.tricc`, 13 process pages per intervention: segments
chained registration → history-and-physical → diagnostic-testing → …) exports a `child` form
of 44 rows and a `yi` form of 43: the registration activity only. No error, no warning.

### Who is affected

Every YAML project with several process pages whose first loaded activity is a called one
(root `activity_start`) that declares no `process`; every output.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| The process pages chained in process order, each called activity inside the page that calls it | The first called activity becomes the `main` page; the process pages are never chained |

### How to reproduce

1. `tests/data/yaml/called_activity_listed_first.yaml`: a called activity, then a registration
   page calling it, then a history page. The form holds only the called activity's question.

---

## Part II — Fix approach

### 1. Root cause

Three defects, found one behind the other:

1. `YamlActivity.process` defaults to `"main"`, and `_assign_start_page` makes any page with
   process `main` the main start page, whatever its root. The draw.io reader
   (`xml_to_tricc.assign_activity_process`) only does so for a `start` root. A called activity
   listed first becomes `main`, and `execute_linked_process` skips the process chaining.
2. Once chained, the walk stalls: `replace_node` links the goto's next node to the activity
   instance with `set_prev_next_node(new, next, old)`, which registers the next node in
   `new.activity` (the instance itself) — `set_prev_next_node` used its `activity` only for the
   edge. The instance then lists the calling page's end among its own end nodes, waits for it,
   and the page end waits for the instance.
3. A populate read drawn without an incoming edge (`segment-registration-child`) is not
   collected as a dangling calculate (`_collect_dangling_calculates` takes `TriccNodeCalculate`
   only; draw.io takes every `TriccNodeCalculateBase`): it is never walked, and its readers wait.

### 2. Fix

1. A page whose root is not a `start` and that declares no `process` is not a start page:
   `process` is copied to the activity and its root only when the file declares it (`process:
   main` on an `activity_start` page, a single-page project, still makes it `main`).
2. `set_prev_next_node` passes its `activity` to `set_prev_node` / `set_next_node`, and
   `replace_node` links the replaced node's neighbours in the page.
3. `_collect_dangling_calculates` takes every `TriccNodeCalculateBase` without an incoming edge
   but the root, as draw.io does.

### 3. Code checklist

- [x] `yaml.py`: declared process only; `_assign_start_page` skips an undeclared non-start page.
- [x] `visitors/tricc.py`: `set_prev_next_node` passes `activity`; `replace_node` uses the page.
- [x] `yaml.py`: dangling populate reads collected.

### 4. Tests

`tests/test_yaml_called_activity_not_main.py` on `called_activity_listed_first.yaml`: the three
questions are in the form (before: only the called activity's).

### 5. Acceptance criteria

- The Global `child` and `yi` forms hold every segment reached before the first content stall
  (see Open questions).

---

## Open questions

1. `global.tricc` then stops on forward references in its content (a proposed diagnosis read
   before the activity that asks its inputs, e.g. `CHE.B23.DE03` on the cough answers):
   reported on the Global side, not a TRICC defect.
