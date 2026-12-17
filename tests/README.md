# tricc tests

`python -m pytest tests/` runs the tricc_oo test suite (see `AGENTS.md`).

## `@tricc/test-data`

`package.json` here makes a few files of this folder the npm package `@tricc/test-data`,
the test data tricc-frontend shares with tricc_oo. The files stay where the Python tests read
them; the package's `files` list picks them, so nothing is copied. tricc-frontend installs the
package as a `devDependency` at an exact version and reads the files from `node_modules`.

| Path in the package                       | What                                                              |
| ----------------------------------------- | ----------------------------------------------------------------- |
| `data/projects/calculate_functions/`      | project with calculate functions (`tricc.yaml`, activities, tables, terminology, libraries) |
| `data/projects/capabilities/`             | project with pinned capability statements (`capabilities/@tricc/…`) |
| `data/retrieval_cql_vectors.json`         | retrieval CQL vectors (`retrieval_library_body`)                  |
| `data/output_options_vectors.json`        | output options vectors (`check_output_options`; `ajv` in DrawTRICC) |
| `data/decision_tables/tables.json`        | decision-table vectors                                            |
| `data/decision_tables/units.json`         | UCUM unit vectors                                                 |
| `data/decision_tables/drugs.cjs`          | SwissTPH/global-almanach `L4/drugs.js` at `51f2505`, the decision-table dose fixture |
| `text/fixtures/*.json`                    | display-text fixtures                                             |

From Node:

```js
import { createRequire } from 'node:module'
const require = createRequire(import.meta.url)
const vectors = require('@tricc/test-data/data/retrieval_cql_vectors.json')
const project = require.resolve('@tricc/test-data/package.json').replace(/package\.json$/, 'data/projects/calculate_functions/')
```

Licence: MPL-2.0. Publishing: `.github/workflows/publish-capabilities.yml`, from `develop`, when
`version` is not on npm yet. Bump `version` and `CHANGELOG.md` with any change to a shipped file.
