# CHT labels keep text colours

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Approved (2026-12-18, in conversation) |
| **Branch target** | `feature/cht-label-colour` → `develop` |
| **Scope**         | `XLSFormCHTStrategy` (and `XLSFormCHTHFStrategy`), `serializers/xls_form.py`, `serializers/xls_form_translations.py`, `tricc_oo/text/render.py` |
| **Related**       | `feature/20261120-prosemirror-display-text.md` (the display text document; its Markdown drops colour). tricc-frontend#168 *Icons in display texts* (its CHT icon output builds on this: inline HTML in CHT labels). tricc_platform#17 *MCP: read and write formatted concept texts* (writes coloured texts the assistant cleans up from old HTML). |

---

## Part I — Business description

### The problem

Authors colour parts of a message, often a warning in red or advice in green. CHT shows
coloured text in form labels, but the export writes Markdown, which has no colour, so the
colour is lost and every warning looks like ordinary text.

### What changes for an author

- In a CHT form, a coloured part of a label, a note or a help text keeps its colour, in every
  language with a formatted text.
- ODK, CDSS and the other exports are unchanged: colour is still dropped there.

### Out of scope

- Hints: the export strips HTML from hints for every target; unchanged.
- A help that starts with a `[title]`: unchanged (no colour).
- Underline, font size, headings.

---

## Part II — Technical specification

### 1. Design

- `tricc_oo/text/render.py`: `inline_markdown(..., colour=False)` and
  `to_markdown(..., colour=False)`. With `colour`, a `textStyle` colour is a mark
  `color:<value>` opened outside bold and italic and written as
  `<span style="color: <value>">…</span>`; spaces at the edge of a run go outside the span, as for
  the Markdown markers. Without `colour`, output is byte-identical.
- `visitors/text_injection.py`: `serialize_injection_for_js_text(value, callback, colour=False)`.
- `XLSFormCHTStrategy.display_text_colour = True`; `serializers/xls_form.py`
  `display_colour(strategy)` reads it and passes it to every display-column serialization
  (`get_xfrom_trad`, `get_attr_if_exists`, `extract_help_title` via `inject_more_info`).
- `serializers/xls_form_translations.py`: with colour, a `display` / `help` designation that
  has a `designation-doc` is rendered from its document.

Example: `<span style="color:red"><b>Danger ${x}</b></span>` →
`<span style="color: red">**Danger ${x}**</span>` (CHT), `**Danger ${x}**` (ODK).

### 2. Validation and errors

None new: colours are already checked when the document is read (`is_color`).

### 3. Tests

`tests/test_cht_label_colour.py`: colour around text and a reference, bold inside colour,
colour inside bold, spaces outside the span, two colours, ODK unchanged, the CHT flag, a note
label per strategy, help with and without a title, translations with and without colour.

### 4. Phases

1. All of the above (one PR).

---

## Open questions

None.
