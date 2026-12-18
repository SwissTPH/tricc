# UAT on real content

`tests/regression` says *the output did not change*. This suite says *the output works*: it
builds real projects with the current code and checks the result the way a runtime and a
user would see it. Clinical content is not kept in this repo; a content repo describes its
UAT in a `uat.yaml` (format in `manifest.py`) and is listed in `TRICC_UAT_DIRS`
(`os.pathsep`-separated folders).

Two layers, both opt-in:

| Layer | Run | What it checks |
|---|---|---|
| Export checks (pytest) | `TRICC_UAT_DIRS=<dir> pytest tests/uat` | Builds each project, then reads the package: every `%resource.item.where(linkId=…)` path exists in its own Questionnaire, codes tested in expressions are options of the question, visible `choice` items have options, no coded answer compared with a Boolean, no double `.value`, CQL `initialExpression`s name a `define` of a declared library, unique `linkId`s, one SDC expression of each kind per item, PlanDefinition actions point at exported Questionnaires. |
| Browser scenarios (Playwright) | `TRICC_UAT_DIRS=<dir> npm test --prefix tests/uat/e2e` | Opens every Questionnaire in [LHC-Forms](https://github.com/lhncbc/lforms) (an SDC renderer that runs FHIRPath `enableWhenExpression` / `calculatedExpression`), then plays the `scenarios` of `uat.yaml`: types the answers, checks which questions are shown or hidden and what the calculations hold. |

The checks are in `checks.py` (unit tests: `tests/test_uat_checks.py`) and run on any package,
whatever TRICC version built it:

```bash
python -c "from tests.uat.checks import Package, run_checks; print(*run_checks(Package.load('<out>/<package>')), sep='\n')"
```

## Browser setup

```bash
npm ci --prefix tests/uat/e2e
npx --prefix tests/uat/e2e playwright install chromium
TRICC_UAT_DIRS=../global-almanach/tests/uat npm test --prefix tests/uat/e2e
```

`global-setup.mjs` builds the projects first (`python -m tests.uat.build`; set `PYTHON` to the
venv's interpreter). `UAT_SKIP_BUILD=1` reuses the last build in `tests/uat/.out/`.

## Scenarios

```yaml
scenarios:
  - name: sex is not asked under 2 months
    questionnaire: questionnaire-registration   # Questionnaire.name
    answers: {p_age_years: 0, p_age_months: 1}   # linkId: number, text or option code
    expect:
      visible: [...]                             # linkIds shown
      hidden: [p_sex]                            # linkIds not shown
      values: {age_in_months: 1}                 # answers in the response, calculated ones too
```

Answers are typed into the rendered form, so a scenario only reaches questions a user could
reach. LHC-Forms runs no CQL: values another Questionnaire recorded (CQL
`initialExpression`, `$populate`) are not filled in.
