# CLI and Inputs

Local clinical projects should use the **`tricc` command** after installing
`tricc-oo`. `python tests/build.py` is the development harness (Google Drive,
launch.json debug matrix).

## Main flags

- `-i`, `--input`: required input (file, directory, or supported URL).
- `-o`: output directory.
- `-I`: input strategy class (default `DrawioStrategy`).
- `-O`: output strategy class. Overrides `tricc.yaml` `output_strategies` when passed.
  Default without a project file: `XLSFormCHTStrategy` (`tests/build.py`).
- `-T`: test strategy class (optional). Runs after the output strategy and adds test
  material without changing the deployable artifact. See [Test strategies](#test-strategies--t).
- `-d`: form id. Deprecated and unused; the form is named by `interventions[].name`
  (or, without interventions, by the main start's legacy `form_id`).
- `--app-id`: OpenSRP app id the package is tagged for (repeat it or comma-separate for
  several apps). Overrides `tricc.yaml` `outputs.opensrp.app_id`; see
  [OpenSRP export](./open-srp-export.md#target-app-id).
- `-l`: log level shortcut (`d`, `i`, `w`).
- `-D`: download directory.

## Project file (`tricc.yaml`)

If `-i` is a directory (or a file), TRICC looks for `tricc.yaml` / `tricc.yml` in that
folder. The file is optional. When present it names the project, pins the converter
version, lists output strategies, optional image pixel caps, and **interventions**
(each a glob of drawings). See `feature/20260907-project-config.md`.

Copy [docs/tricc.yaml.template](./tricc.yaml.template) **into the clinical project
folder** (Almanach, etc.) as `tricc.yaml`. That project is not part of this repo.

With `tricc-oo` installed, run from that folder (no `tests/build.py`):

```bash
tricc -o ./build
```

`-i` defaults to the current directory. `python tests/build.py` remains the
Google Drive / debug harness.

Example:

```yaml
title: Almanach Global
input_strategy: DrawioStrategy
output_strategies:
  - XLSFormStrategy
  - XLSFormCHTStrategy
parameters:
  tricc_version: "1.7.3"
  image_max_width: 1200
  image_max_height: 1200
interventions:
  - id: pediatrics
    name: pediatrics          # form name in every output; optional, defaults to id
    title: Pediatrics
    start:
      on: demand
      condition: "AgeInMonths() >= 2"
    description: IMCI for children from 2 months to 5 years
    activity:
      - common/*
      - child/*
```

- **CLI `-I` / `-O` win** when passed; `-O` replaces the YAML list (does not append).
- **`output_strategies`**: absent builds `XLSFormCHTStrategy`; an explicit empty list
  (`output_strategies: []`, nothing ticked in DrawTRICC) stops the build with `E_OUTPUT_NONE`
  unless `-O` is passed.
- **`outputs`**: settings per output, keyed by the `options.key` of the output's capability
  statement (`xlsform`, `cdss`, `cht`, `cht_hf`, `fhir`, `opensrp`, `html`, `dhis2`, `openmrs`).
  Every output has `interventions`, the interventions it builds (absent: all of them); OpenSRP
  also has `app_id`. With an active statement for the output, the block is checked at load
  (`E_OUTPUT_OPTIONS`); see [Expression languages](./expression-languages.md#output-options)
  and `feature/20261217-output-options.md`.

  ```yaml
  output_strategies: [XLSFormCHTStrategy, XLSFormCHTHFStrategy, OpenSRPStrategy]
  outputs:
    cht:
      interventions: [community]
    cht_hf:
      interventions: [facility]
    opensrp:
      app_id: [bkm, cdss]          # interventions absent: all of them
  ```
- **`parameters.tricc_version`** must equal the installed `tricc-oo` version, or the
  build fails. Omit the key to skip the check.
- **`terminology`** lists project CodeSystem files (FHIR JSON, globs relative to
  `tricc.yaml`). They are loaded before any activity into the project's CodeSystems
  (keyed by CodeSystem `name`, e.g. `demo` for `demo.fever` codes, `tricc` for
  unprefixed ones) and exported next to the forms; concepts found in activities are
  merged into them. A terminology concept keeps its own display: an activity label
  that differs is only logged at debug level (two draw.io labels that differ for the
  same code still warn).
- **Concept texts:** a CodeSystem concept carries its label in `display` and its
  translations / hint / help in `designation[]` (`{language, use, value}`). `use` is
  `{system: http://terminology.hl7.org/CodeSystem/designation-usage, code: display}`
  for labels and `{system: https://tricc.org/CodeSystem/designation-use, code: hint}`
  (or `code: help`) for hint / help. When a draw.io node has hint / help shapes, they
  are written as designations of its concept in the default language, unless the
  concept already has one for that language.
- **`parameters.languages`**: `{default: en, available: [en, fr]}` (a list or a single
  code also work; the first entry is then the default). Without it the default
  language is `en` and outputs are single-language, as before. With it:
  - XLSForm (and the CHT / CDSS variants) write every text column once per language
    (`label::en`, `label::fr`, `hint::fr`, `help::fr`, `constraint_message::fr`, …) and
    set `settings.default_language` to the default code. The default-language column
    holds the built text; the others come from the row's concept designations
    (`display` / `hint` / `help`), else the gettext catalogue, else the default text.
  - FHIR Questionnaires add the standard `translation` extension on `item._text`
    (label, and the help / flyover child items) and on `answerOption.valueCoding._display`
    for every non-default language that has a designation.
  - A row's concept is its node's explicit YAML `concept`, else the concept whose code
    is the node name. Designation text is used as is (`${name}` tokens are not remapped
    to export names).
- **`libraries`** lists CQL files. A library is **standard CQL** (HL7 grammar v5.7.0, no
  `not in`, no `{{placeholders}}`) unless its opening comment declares TRICC's dialect,
  `/* @dialect: tricc-cql@1.0.0 */` (the version of `tricc_oo/lang/VERSION`; an unknown
  dialect or major version is `E_CQL_DIALECT`). A syntax error stops the build with the file
  and line; each define is then read as a TRICC expression, so a construct outside the
  profile (a query, a retrieve, `union`, …) is refused there. Each `define name: <expression>` becomes a
  calculate that any activity can reference by name, processed like a free-floating
  calculate on the main page (computed once its references are available). Expression
  defines and functions are read: declarations (`library`, `using`, `include`,
  `context`, …) are ignored, names must be plain identifiers, and a name may be defined
  once across all libraries. A function with a body is a calculate function (see
  `docs/tricc-elements.md` "Calculate functions"), linked with the calculate dictionary
  concept of the same code.
  A function declares what a call written as is returns, so outputs can type its value
  (the FHIR item type of a calculate using it). CQL documentation tags in the comment just
  before it add data about it:

  ```cql
  /*
  @description: Weight-for-age z-score from the WHO tables
  @retrieve: false
  */
  define function Zscore(chart String, sex String, value Decimal) returns FHIR.decimal: external
  ```

  - `returns` is required: a FHIR data type (`FHIR.boolean`, `FHIR.integer`,
    `FHIR.decimal`, `FHIR.string`, `FHIR.date`, `FHIR.dateTime`, …) or its CQL System
    name (`Decimal`).
  - `external` means a declaration only, never written into generated CQL. A function
    with a body is bound and expanded where it is called; FHIR writes it once in the
    Helper library when it is called from CQL.
  - `@param.<name>: fallback=<concept> retrievals=#code …`, one per parameter: where a
    left-out argument comes from (the fallback concept, else an earlier call's argument,
    else the first listed retrieval). An unknown parameter or key is `E_PARAM_TAG_UNKNOWN`.
    The concept is `code` or `system|code` (the system as a CodeSystem key, url, id or name),
    as in every tag that names a concept.
  - Only `@retrieve: false` marks a value that depends only on its arguments, so it can
    be folded as a constant. Without the tag (or with `@retrieve: true`) the function is
    assumed to read recorded data and is never folded.
  - Names match case-insensitively; `zscore` / `izscore` are `decimal` unless declared.

  A `define "#code"` is a **retrieval**, not a calculate: its `@retrieval.context`,
  `@retrieval.function`, `@retrieval.reads` (`code` or `system|code`), `@retrieval.period`,
  `@retrieval.cql` and `@retrieval.xlsform` tags say what it reads (`docs/tricc-elements.md`
  "Retrievals in a CQL library"). A code defined twice, or also in the retrieval dictionary,
  is `E_RETRIEVAL_TWICE`; an unknown tag or context `E_RETRIEVAL_TAG`.
- **`retrieve_code_system`** names the retrieval dictionary (CodeSystem url, id or
  name): data read before the consultation, referenced in expressions as `"#name"`.
  A CodeSystem tagged `meta.tag` `http://tricc.org/fhir/CodeSystem/codesystem-role|retrieve`
  wins over it; without either, one named `<default>-retrieve` is used. Retrievals may also
  be written in a library (above); DrawTRICC writes new ones there. Only the retrievals an
  intervention uses are exported; an unknown `"#code"` stops the build.
  See `feature/20261109-project-retrievals.md`. Expressions save them as `Retrieve('code')`;
  `Retrieve('weight', 'P3M'[, 'date' | 'exists' | 'count'])` reads a concept, and
  `Retrieve('metformin', 'P6M'[, 'active' | 'dosage' | 'drug' | 'duration' | 'quantity' | 'dispensed'])` a drug,
  without a dictionary entry (`feature/20261125-requires-and-implied-retrievals.md`).
- **`interventions[].requires`** lists interventions earlier in the same encounter: the concepts
  their activities record are read from the encounter at the start of this intervention (first
  version of each concept). A YAML activity's own `requires` lists concepts (code or
  `{system, code}`) read the same way. An unknown id or concept is `E_REQUIRES_UNKNOWN`.
- **Image caps** apply when extracting pictures from draw.io (`0` / omitted = no cap).
  A single image object may set `max_width` / `max_height` (Edit Data) to override
  one side; `0` means unlimited for that side.
- **The intervention `name` names the form** in every output: XLSForm file and
  `form_id` setting, CHT form, DHIS2 program, OpenMRS form, FHIR / OpenSRP folder and
  resource ids. It defaults to the intervention `id`. A `form_id` on a drawing's main
  start (or a YAML activity / start node) is **deprecated**: with `interventions` it is
  ignored and logged once per value (`form_id is ignored when interventions are
  declared; set interventions[].name`). Only a project without `interventions` still
  reads it; when it is missing there, the project `title` slug is used.
- **Each intervention is a separate conversion** of its globs. `common/*` listed on
  two interventions is read twice. `*` is one folder level (`common/labs/x.drawio`
  needs `common/labs/*`). An `activity` line may also be a Google Drive file or
  folder URL (mixed with local globs). Downloads go under `{ -o }/.tricc-drive-cache`.
  Restricted Drive needs `TRICC_GOOGLE_AUTH` or `auth/google.json`.
- **Mixing draw.io and YAML in one intervention:** `activity` may be a mapping from
  input strategy to globs instead of a list. The list form keeps using
  `input_strategy` (or `-I`).

  ```yaml
  activity:
    DrawioStrategy: [common/*]
    YamlStrategy: [child/*]
  ```

  Each group's globs only match that strategy's extensions (`.drawio`, or `.yaml` /
  `.yml`). All groups load into one project and are linked once, so a goto in a YAML
  activity can target a draw.io page id and the other way round. Activity / page ids
  must be unique across both formats.
- **Segments:** an intervention may list `segments:` instead of drawing segment pages; tricc_oo
  builds them per output (`{ -o }/.tricc-segments/`), and `activity:` becomes optional. A project may
  declare custom processes for them (`processes: [{id: follow-up-visit, after: registration}]`). See
  `docs/tricc-elements.md` (Intervention segments and dispatch).
- **Output path is still `-o`**, not a YAML key. With interventions:

  `{ -o }/{strategy}/{intervention_id}/`

  Without interventions, a single strategy still writes directly into `-o` (same as
  today). Several strategies without interventions write `{ -o }/{strategy}/`.
- **`start`** says when the intervention can be opened (`on: demand` or
  `on: event` (formerly `on: follow_up`) or `on: task` (raised by the create_task nodes that
  target it, `feature/20261208-create-task-fhir.md`)). `condition` is CQL. See
  `feature/20260915-intervention-start.md`.
  `kind` and `applicability` are no longer valid keys.

## Input behavior

`-i` supports comma-separated values. Each input is processed independently:

- Local directory: all `.drawio` files inside are added.
- Local file: accepted only if path exists and ends with `.drawio`.
- Google Drive file or folder URL: downloaded first (see below). With
  `interventions` in `tricc.yaml`, put Drive URLs in `activity:` instead of `-i`.

## Google Drive download flow

1. Try authenticated download via `TRICC_GOOGLE_AUTH`, `{project}/auth/google.json`,
   `{cwd}/auth/google.json`, or the TRICC checkout `auth/google.json`, using Drive
   API scope `drive.readonly`.
2. If auth is unavailable or fails, fallback to direct download.

Important:

- Fallback can return HTML pages for restricted files.
- HTML downloads later fail XML parse with `lxml.etree.XMLSyntaxError`.

## Source resolvers

Every remote input (`tricc -i`, an `activity:` entry in `tricc.yaml`, `tests/build.py -i`) goes
through the same list of **resolvers** (`feature/20261217-source-resolvers.md`). Each resolver
recognises its own addresses and downloads them; the first one whose result the input strategy
accepts wins, and the others are not tried. When none succeeds the error lists what each one
said. `tricc --list-plugins` shows the resolvers in the order they are tried.

| Resolver | Addresses | Credentials |
| -------- | --------- | ----------- |
| `google-drive` | Drive file and folder URLs | `TRICC_GOOGLE_AUTH` or `auth/google.json` |
| `drawtricc` | `https://<host>/project/<uuid>` (the browser address), `-i` only; `--proposal <tag>` / `--version <tag>` | `--api-key-file`, `TRICC_API_KEY`, or `auth/drawtricc.json` |
| `local` (last) | paths and one-level globs | — |

`auth/<resolver>.json` is looked up in `TRICC_<RESOLVER>_AUTH`, `{project}/auth/`, `{cwd}/auth/`
and the TRICC checkout's `auth/` (git-ignored). It is strict JSON. For DrawTRICC:

```json
{ "api_key": "tricc_…", "base_urls": ["dt-test.swisstph-mis.ch"] }
```

The key from the file is sent only to the hosts in `base_urls` (without `base_urls`, any host,
with a warning). A key from `TRICC_API_KEY` or `--api-key-file` is not restricted.

```bash
tricc -i https://dt-test.swisstph-mis.ch/project/<uuid> -o out/ --version v1.2
```

### Plugins: your own resolver or strategy

A plugin is a Python module that registers with `@register_resolver`
(`tricc_oo.resolvers`) or the strategy decorators (`tricc_oo.strategies.registry`). It works with
`tricc` installed from pip:

- `TRICC_PLUGINS=/path/my_plugin.py` (or a module name; several separated by `:`, `;` on
  Windows), or
- a package declaring `[project.entry-points."tricc_oo.plugins"] my_org = "my_org.tricc_plugin"`.

```python
from typing import List
from tricc_oo.resolvers import ResolveContext, ResolverError, SourceResolver, register_resolver


@register_resolver
class FileServerResolver(SourceResolver):
    name = "file-server"
    priority = 50  # lower runs first; the local resolver is 1000

    def handles(self, address: str) -> bool:
        return address.startswith("https://files.example.org/")

    def resolve(self, address: str, ctx: ResolveContext) -> List[str]:
        ...  # download into ctx.dest_dir, return the local paths; raise ResolverError on failure
```

A plugin registering a name already used replaces it. A plugin that fails to import stops the
run with its module name and the error.

## Practical input recommendations

- Prefer absolute local paths during debugging.
- For restricted Drive links, verify service-account sharing before run.
- Test one input at a time before comma-joining many inputs.

## YAML test input strategy

For unit tests, regression testing of core transformations (inheritance, calculate
loading, relevance, etc.), and creating minimal reproducible examples, use the
`YamlStrategy` input strategy (`-I YamlStrategy`).

Example:

```bash
python tests/build.py -i tests/data/yaml/my_test_case.yaml -o out/ -I YamlStrategy
```

YAML files are plain text, git-friendly, and much easier to review than draw.io
files when the goal is to exercise the internal transformation engine rather than
clinical authoring.

**Texts from the CodeSystem.** With a tricc.yaml `terminology`, a node (or select
option) may leave out `label` / `hint` / `help`: they are read from its concept, i.e.
`concept` (`{code, system?}` or a plain code; `system` is a CodeSystem name, id or url)
or else the node `name`. `label` is the concept `display`, `hint` / `help` its
designations of that use in the default language. Inline text wins. An option's
`name` defaults to its concept code. A concept that cannot be found leaves the text
empty (an option falls back to its name).

```yaml
nodes:
  - {id: age, type: integer, name: age}                  # concept "age"
  - id: fev
    type: select_one
    name: has_fever
    concept: {code: fever, system: demo}
    options:
      - {id: o1, concept: fever_yes}                      # name fever_yes
```

**Same graph as draw.io.** A YAML page reads into the graph a draw.io page with the same
nodes and edges gives: `link_in` / `link_out`, `wait` and `bridge` are read, only a `start`
page is a start page, every calculate-like node with no edge into it is a start point of its
page's walk, and a `not_available` belongs to the node its first edge comes from. A `save`
target missing from the project CodeSystems is added to the calculate dictionary, so a
calculate that reads it before its question is walked waits for it
(fix/20261227-yaml-reader-parity.md).

See `tricc_oo/strategies/input/yaml.py` for the supported format and current
limitations. The YAML strategy is intentionally a *supplement* to draw.io, not
a replacement.

## Strategy registration and lookup (new)

Strategies are now registered declaratively using decorators:

```python
from tricc_oo.strategies.registry import register_input_strategy, register_output_strategy

@register_input_strategy("MyStrategy")
class MyStrategy(BaseInputStrategy):
    ...
```

Recommended way to obtain a strategy (works with both names and direct classes):

```python
from tricc_oo.strategies.registry import get_input_strategy, get_output_strategy

InputCls = get_input_strategy("YamlStrategy")      # by name
OutputCls = get_output_strategy(MyOutputClass)     # direct class (great for tests)
```

This replaces the old fragile `globals()[name]()` pattern and makes the system
much more testable and extensible.

Built-in strategies are eagerly imported in `tricc_oo/strategies/__init__.py` so their
`@register_*` decorators run at import time. If a strategy name is reported as
**unknown** at runtime, ensure its module is imported there (or import it yourself
before calling `get_output_strategy`).

### Registered input strategies

| Name | Class |
|------|-------|
| `DrawioStrategy` | Default draw.io XML input |
| `YamlStrategy` | YAML fixtures for transformation tests |

### Registered output strategies

| Name | Class |
|------|-------|
| `XLSFormStrategy` | Standard ODK XLSForm |
| `XLSFormCDSSStrategy` | CDSS XLSForm |
| `XLSFormCHTStrategy` | CHT XLSForm |
| `XLSFormCHTHFStrategy` | CHT HF XLSForm |
| `HTMLStrategy` | HTML export |
| `DHIS2Strategy` | DHIS2 export |
| `OpenMRSStrategy` | OpenMRS export |
| `FHIRStrategy` | FHIR SDC export |
| `OpenSRPStrategy` | OpenSRP / FHIR-Core bundle |
| `BaseOutPutStrategy` | Abstract base (not for CLI use) |

### DHIS2 output

`DHIS2Strategy` writes one metadata file, `<form>/<form>_metadata.json`, for
`POST /api/metadata`: an event program (without registration) with one stage and its sections,
data elements, option sets and program rules (`fix/20261203-dhis2-export-defects.md`).

- A question is a data element; a yes / no question is a `BOOLEAN` one (no option set). An
  option code is the option name, and the rule variables read the code.
- A relevance is a `HIDEFIELD` rule whose condition is the negated relevance. A required
  question with a relevance is not compulsory on the stage (Capture does not hide a compulsory
  field): a `SETMANDATORYFIELD` rule requires it while it is shown. A conditional `required`
  is a `SETMANDATORYFIELD` rule too. A calculate is a rule variable only.
- `hint` and `help` are the data element `description` (the (i) icon next to the label).
- A note is not a data element: under a condition it is a `DISPLAYTEXT` rule (Feedback panel),
  always shown it is the description of its section.
- `tricc.yaml` `parameters.dhis2_org_units` (a list of org unit UIDs) assigns the program;
  without it the build warns and the program must be assigned in DHIS2 after the import.
- Program-owned UIDs (stage, sections, rules, variables) derive from the program, so two
  programs sharing questions can live on one server; data elements are shared by name.
- The stage keeps DHIS2's default validation (`ON_COMPLETE`): required fields block
  completing the event, not saving it as active.

## Test strategies (`-T`)

A **test strategy** is a third kind of strategy, alongside input and output. It runs *after*
the output strategy and emits non-deployable material describing the build that just happened.
It never changes the deployable artifact, so what you test is exactly what you deploy.

```bash
python tests/build.py -i flow.drawio -o out/ -O XLSFormCHTStrategy -T TestSpecStrategy
```

| Name | Emits |
|---|---|
| `TestSpecStrategy` | `<intervention name>.form-model.json` — export names, types, options, relevance/constraint/calculation references, edges, end and diagnosis nodes |

The output of `-O XLSFormCHTStrategy -T TestSpecStrategy` is identical to `-O
XLSFormCHTStrategy` plus one JSON file. If a test strategy raises, the error is logged and the
build still succeeds.

The model is consumed by the browser test harness, which drives the deployed form in
ODK/Enketo and CHT. See `feature/test-spec-strategy.md` for the schema and the contract a test
strategy has with the output strategy.

### Writing a test strategy

```python
from tricc_oo.strategies.registry import register_test_strategy
from tricc_oo.strategies.test.base_test_strategy import BaseTestStrategy


@register_test_strategy("MyTestStrategy")
class MyTestStrategy(BaseTestStrategy):
    def execute(self):
        for node in self.walk_nodes():      # same instances the output exported
            ...
        rows = self.survey_rows_by_name()   # the final `survey` frame, read-only
```

`BaseTestStrategy` gives you `walk_nodes()`, `survey_rows_by_name()`, `choices_by_list()`,
`survey_frame`, `choice_frame`, `output_strategy_name` and `form_id()`. Everything else on the
output strategy is private. Remember to import the class in `tricc_oo/strategies/__init__.py`
so the decorator runs.

Discover at runtime:

```python
from tricc_oo.strategies.registry import list_input_strategies, list_output_strategies
print(list_output_strategies())
```
