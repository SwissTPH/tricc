# tricc-lang changelog

The version in `VERSION` covers the whole folder; it is bumped on any change to any file in it,
an upstream grammar update included. `package.json` carries the same version
(`tests/test_npm_packages.py` checks it); the package is published to npm as `@tricc/lang`.

## 1.1.0 (2026-12-04)

Changes since 1.0.0 as pinned by tricc-frontend (tricc `12ef4e00`); the first two were made
under `1.0.0` without a bump.

- `functions.json`: `Retrieve(code, window?, field?)` (`reads: history`, not foldable).
- `feel/cells.json`: 2 string-cell vectors with an escaped quote (`'it\'s'`,
  `'it\'s "x"'`).
- `statement.schema.json`: the capability statement JSON Schema joins the package (moved from
  `tricc_oo/data/capabilities/`; content unchanged), so one package serves the grammars, the
  catalogue and the schema the statements' `lang` range refers to.
- `package.json`: the folder is the npm package `@tricc/lang` (MPL-2.0, no dependencies).
- Grammars, `errors.json` and `meaning.json` unchanged.

## 1.0.0 (2026-11-25)

- CQL: upstream HL7 `cql.g4` / `fhirpath.g4` tag `v5.7.0`, untouched; TRICC profile
  `tricc_cql.g4` (entry `triccExpression`, `not in`, `{{placeholders}}`; no retrieve, query,
  union / intersect / except, indexer, member invocation, unit, plural precision).
- `errors.json`: named messages for the constructs outside the profile.
- `functions.json`: the function catalogue (operators, arguments, `reads`, `foldable`), including
  the decision-table calls `DMN`, `DMNFirst`, `DMNList`.
- `meaning.json`: the meaning rules both sides test (references, texts, expression arguments,
  `'text'` ↔ FEEL `"text"`).
- FEEL: upstream KIE `FEEL_1_1.g4` release `10.2.0`, untouched; `tricc_feel.g4` (lexer, with
  `TriccText`), `TriccFeelParser.g4` (decision-table cells), `cells.json`.
