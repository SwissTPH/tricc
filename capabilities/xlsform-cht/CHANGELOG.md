# @tricc/capabilities-xlsform-cht changelog

## 1.2.0 (2026-12-26)

- `function_docs` (feature/20261226-function-registry.md, SwissTPH/tricc#209): how XLSFormCHTStrategy computes `AgeInDays` / `AgeInMonths` / `AgeInYears` (from the contact's date of birth, `inputs/contact/date_of_birth`), by translation key (English in `@tricc/lang` 1.5.0 `texts/en.json`). `add` / `remove` are now generated from the strategy, unchanged.

## 1.1.0 (2026-12-17)

- `options` (feature/20261217-output-options.md, SwissTPH/tricc#197): key `cht`, the tricc.yaml `outputs.cht` block XLSFormCHTStrategy reads; no option of its own. The common `interventions` option comes from `@tricc/lang` `$defs.output_options`.

## 1.0.0 (2026-11-25)

- First statement: what XLSFormCHTStrategy writes in tricc_oo at the time of feature/20261125-output-capabilities.md.
