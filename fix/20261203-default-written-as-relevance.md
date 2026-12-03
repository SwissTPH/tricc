# process_reference writes a rewritten default into node.relevance

| Field             | Value                                                        |
| ----------------- | ------------------------------------------------------------ |
| **Status**        | Implemented (approved 2026-12-03, in conversation)           |
| **Issue**         | #148                                                         |
| **Branch target** | `fix/148-default-written-as-relevance` → `develop`           |
| **Scope**         | `tricc_oo/visitors/tricc.py` (`process_reference`)           |
| **Related**       | `fix/20261202-simplify-operations.md` ("Noticed, not changed") |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

A question with a default expression and a relevance loses its relevance at export: the
relevance column holds the default, and the default keeps its unresolved references.

### Who is affected

Every output strategy: `process_reference` runs at export for all of them.

### Expected vs actual

| Expected | Actual |
| -------- | ------ |
| `relevance` = `exists(age)`, `default` = `weight * weight`, references resolved | `relevance` = `weight * weight`, `default` unchanged |

### How to reproduce

1. A node with `relevance` and `default` both referencing other nodes, through
   `process_reference(node, …, replace_reference=True)`
   (`tests/test_process_reference_default.py`).

### Out of scope

- None.

---

## Part II — Fix approach

### 1. Root cause

`process_reference`, `default` branch: the rewritten expression is assigned to
`node.relevance` (a copy of the `relevance` branch above it).

### 2. Fix

Each attribute `process_reference` rewrites is written back to that attribute: the `default`
branch assigns `node.default`.

### 3. Code checklist

- [x] `node.default = simplify_expression(modified_expression)` in the `default` branch.

### 4. Tests

`tests/test_process_reference_default.py`: a node with both a relevance and a default; fails
before the fix (the relevance becomes the multiplication).

### 5. Acceptance criteria

- The relevance and the default of a node keep their own expressions, with resolved references.

---

## Open questions

None.
