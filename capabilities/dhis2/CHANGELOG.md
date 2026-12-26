# @tricc/capabilities-dhis2 changelog

## 1.3.0 (2026-12-26)

- Generated from `DHIS2Strategy`'s `capabilities` declaration (feature/20261226-statements-from-code.md, SwissTPH/tricc#210) by `scripts/gen-capabilities.py`, with its `package.json`; CI fails when it is not up to date.
- `description_key` (`output.dhis2.description`): the translation key of `description` (English in `@tricc/lang` 1.6.0 `texts/en.json`); the names in `retrieval_contexts`, `populate_contexts` and `features` are keys too (`capability.context.<name>`, `capability.feature.<name>`).

## 1.2.0 (2026-12-26)

- `function_docs` (feature/20261226-function-registry.md, SwissTPH/tricc#209): how DHIS2Strategy writes `DateTimeToDecimal` (`d2:daysBetween`, whole days), by translation key (English in `@tricc/lang` 1.5.0 `texts/en.json`). The statement's `operators` and `functions` are now generated from the strategy (`@implements`, `scripts/gen-capabilities.py`), unchanged.

## 1.1.0 (2026-12-17)

- `options` (feature/20261217-output-options.md, SwissTPH/tricc#197): key `dhis2`, the tricc.yaml `outputs.dhis2` block DHIS2Strategy reads; no option of its own. The common `interventions` option comes from `@tricc/lang` `$defs.output_options`.

## 1.0.0 (2026-11-25)

- First statement: what DHIS2Strategy writes in tricc_oo at the time of feature/20261125-output-capabilities.md.
