# OpenSRP export: the target app id as a project / command-line setting

| Field             | Value                                                                                   |
| ----------------- | --------------------------------------------------------------------------------------- |
| **Status**        | Implemented (approved 2026-12-16, in conversation)                                      |
| **Branch target** | `feature/opensrp-app-id` → `develop`                                                    |
| **Scope**         | `OpenSRPStrategy`, `models` (`tricc_oo/models/project_config.py`), `tricc_oo/cli.py`, `tricc_oo/runner.py`, `tricc_oo/strategies/output/templates/opensrp/` (`push-to-fhir.sh`, `env.fhir.example`, Postman environment) |
| **Related**       | openSRP FHIRCore apps find care packages with `Composition?_tag=https://smartregister.org/app-id\|<app id>`; DrawTRICC must keep `outputs:` when it saves `tricc.yaml` (mirror into `tricc-frontend/feature/`) |
| **RFC**           | #164                                                                                    |

---

## Part I — Business description

### The problem

An OpenSRP app only downloads the care packages tagged with its own app id. Today the OpenSRP
export takes that id from an environment variable (`OPENSRP_APP_ID` or `FHIR_APP_ID`) and falls
back to `cdss` without saying so. An implementer who exports for another app (e.g. BKM, app id
`bkm`) gets packages that upload fine but never appear on the device, with no error anywhere.
The upload helper has the same default: its `APP_ID` is `cdss`.

### What changes for an author

- The target app id is set once, in `tricc.yaml` or on the command line, and is visible in the
  project.
- The export log says which app id the package is tagged with. When none is set, it warns that
  the default `cdss` is used.
- The upload helper uses the same app id. It can also re-tag an existing export for another app
  at upload time, without regenerating it.

### Out of scope

- Which app shows which care, and how the app syncs packages (app side).
- The Composition `identifier` of a package (it stays the TRICC package identifier, never the
  app id).
- Editing the setting in DrawTRICC (frontend; see Related).

---

## Part II — Technical specification

### 1. Design

- **Setting:** `tricc.yaml` `outputs: {opensrp: {app_id: bkm}}` (`TriccProjectConfig.outputs`,
  a block per output so other strategies can get their own settings), and the CLI option
  `--app-id` (`tricc_oo/cli.py`, repeatable or comma-separated). Precedence: CLI > `tricc.yaml` >
  `OPENSRP_APP_ID` / `FHIR_APP_ID` (kept for compatibility) > default `cdss` with a warning.
  `TriccProjectConfig.outputs` is a generic `{output: {setting: value}}` dict: the model holds no
  OpenSRP code. `run_project_build(cli_app_ids=…)` writes the CLI value into it as given;
  `BaseInputStrategy.new_project` copies it to `TriccIntervention.outputs`.
- **Several ids:** `app_id` takes a string or a list. `stamp_app_id_tag` adds one `meta.tag`
  Coding per app id, so one package can serve several apps.
- **Export:** `OpenSRPStrategy.__init__` reads the resolved list (`resolve_app_ids`) instead of
  `os.environ`; `self.app_id` stays the first one. `_copy_push_scripts` writes the ids
  (comma-separated) into `APP_ID=` of `env.fhir.example` and the Postman environment. A `.env`
  already in the package whose `APP_ID` differs gets a warning (it is never overwritten).
- **Upload helper (`push-to-fhir.sh`):**
  - A variable set in the environment wins over `.env` / `.secrets` (today the files are loaded
    after the environment and silently override it, `FHIR_BASE_URL` included).
  - `APP_ID` may list several ids; the gateway `App-Id` header uses the first.
  - `RETAG=1` replaces the app-id `meta.tag` Codings of every resource by `APP_ID` before the
    PUT, so an export made for one app can be published for another. Without it, a package not
    tagged with `APP_ID` gets a warning.
- **`env.fhir.example`:** placeholders only (`*.example.org`, `change-me`). No server address or
  credentials in the template.

### 2. Validation and errors

- Each app id must be a non-empty token (`[A-Za-z0-9._-]+`). `OpenSRPStrategy.__init__` checks
  the setting (`parse_app_ids`, `resolve_app_ids`), whatever its source, and raises
  `TriccOutputSettingError` (`base_output_strategy.py`) with `E_OPENSRP_APP_ID`; the runner logs it
  as CRITICAL and the build exits with 1.
- Export log at INFO: `app_id tag=<ids> (from <source>)`; WARNING
  `W_OPENSRP_APP_ID_DEFAULT` when the default is used.

### 3. Tests

- `tests/test_strategies/test_opensrp_strategy.py`: tag from CLI, from `tricc.yaml`, from the
  environment, the default with a warning, a list of two ids, an invalid id; the templates carry
  the id and no server address.
- `push-to-fhir.sh` on a package built with `--app-id bkm`, with the fake `curl` of the CQL tests:
  the environment wins over `.env`; `RETAG=1` rewrites the tags; a package not tagged for
  `APP_ID` warns; an invalid `APP_ID` stops.

### 4. Phases

1. Setting, precedence and tagging in the export; the `env.fhir.example` placeholders.
2. Upload helper: environment precedence and `RETAG`.

---

## Open questions

None.

## Decisions

- 2026-12-16: `tricc.yaml` place is a per-output block `outputs: {opensrp: {app_id: …}}` (@delcroip)
- 2026-12-16: keep the `cdss` default with a warning for one release, then require it (@delcroip)
- 2026-12-16: the output strategy checks its own settings when it is created; no strategy code in the models (@delcroip)
