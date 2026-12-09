# A choice block parameter inside a quoted literal is substituted with its own quotes

| Field             | Value                                                                         |
| ----------------- | ----------------------------------------------------------------------------- |
| **Status**        | Implemented (approved 2026-12-09, in conversation)                            |
| **Branch target** | `fix/179-block-param-quoted-literal` → `develop`                              |
| **Scope**         | `models` (`params.substitute`), `YamlStrategy`, `DrawioStrategy` (block parameters) |
| **Related**       | `feature/20261111-block-params-and-start-node.md` §4, `feature/20261208-create-task-fhir.md` |
| **Issue**         | #179                                                                          |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Issue analysis

### Symptoms

On `develop` (`48776cb`), the native project `global.tricc` (global-almanach #135) does not build:

```
E_CREATE_TASK_RELEVANCE: …: relevance is not valid CQL: ''child_after_test'' = 'child_after_test'
```

`blocks/order-test.block.yaml` declares a `choice` parameter, `after_test` (options
`child_after_test`, `yi_after_test`). Its `continue_with` nodes use:

```yaml
relevance: "'{{after_test}}' = 'child_after_test'"
```

`tricc.yaml` passes `args: { after_test: child_after_test }`. In an expression field a `choice`
value already becomes a quoted text, so the relevance becomes `''child_after_test'' = …` and does
not parse. The error names the relevance, not the placeholder, so the author does not see why.

### Who is affected

Every project (YAML or draw.io) whose page puts a `string` or `choice` parameter inside quotes in
an expression field. The project cannot be built with any output strategy.

### Expected vs actual

The block-parameter spec (feature/20261111-block-params-and-start-node.md §4, and
`docs/tricc-elements.md` "Placeholders") says a `string` / `choice` placeholder in an expression
field renders as a quoted, escaped literal: `{{site}} = 'x'` gives `'axillary' = 'x'`.
`'{{p}}'` is therefore an authoring error, and the tool must say so.

| Expected | Actual |
| -------- | ------ |
| The import stops with `E_PARAM_PLACEHOLDER`, naming the page, the node, the field and the parameter, and saying to write `{{after_test}}` without the quotes. With `{{after_test}} = 'child_after_test'`, the relevance is `'child_after_test' = 'child_after_test'`, statically true. | `''child_after_test'' = 'child_after_test'`, then `E_CREATE_TASK_RELEVANCE` |

### How to reproduce

`tests/data/projects/block_param_quoted_literal/`: one activity calling one block with a
`choice` argument; the block's `continue_with` has relevance `'{{after}}' = 'recheck'`.

### Out of scope

- Mixed branch types (#177 / #178).
- Placeholders in the `condition` of a `continue_with` / `create_task`: not a rendered field
  today (they stop with `E_PARAM_PLACEHOLDER: placeholders are not allowed`), see Open questions.

---

## Part II — Fix approach

### 1. Root cause

`tricc_oo/models/params.py`, `render_value` follows §4: in `EXPRESSION` context a `string` /
`choice` value is `quoted_literal(text)`, a `concept` value `"code"`, a dynamic value (an
expression argument) `"arg_…"`. `substitute` replaces every placeholder with that text, without
looking at what surrounds it, so a placeholder written inside `'…'` or `"…"` gives doubled quotes.
The text then fails later, when it is parsed (`E_CREATE_TASK_RELEVANCE` for a create task, a CQL
grammar error elsewhere), or, for a concept inside `'…'`, parses into a wrong text.

### 2. Fix

The substitution is right (spec §4); the tool reports the authoring error at the placeholder.

**Rule.** In an expression field, a placeholder without `|raw` whose rendering is quoted (a
`string`, `choice` or `concept` parameter, or any dynamic value) must not be inside a quoted
literal or quoted name (`'…'` or `"…"`, CQL escapes `\'` / `\"` honoured). Such a placeholder is
`E_PARAM_PLACEHOLDER`:

```
E_PARAM_PLACEHOLDER: order-test node continue-child_after_test.relevance: '{{after_test}}' is
inside quotes, but a choice parameter already gives a quoted literal ('child_after_test'): write
{{after_test}} without the quotes (or {{after_test|raw}} to build a name)
```

Unchanged: `{{p|raw}}` inside quotes (`"temp_{{site|raw}}"`, the documented way to build a name),
a `number` / `boolean` placeholder inside quotes (`'{{n}}'` is a valid text), and every text
field. The check is in `substitute`, so YAML (`_render_field`, edge values) and draw.io
(`drawio_params`) projects get it alike, before any expression is parsed.

### 3. Code checklist

- [x] `models/params.py`: `quoted_spans()` (the quoted parts of an expression text),
      `QUOTED_RENDERING` types; `substitute` raises `E_PARAM_PLACEHOLDER` for a quoted-rendering
      placeholder inside quotes in `EXPRESSION` context.
- [x] `docs/tricc-elements.md` "Placeholders": write `{{p}}`, not `'{{p}}'`.
- [x] `CHANGELOG.md`.

### 4. Tests

- `tests/test_block_params.py::TestPlaceholders`: `'{{site}}' = 'x'` and `"temp_{{site}}"` raise
  `E_PARAM_PLACEHOLDER` (message names the parameter and the fix); a concept and a dynamic value
  inside quotes too; `"temp_{{site|raw}}"`, `'{{threshold}}'` and an escaped quote before the
  placeholder (`'it\'s' = {{site}}`) do not.
- `tests/test_block_params.py::TestQuotedLiteralProject`: the fixture
  `tests/data/projects/block_param_quoted_literal/` fails to load with `E_PARAM_PLACEHOLDER`
  naming `after`; with `{{after}} = 'recheck'` it loads, and the task calculate's relevance is
  folded (statically true).

Before the fix, the fixture fails with `E_CREATE_TASK_RELEVANCE` and the unit cases do not raise.

### 5. Acceptance criteria

- The tests above pass; the full suite stays green; flake8 clean on the changed lines.
- `global.tricc` (unchanged) stops at import with `E_PARAM_PLACEHOLDER` naming
  `order-test`, `continue-child_after_test` and `{{after_test}}`. With the relevance written
  `{{after_test}} = '…'`, it gets past the create-task relevance.

---

## Open questions

1. `condition`, `delay` and `intervention` of a `continue_with` / `create_task` are not rendered
   fields, so a placeholder there is `E_PARAM_PLACEHOLDER: placeholders are not allowed`.
   Recommendation: add `condition` to `EXPRESSION_FIELDS` when a project needs it (a separate fix).

---

## Decisions

- 2026-12-09: `'{{p}}'` is an authoring error reported at import, not a case the substitution
  accepts: the spec renders `string` / `choice` as a quoted literal, and `'{{p}}'` would make
  `{{p}}` mean two things. (in conversation, from the issue's Part II question)
