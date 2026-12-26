# tricc-lang: TRICC's expression languages

One folder, one version (`VERSION`), shared by tricc_oo (Python, reads this folder) and
tricc-frontend (TypeScript, installs the npm package `@tricc/lang` at an exact version).
Spec: `feature/20261125-expression-languages.md`.

Licence: MPL-2.0. The upstream grammars keep their Apache-2.0 notices (`cql/README.md`,
`feel/README.md`).

| Path            | What                                                              |
| --------------- | ----------------------------------------------------------------- |
| `cql/`          | upstream CQL / FHIRPath grammars and the TRICC profile            |
| `feel/`         | upstream FEEL lexer, the TRICC cell parser, `cells.json`          |
| `functions.json`| the function catalogue, generated from `functions.py` (`scripts/gen-lang.py`) |
| `texts/en.json` | English texts behind the `doc` translation keys (functions, outputs' `function_docs`) |
| `meaning.json`  | meaning rules (a test vector both sides run)                      |
| `errors.json`   | messages for constructs outside the profile; table messages (`messages`) |
| `tables.json`   | the decision tables built into TRICC (ids, inputs, outputs; no rows) |
| `statement.schema.json` | JSON Schema of the output capability statements (`@tricc/capabilities-*`) |

## npm

`package.json` makes the folder the package `@tricc/lang` (published by
`.github/workflows/publish-capabilities.yml` from `develop`). Every file is reachable by its
path, e.g. `@tricc/lang/functions.json`, `@tricc/lang/feel/cells.json`,
`@tricc/lang/cql/tricc_cql.g4`. `functions.json` and `texts/en.json` are generated
(`scripts/gen-lang.py`, from `functions.py` and the output strategies' `@implements` texts; CI fails
when they are stale). Bump `VERSION`, `package.json` and `CHANGELOG.md` together on any
change to a published file; CI fails a pull request that changes the package without a bump
(`scripts/check-npm-packages.mjs`).
