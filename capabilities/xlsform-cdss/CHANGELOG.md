# @tricc/capabilities-xlsform-cdss changelog

## 1.4.0 (2026-12-28)

- `retrieval_contexts` adds `facility`, inherited from `XLSFormStrategy` (feature/20261227-odk-facility-questions.md): the CDSS form asks each facility retrieval as a question at the start, as XLSForm does.

## 1.3.0 (2026-12-26)

- Generated from `XLSFormCDSSStrategy`'s `capabilities` declaration (feature/20261226-statements-from-code.md, SwissTPH/tricc#210) by `scripts/gen-capabilities.py`, with its `package.json`; CI fails when it is not up to date.
- **Flattened:** the statement now lists everything (`contexts`, `operators`, `functions`, `retrieval_contexts`, `populate_contexts`, `data_types`, `features`) instead of `add` / `remove` against its parent; `extends` only says where it comes from. The lists are what the 1.x statement resolved to through `extends`: nothing is added or removed. A reader that still applies `add` / `remove` for a published statement must read this one as it is.
- `description_key` (`output.cdss.description`): the translation key of `description` (English in `@tricc/lang` 1.6.0 `texts/en.json`); the names in `retrieval_contexts`, `populate_contexts` and `features` are keys too (`capability.context.<name>`, `capability.feature.<name>`).

## 1.2.0 (2026-12-26)

- `function_docs` (feature/20261226-function-registry.md, SwissTPH/tricc#209): how XLSFormCDSSStrategy computes `AgeInDays` / `AgeInMonths` / `AgeInYears` (from the question `birthday`), by translation key (English in `@tricc/lang` 1.5.0 `texts/en.json`). `add` / `remove` are now generated from the strategy, unchanged.

## 1.1.0 (2026-12-17)

- `options` (feature/20261217-output-options.md, SwissTPH/tricc#197): key `cdss`, the tricc.yaml `outputs.cdss` block XLSFormCDSSStrategy reads; no option of its own. The common `interventions` option comes from `@tricc/lang` `$defs.output_options`.

## 1.0.0 (2026-11-25)

- First statement: what XLSFormCDSSStrategy writes in tricc_oo at the time of feature/20261125-output-capabilities.md.
