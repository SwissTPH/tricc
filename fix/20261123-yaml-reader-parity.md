# YamlStrategy stalls on projects that DrawioStrategy builds: link nodes dropped, edges wired too early

| Field             | Value                                                                                              |
| ----------------- | -------------------------------------------------------------------------------------------------- |
| **Status**        | Implemented                                                                                        |
| **Approval**      | Approved (2026-11-23, in conversation)                                                             |
| **Issue**         | #<n>                                                                                               |
| **Branch target** | `fix/<n>-yaml-reader-parity` → `develop`                                                           |
| **Scope**         | `YamlStrategy`, `visitors/tricc` (`get_version_inheritance`, `set_prev_next_node`, `replace_node`), output operand renderers (`XLSFormStrategy`, `FHIRStrategy`, `HTMLStrategy`, `OpenMRSStrategy`, `DHIS2Strategy`) |
| **Related**       | Global ALMANACH native project (`global-almanach` branch `feature/tricc-project`, `global.tricc/`, `tools/tricc_oo-yaml-alignment.patch`); `fix/20261012-yaml-edge-labels.md` |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

The Global ALMANACH child algorithm builds from its draw.io files with DrawioStrategy. The same
algorithm, saved as a native TRICC project (`tricc.yaml` + activity YAML), does not build with
YamlStrategy. It stops with "Stashed node list was unchanged: loop likely or unresolved
dependence" in the treatment pages. With stock `develop` it does not even get that far.

### Who is affected

Every native (DrawTRICC) project with link-in/link-out nodes, a goto followed by the calling
page's end, ordinary activity pages, unlinked non-calculate calculations, wait or bridge nodes,
a `null` argument in an expression, a plain `end` on more than one process page, a
not-available box, or a calculation that reads a `save` target before its question is asked.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| YamlStrategy builds what DrawioStrategy builds from the same nodes and edges | Several node types are skipped, and goto expansion links the caller's next node into the callee |
| A `null` argument exports as "no value" | The export stops with `NotImplementedError` |
| Two pages that may each stop the form both stop it | The earlier page waits for the later one and the build stalls |
| A not-available box is shown only while its question is empty | It is always shown, and the question stays required |
| A calculation reading a saved value waits for the question that saves it | The build stops: "Reference not found in codesystems" |

### How to reproduce

Build `global.tricc` (global-almanach `feature/tricc-project`, regenerate with
`node tools/global-to-tricc.mjs . global.tricc`) with `tricc -o out`. Compare `build_child.py`
(DrawioStrategy) on `main`, which succeeds. Each point below also has a small fixture,
`tests/data/yaml/yaml_parity_*.yaml`.

### Out of scope

- The `continue_with` node type (skipped by the reader; the after-test start uses `tricc.yaml`
  `start: on: follow_up` for now).
- `DrugDosage` in FHIR / FHIRPath (`NotImplementedError("DRUG_DOSAGE is not supported yet")`)
  and in plain XLSForm (CHT only): a missing feature, not part of this fix.
- Content issues of the Global project (see Part II §6).
- Re-baselining the output regression suite (`tests/regression/expected`): it is already out of
  date on `develop` (84 cases differ); see Part II §5.

---

## Part II — Fix approach

### 1. Root cause

1. **`link_in` / `link_out` are not in `NODE_TYPE_MAP` / `YAML_TYPE_TO_TRICC_TYPE`**
   (`strategies/input/yaml.py`). `_create_node` returns `None` and the node is skipped
   ("Skipping unknown or unsupported node type"). In `treatment-3`, "Is Ceftriaxone available?"
   is reached only through link-in `is_ceftriaxone` from nine link-outs (matched by
   `reference`), so it never exists and nine decisions wait forever.
2. **Edges are wired at load** (`_build_activity` → `_wire_prev_next`). When a goto is expanded
   later, `replace_node` (`visitors/tricc.py`) moves its links with
   `set_prev_next_node(new, next_node, old)`, whose default activity is `new` (the called
   instance), so the caller's next node (often its end) is added to the callee and both wait on
   each other: 9 such links in the Global build, 0 with DrawioStrategy, which expands a goto
   before linking its page (`DrawioStrategy.linking_nodes`). Pages reached through a goto are
   rebuilt by `make_instance` (links cleared), so it bites on pages walked directly: start and
   process pages.
   A second defect showed once the pre-wiring was gone: `replace_node` tests `old in page.nodes`
   on a dict keyed by id; a node never equals a string, so the expanded goto stayed in the page.
   With pre-wiring it was removed by a side path (`set_next_node` with `replaced_node`).
3. **Any page becomes a start page** (`_assign_start_page`): `YamlActivity.process` defaults to
   `main`, so the first activity page loaded became `start_pages["main"]`, which also stops
   `execute_linked_process` from building the process flow; activity pages with another
   `process` joined that process's start pages. Draw.io makes a start page only of a `start`
   root (`xml_to_tricc.assign_activity_process`).
