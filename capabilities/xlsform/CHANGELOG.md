# @tricc/capabilities-xlsform changelog

## 1.2.1 (2026-12-28)

- Generated again from `XLSFormStrategy`'s `capabilities` declaration, which now lists `facility` (1.2.0 was written by hand when #213 merged after the statements moved to code): same lists, `retrieval_contexts` in the generator's order.

## 1.2.0 (2026-12-27)

- `retrieval_contexts` adds `facility` (feature/20261227-odk-facility-questions.md): XLSFormStrategy asks each facility retrieval as a question at the start of the form, with the answers of the select that records the concept in the project.
- Generated from `XLSFormStrategy`'s `capabilities` declaration (feature/20261226-statements-from-code.md, SwissTPH/tricc#210) by `scripts/gen-capabilities.py`, with its `package.json`; CI fails when it is not up to date.
- `description_key` (`output.xlsform.description`): the translation key of `description` (English in `@tricc/lang` 1.6.0 `texts/en.json`); the names in `retrieval_contexts`, `populate_contexts` and `features` are keys too (`capability.context.<name>`, `capability.feature.<name>`).

## 1.1.0 (2026-12-17)

- `options` (feature/20261217-output-options.md, SwissTPH/tricc#197): key `xlsform`, the tricc.yaml `outputs.xlsform` block XLSFormStrategy reads; no option of its own. The common `interventions` option comes from `@tricc/lang` `$defs.output_options`.

## 1.0.0 (2026-11-25)

- First statement: what XLSFormStrategy writes in tricc_oo at the time of feature/20261125-output-capabilities.md.
