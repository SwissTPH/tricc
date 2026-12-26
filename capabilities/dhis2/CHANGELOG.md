# @tricc/capabilities-dhis2 changelog

## 1.2.0 (2026-12-26)

- `function_docs` (feature/20261226-function-registry.md, SwissTPH/tricc#209): how DHIS2Strategy writes `DateTimeToDecimal` (`d2:daysBetween`, whole days), by translation key (English in `@tricc/lang` 1.5.0 `texts/en.json`). The statement's `operators` and `functions` are now generated from the strategy (`@implements`, `scripts/gen-capabilities.py`), unchanged.

## 1.1.0 (2026-12-17)

- `options` (feature/20261217-output-options.md, SwissTPH/tricc#197): key `dhis2`, the tricc.yaml `outputs.dhis2` block DHIS2Strategy reads; no option of its own. The common `interventions` option comes from `@tricc/lang` `$defs.output_options`.

## 1.0.0 (2026-11-25)

- First statement: what DHIS2Strategy writes in tricc_oo at the time of feature/20261125-output-capabilities.md.