4. **Only `TriccNodeCalculate` is collected as dangling** (`_collect_dangling_calculates`);
   draw.io collects every `TriccNodeCalculateBase` (proposed diagnoses, populate, rhombus...)
   (`manage_dangling_calculate`). Proposed diagnoses with no edge into them were never walked.
5. **`wait` and `bridge` are skipped** on load, which cut the respiratory-rate page.
6. **A CQL `null` argument crashes the export.** `DrugDosage('diazepam', "age_in_months",
   null)` parses to a `None` operand. No `get_tricc_operation_operand` (XLSForm, FHIR CQL and
   FHIRPath, HTML, OpenMRS, DHIS2) has a case for it; all raise `NotImplementedError`.
7. **End versions are joined across pages.** Every plain `end` exports as `tricc_end_`, and
   `get_version_inheritance` links each earlier version to the new one with
   `set_prev_next_node(pv, node)`, which adds the new node to the earlier version's page. So the
   tests page's end became an end of the registration and follow-up pages, which then waited
   for the tests. Draw.io drawings used `process: pause`, which is excluded from the merge
   (`set_last_version_false`), so they never hit it. `set_prev_next_node` also did not pass an
   explicit `activity` on to `set_prev_node` / `set_next_node`.

Found while building the Global project (acceptance):

8. **A not-available node gets no parent.** Draw.io sets `parent` to the source of the first
   edge into it (`xml_to_tricc.get_activity_details`); the walk then shows the box only while
   that question is empty (relevance, required, constraint). The YAML reader never set it:
   "not available node ... does't have a single parent", the box was always shown.
9. **A `save` target read before its question fails.** `process_reference` waits on a name not
   processed yet only when a project CodeSystem lists it, and exits otherwise. Draw.io adds
   every `save` target to the code systems (`get_activity_details`); a native project's
   terminology lists node names, not the generated `save` targets. In `child_after_test` the
   unlinked `CHE.B27.G.DE04` of the diarrhoea page reads `CHE.B14S2.DE03`, the `save` of an eye
   question (walked later): "Reference not found in codesystems: CHE.B14S2.DE03". In the main
   form another unresolved reference happened to defer it first.
10. **An option label is looked up on a version without options.** `"q"[label]` (a rhombus
    labelled `[Difficulty breathing]` with reference `"CHE.B10S1.DE05"`) is translated on the
    last processed version of `q`. In an after-test form that is the hand-off populate node:
    "node Populate|CHE.B10S1.DE05 ... has no options" (CRITICAL). The reference then waited and
    resolved once the question was walked, so the form was right; only the log was wrong.

### 2. Fix

Rule: a YAML page gives the graph a draw.io page with the same nodes and edges gives.

1. and 5. `NODE_TYPE_MAP` and `YAML_TYPE_TO_TRICC_TYPE` list `link_in` (`TriccNodeLinkIn`: label,
   name), `link_out` (`TriccNodeLinkOut`: label, name, reference), `wait` (`TriccNodeWait`:
   label, name, expression, reference, relevance) and `bridge` (`TriccNodeBridge`: label,
   name). Their labels are not concept texts (`NO_CONCEPT_TEXT_TYPES`). A link out's
   `reference` is the name of a link in, not an expression: `_apply_expressions` skips it, as
   draw.io does (`get_nodes`).
2. `_build_activity` makes no prev / next links; the linking walk makes them from the edges, as
   for draw.io (`_wire_prev_next` is removed). `replace_node` removes the expanded node by id.
3. `_assign_start_page` keeps only pages with a `TriccNodeMainStart` root. When no page has one
   (fixtures made of activity pages only), `finalize` makes the first non-block page the main
   start page (`_default_start_page`), as the old rule did for them.
4. `_collect_dangling_calculates` collects every `TriccNodeCalculateBase` with no edge into it,
   except the root (YAML keeps the root in `activity.nodes`; draw.io does not).
6. Every operand renderer handles `None` first: XLSForm `''`, DHIS2 `''` (program rule
   expressions have no null), CQL `null`, FHIRPath `{}`, HTML / OpenMRS (JavaScript) `null`.
7. `get_version_inheritance` links a version in the page of the new version
   (`activity=node.activity`), and `set_prev_next_node` passes its `activity` on to
   `set_prev_node` / `set_next_node` (unchanged when none is given).
8. `_build_activity` sets each `TriccNodeSelectNotAvailable`'s `parent` to the source of the
   first edge into it (`_assign_not_available_parents`), as draw.io; none: a warning.
9. `_register_save_concepts`: a `save` target that no project CodeSystem holds is added to the
   calculate dictionary (`calculate_code_system_key`, as `register_param_concepts`), with the
   question's data and concept type. Only when the project has CodeSystems: without any, an
   unknown name already waits.
10. `process_reference` translates an option label on the last processed version that has
    options (`_last_version_with_options`); with none yet it waits, without a log.

### 3. Code checklist

