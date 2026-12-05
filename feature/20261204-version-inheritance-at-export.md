# Version inheritance resolved when the expression is built

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented (approved 2026-12-04, in conversation; issue / PR to open) |
| **Branch target** | `feature/version-inheritance-at-export` → `develop` |
| **Scope**         | `visitors/tricc` (`get_version_inheritance`, `get_node_expressions`, `or_inherited_versions`), `models` (`TriccNodeBaseModel.inherited_versions`) |
| **Related**       | `feature/20261125-calculate-functions.md` (#101: a call does not inherit from an earlier call of the same function; here drawn versions stop being linked while walking). `fix/20261203-yaml-called-activity-not-main.md`, `fix/20261203-yaml-flow-node-types.md` (#151, #152: once the Global ALMANACH flow reaches its tests page, the build stopped on this). |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Business description

### The problem

An author can draw the same value on several pages: a referral that each examination page adds
its diagnoses to, a form end on several branches, a "needs test" flag set by each test. Each
drawing is a version. A later version keeps the earlier ones' value: the referral stays true once
any page has set it.

That link was made while the form was being built, page by page, and it attached the later
version to the earlier pages. A page then could not finish until a later page had been built,
and the later page was only built once the earlier one was finished. The build stopped with
"Stashed node list was unchanged". Whether it stopped depended on the order of the pages, not on
what the author drew.

The Global ALMANACH child and young-infant forms stopped this way: the registration and follow-up
segments both end the form on a branch, the tests page ends it too, and the tests page's end was
attached to the follow-up segment, so the registration step never finished.

### What changes for an author

- Nothing to draw differently. A value drawn on several pages keeps the earlier pages' value,
  as before.
- The order of pages no longer decides whether the form builds: a page waits only for what it
  reads itself.
- The written logic is the same: a later version is "reached here, or an earlier version is true".

### Out of scope

- Turning drawn calculates such as `che.referral` into functions (#101): an author's choice.
- Which version a reader sees (`get_last_version`), version numbers (`_Vv_`): unchanged.
- Calculates without incoming nodes (an expression of their own): their expression is still merged
  with the earlier versions when the node is walked (`merge_expressions`, `GET_INHERITED_VALUE`).
  That merge adds no edge and puts no node in another page, so it does not lock the walk.
- Repeat groups (`repeat`), history populates (`context: history`): unchanged.

---

## Part II — Technical specification

### 1. Design

**Before.** `load_calculate` (`visitors/tricc.py`) processed a node, numbered it
(`set_last_version_false`) and called `get_version_inheritance(node, all_prev_versions, …)`. For a
node with `prev_nodes` (a calculate drawn as the OR of its incoming nodes, e.g. `che.referral`,
and every `TriccNodeEnd`) it called `set_prev_next_node(pv, node)` for each earlier version.
`set_next_node` adds the target to the source's activity (`activity.nodes[target.id] = target`),
so the later version became a node of every earlier page. An output walk completes a page (and a
segment, and the generated wait on the segments of a process) when all its nodes are processed:
the earlier page waited for the later one.

**Now.**

1. `get_version_inheritance` records the earlier versions on the node
   (`TriccNodeBaseModel.inherited_versions`) instead of linking them. The version numbers and
   `last` are set as before.
2. `get_node_expressions`, which builds the expression of a node from its incoming nodes (the load
   walk for the relevance, `generate_calculate` in XLSForm and `FHIRStrategy` for the calculation),
   ORs the recorded versions into it: `or_inherited_versions(node, expression)` returns
   `expression OR ISTRUE(pv) …`. This is what the incoming edges gave before, without the edges.

The link is made where each output builds the expression, so no strategy needs a new pass.

### 2. Validation and errors

No new error. A version with an unresolved input still stalls the build, but only that version and
its readers.

### 3. Tests

- `tests/test_version_inheritance_order.py` on `tests/data/projects/version_inheritance_order/`:
  registration and follow-up segments that end the form on a branch, a tests page that ends it,
  `referral` drawn on two pages as the OR of a diagnosis. The form builds, every page is reached,
  the later `referral` reads `referral_Vv_1 >= 1 or dx_malaria >= 1`. Failed on `develop` with the
  Global stall (the tests end stashed, the registration wait on both segments).
- Full suite, compared with `develop`.
- Global ALMANACH `global.tricc`: the `child` (1562 rows) and `yi` (707 rows) forms build.

### 4. Phases

1. Ends and calculates with incoming nodes (this change).
2. If needed later: the same for calculates with an expression of their own (record, then merge
   when the expression is serialized).

---

## Decisions

- 2026-12-04: form ends keep inheriting from the earlier ends.
- 2026-12-04: version numbers stay as given during the walk; they do not imply an order for
  inheritance.
- 2026-12-04: no link while walking; the inheritance is resolved when the expression is built.

## Open questions

None.
