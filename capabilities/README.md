# Output capability statements

One npm package per output strategy (feature/20261125-output-capabilities.md), each with its
own version, `CHANGELOG.md` and `statement.json`, checked by `statement.schema.json` (a copy
is part of `@tricc/lang`, in `tricc_oo/lang/`, which tricc_oo reads).

| Package                            | Strategy               | Extends                       | `options.key` |
| ---------------------------------- | ---------------------- | ----------------------------- | ------------- |
| `@tricc/capabilities-xlsform`      | `XLSFormStrategy`      |                               | `xlsform`     |
| `@tricc/capabilities-xlsform-cdss` | `XLSFormCDSSStrategy`  | `-xlsform`                    | `cdss`        |
| `@tricc/capabilities-xlsform-cht`  | `XLSFormCHTStrategy`   | `-xlsform-cdss`               | `cht`         |
| `@tricc/capabilities-xlsform-cht-hf` | `XLSFormCHTHFStrategy` | `-xlsform-cht`              | `cht_hf`      |
| `@tricc/capabilities-fhir`         | `FHIRStrategy`         |                               | `fhir`        |
| `@tricc/capabilities-opensrp`      | `OpenSRPStrategy`      | `-fhir`                       | `opensrp` (`app_id`) |
| `@tricc/capabilities-html`         | `HTMLStrategy`         |                               | `html`        |
| `@tricc/capabilities-openmrs`      | `OpenMRSStrategy`      |                               | `openmrs`     |
| `@tricc/capabilities-dhis2`        | `DHIS2Strategy`        |                               | `dhis2`       |

`options` (feature/20261217-output-options.md) names the `tricc.yaml` `outputs.<key>` block the
strategy reads and gives its JSON Schema (`description` and `default` on each property). The
options every output has (`interventions`) live once in `statement.schema.json`
`$defs.output_options` and are merged in; a statement does not repeat them. A child's `options`
replace its parent's as a whole, so each output reads its own block.

`data_types` are declared, not probed. `HTMLStrategy` cannot be instantiated (abstract
`validate`); its statement describes its writer all the same.

A statement names `TriccOperator` operators with the contexts where the output writes them
(`form`; FHIR: `inline` = FHIRPath, `library` = CQL), catalogue functions
(`tricc_oo/lang/functions.json`), retrieval and prefill contexts, data types, features and
limits.

**Do not edit the statements or their `package.json`: they are generated** from the strategy classes
by `scripts/gen-capabilities.py` (feature/20261226-statements-from-code.md), **flattened**: each lists
everything, after its parent's declaration. `extends` only says where it comes from (and
`package.json` depends on the parent with the same range); no reader needs the parent to read it.

- What a strategy supports is a class attribute, `capabilities = Capabilities(key=…, description=…,
  retrieval_contexts=…, populate_contexts=…, data_types=…, features=…, limits=…, options=…)`
  (`tricc_oo/strategies/output/capabilities.py`); a subclass declares only what differs, with
  `add=CapabilityPart(…)` / `remove=CapabilityPart(…)`. `Feature` and `Context` own the names (the
  schema's enums are generated from them); a misspelt name fails at import.
- `options` is a pydantic model (`OutputOptions` or a subclass, e.g. `OpenSRPOptions`): its fields
  become `options.schema`, and the strategy reads its `tricc.yaml` block through the same model.
- `operators`, `functions` and `function_docs` come from the writers' `@implements(TriccOperator.X,
  context=…, doc=…)` (feature/20261226-function-registry.md): identical `doc` texts share the first
  output's key.
- Translation keys: `description_key` (`output.<key>.description`), a `description_key` on each option
  (`output.<key>.option.<path>`), and the context and feature names (`capability.context.<name>`,
  `capability.feature.<name>`); English texts in `@tricc/lang` `texts/en.json`.
- These files are the **published (exported) form** only: tricc_oo builds each strategy's statement from
  its code at run time (`converters.capabilities.declared_statement`) and reads nothing else from these
  files, nor from the copies it ships, but the version.
- The script also writes the copies tricc_oo ships (`tricc_oo/data/capabilities/`) and this folder's
  `statement.schema.json` (from `tricc_oo/lang/`); `--check` fails when a file is stale (CI
  `lang-drift`). The version is never generated: bump `version` in the statement (the script carries it
  into `package.json`) and add a `CHANGELOG.md` entry when its content changes; CI
  (`npm-packages`) generates first and checks the generated files.
- A plugin strategy **must** declare `capabilities` the same way (a registered output strategy without
  its own declaration logs `W_OUTPUT_NO_CAPABILITIES`: it has no statement, so `HasCapability()` cannot
  be folded for it) and writes its own statement:
  `python scripts/gen-capabilities.py --import my_plugin.strategies --root path/to/capabilities --no-builtin-copies`.
  The script fails on a plugin strategy without a declaration, and on a `statement.json` under `--root`
  that no declaration writes: hand-written statements are not generated.

A statement a project writes itself (`tricc.yaml` `capabilities:`) may still list only what it `add`s
and `remove`s against its `extends` parent; tricc_oo resolves it. A parent the project loads is used as
loaded (a version outside the range is `E_CAPABILITY_EXTENDS`); a parent it does not load is the
statement an output of this TRICC declares in code for that package (a version outside the range is
`W_CAPABILITY_EXTENDS`); any other parent is `E_CAPABILITY_EXTENDS`.

Publishing: `.github/workflows/publish-capabilities.yml` publishes every package whose version is
not on npmjs yet, parents first, on a push to `develop` that touches `capabilities/` (or by hand,
with a dry-run option). The same workflow publishes `@tricc/lang` (`tricc_oo/lang/`) and
`@tricc/test-data` (`tests/package.json`). On a pull request, `.github/workflows/npm-packages.yml`
(`scripts/check-npm-packages.mjs`) fails when a packed file changes without a version bump. It uses npm trusted publishing: no token, provenance added by npm. A new
package needs a first manual `npm publish --access public` by a `tricc` org member, then
`npm trust github <name> --repo SwissTPH/tricc --file publish-capabilities.yml --allow-publish`.