- [x] `strategies/input/yaml.py`: node types, `NO_CONCEPT_TEXT_TYPES`, no pre-wiring,
  start pages, dangling calculates, link out expressions, not-available parents, `save`
  concepts
- [x] `visitors/tricc.py`: `get_version_inheritance`, `set_prev_next_node`, `replace_node`,
  option labels in `process_reference`
- [x] `strategies/output/{xls_form,fhir_form,html_form,openmrs_form,dhis2_form}.py`: `None`
  operand
- [x] fixtures and `tests/test_yaml_reader_parity.py`
- [x] docs: `docs/cli-and-inputs.md` (YAML input), `docs/testing/transformation-test-coverage.md`

### 4. Tests

`tests/test_yaml_reader_parity.py`, one fixture per point (all 25 tests fail on `develop`):

| Point | Fixture | Checks |
| ----- | ------- | ------ |
| 1 | `yaml_parity_link_in_out.yaml` | link in / out read; the question after the link in is in the form, shown from both link outs |
| 2 | `yaml_parity_goto_then_end.yaml` | the start page's end stays in the start page; no expanded goto left in a page |
| 3 | `yaml_parity_activity_page.yaml` | the activity page (listed first) is not a start page; both pages are in the form, in order |
| 4 | `yaml_parity_unlinked_calculates.yaml` | the unlinked proposed diagnosis and populate are start points; the diagnosis is in the form |
| 5 | `yaml_parity_wait_bridge.yaml` | wait and bridge read; the questions after them are in the form |
| 6 | `yaml_parity_null_operand.yaml` | CHT `cht:extension-lib('drugs.js','diazepam',${age_in_months},'')`; `Coalesce(…, null)` in XLSForm, CHT, FHIR, OpenSRP; `None` in DHIS2, HTML, OpenMRS |
| 7 | `yaml_parity_end_versions.yaml` | the later end is not in the earlier page; the form builds, the later end ORs the earlier one |
| 8 | `not_available_titled.yaml` (existing) | the parent is the weight question; the box is shown and allowed only while the weight is empty |
| 9 | `projects/yaml_parity_save/` | the `save` target is a concept; a calculate on an earlier page reading it builds |
| 10 | `yaml_parity_option_label_prefilled.yaml` | no "has no options"; the decision reads the option code from the question |

### 5. Acceptance criteria

- The fixtures build; `pytest tests/` green; no new flake8 finding.
- Output regression suite (`TRICC_REGRESSION=1`): no change other than draw.io parity. The
  suite already fails on `develop` (84 of 136 cases, stale baselines and fixtures without
  one). This fix changes 6 more, each towards the draw.io result:
  `fever_encounter_populate` XLSForm / CHT (stalled on point 7, builds now);
  `not_available_titled` and `not_available_legacy` XLSForm / CHT (point 8: the box is shown
  only while its question is empty; `titled` also loses a redundant `${weight_na} != ''` term
  in the end, as draw.io links only the options of a not-available box). Baselines not
  regenerated here.
- The Global project builds from `global.tricc` (Part II §6).

### 6. Global ALMANACH build

`global.tricc` from the snapshot of `feature/tricc-project` (diazepam already rewritten to
`null` weight), built with `tricc -o out` (XLSFormCHTStrategy), 2026-11-23:

| Step | Result |
| ---- | ------ |
| Points 1-7 (the alignment patch, done properly) | child and young-infant forms build; stops in `child_after_test` on point 9 (exit 1) |
| + points 8-10 | **exit 0**: `imci_icrc_global_child`, `_yi`, `_child_after_test`, `_yi_after_test` (`.xlsx`) and both after-test task files (`.js`), about 3 min |

- The child form has every input question of the draw.io-built L3 form except
  `ask_pause_test` (removed by the restructure), as the project README expects.
- The second `CHE.B27.G.DE04` on the tests page does not block: both versions export and the
  later one inherits the earlier one (`CHE_B27_G_DE04_Vv_1`, `CHE_B27_G_DE04`), as intended.
- The diazepam dose exports as `cht:extension-lib('drugs.js','diazepam',${age_in_months},'')`.

Left for the project (not tricc_oo):

- The not-available box `CHE.B24.G.DE02` (respiratory rate, "Unable to perform respiratory
  rate at this time?") has no option, in the drawing as in `global.tricc`. Since
  `feature/20260902-not-available-title-options.md` no option is invented, so the CHT
  validation reports "List name not in choices sheet: CHE.B24.G.DE02" in all four forms (the
  files are still written). Give the box one option.
- `continue_with` nodes of the "Order test" block are skipped (out of scope, see Part I).

---

## Open questions

None.

## Decisions

- 2026-11-23: approved in conversation; the second `CHE.B27.G.DE04` on the tests page is
  intended (version inheritance ORs the pre-test and tests-page versions), not a drawing bug.
- 2026-11-23: point 7 (end versions joined across pages) added to the scope.
