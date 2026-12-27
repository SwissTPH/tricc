# @tricc/capabilities-xlsform changelog

## 1.2.0 (2026-12-27)

- `retrieval_contexts` adds `facility` (feature/20261227-odk-facility-questions.md): XLSFormStrategy asks each facility retrieval as a question at the start of the form, with the answers of the select that records the concept in the project.

## 1.1.0 (2026-12-17)

- `options` (feature/20261217-output-options.md, SwissTPH/tricc#197): key `xlsform`, the tricc.yaml `outputs.xlsform` block XLSFormStrategy reads; no option of its own. The common `interventions` option comes from `@tricc/lang` `$defs.output_options`.

## 1.0.0 (2026-11-25)

- First statement: what XLSFormStrategy writes in tricc_oo at the time of feature/20261125-output-capabilities.md.
