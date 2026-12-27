# @tricc/capabilities-html changelog

## 1.2.0 (2026-12-26)

- Generated from `HTMLStrategy`'s `capabilities` declaration (feature/20261226-statements-from-code.md, SwissTPH/tricc#210) by `scripts/gen-capabilities.py`, with its `package.json`; CI fails when it is not up to date.
- `description_key` (`output.html.description`): the translation key of `description` (English in `@tricc/lang` 1.6.0 `texts/en.json`); the names in `retrieval_contexts`, `populate_contexts` and `features` are keys too (`capability.context.<name>`, `capability.feature.<name>`).

## 1.1.0 (2026-12-17)

- `options` (feature/20261217-output-options.md, SwissTPH/tricc#197): key `html`, the tricc.yaml `outputs.html` block HTMLStrategy reads; no option of its own. The common `interventions` option comes from `@tricc/lang` `$defs.output_options`.

## 1.0.0 (2026-11-25)

- First statement: what HTMLStrategy writes in tricc_oo at the time of feature/20261125-output-capabilities.md.
