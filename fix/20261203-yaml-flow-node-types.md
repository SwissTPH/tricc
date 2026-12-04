# YamlStrategy drops the flow nodes wait, bridge, link_in, link_out and continue_with (create_task)

| Field             | Value                                                                 |
| ----------------- | --------------------------------------------------------------------- |
| **Status**        | Implemented (approved 2026-12-03, in conversation)                    |
| **Branch target** | `fix/yaml-flow-node-types` → `develop` (on `fix/yaml-called-activity-not-main`) |
| **Scope**         | `strategies/input/yaml.py` (`NODE_TYPE_MAP`, `_create_node`, `_apply_expressions`, `_build_activity`) |
| **Related**       | `fix/20261203-yaml-called-activity-not-main.md`; SwissTPH/tricc-frontend#105 (RFC: link pairing, wait on an activity, `create_task`, formerly `continue_with`); tricc-frontend `feature/20261008-authoring-continuation.md` ("`YamlStrategy` still skips `continue_with` and `bridge`") |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

`Skipping unknown or unsupported node type: wait` (and `bridge`, `link_in`, `link_out`,
`continue_with`) in the log, and the build stops with "Stashed node list was unchanged". In the
Global ALMANACH `child` form the respiratory-rate activity never ends: its only way to its
`activity_end` goes through a `wait`, so the cough activity and every diagnosis reading the cough
answers wait for ever.

### Who is affected

Every YAML project (the editor's format) using one of these node types; every output.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| The five types read as draw.io reads them; an unknown type stops the build, naming it | The node and its edges are dropped with a log line; what follows is unreachable |

### How to reproduce

1. `tests/data/yaml/flow_node_types.yaml`: a question reached only through each of them.

### Out of scope

- What `create_task` should build (a task for another intervention): RFC #105.
- The editor's link pairing (by name) and wait on an activity: the frontend RFC.

---

## Part II — Fix approach

### 1. Root cause

`NODE_TYPE_MAP` has no entry for the five types; `_create_node` returns None and
`_build_activity` skips the node. The draw.io map (`drawio_type_map.py`) has `wait`, `bridge`,
`link_in` and `link_out`.

### 2. Fix

- `wait` → `TriccNodeWait` (label, name, reference, relevance): its reference is parsed as for
  draw.io (`load_expressions`).
- `bridge` → `TriccNodeBridge`; `link_in` → `TriccNodeLinkIn`; `link_out` → `TriccNodeLinkOut`,
  whose `reference` is the name of the link in (not an expression: `_apply_expressions` skips the
  three). The draw.io linking (`walkthrough_link_out_node`) jumps from the link out to the link in.
- `create_task` → a `TriccNodeBridge` (a merge point) with `W_CREATE_TASK`: no task is built
  from it yet (RFC #105); the follow-up comes from the intervention start. `continue_with`, its
  former name, is read as `create_task` with `W_CONTINUE_WITH_DEPRECATED`.
- No concept texts are looked up for the five types.
- An unknown type, or a node that cannot be built, is `E_YAML_NODE_TYPE` (activity and node id)
  instead of a skipped node.

### 3. Code checklist

- [x] `NODE_TYPE_MAP` entries, `NO_EXPRESSION_MODELS`, `NO_CONCEPT_TEXT_TYPES`.
- [x] `NODE_TYPE_ALIASES` (`continue_with` → `create_task`); `W_CREATE_TASK` and
  `W_CONTINUE_WITH_DEPRECATED` in `_create_node`.
- [x] `E_YAML_NODE_TYPE` in `_build_activity` (both node loops).

### 4. Tests

`tests/test_yaml_flow_node_types.py`: the nodes after each flow node are in the form;
`continue_with` is read as `create_task` with the deprecation warning; an unknown type raises
`E_YAML_NODE_TYPE`. They fail before the fix.

### 5. Acceptance criteria

- The fixture builds with every question; Global no longer logs a skipped node type.

---

## Open questions

None for this fix; the editor contract is the frontend RFC.
