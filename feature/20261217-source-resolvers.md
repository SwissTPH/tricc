# Source resolvers: one registry for remote inputs (Google Drive, DrawTRICC, your own)

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented (2026-12-17) |
| **Branch target** | `feature/source-resolvers` → `develop` |
| **Scope**         | `tricc_oo/resolvers/` (new), `tricc_oo/converters/google_drive.py`, `tricc_oo/converters/platform.py`, `tricc_oo/converters/project_config.py`, `tricc_oo/cli.py`, `tests/build.py`, `BaseInputStrategy` |
| **Related**       | `20261216-platform-input.md` (DrawTRICC input; its CLI special case becomes a resolver here). tricc_platform `feature/20261216-api-keys.md` (the keys and the export endpoint). |

---

## Part I — Business description

### The problem

`tricc` reads remote inputs in three different places, each with its own `if`: Google Drive URLs
in `tricc.yaml` segments, Google Drive URLs in `tests/build.py -i`, and DrawTRICC platform
addresses in `tricc -i`. Adding a source (a git host, a file server, an organisation's own
store) means editing all three. Credentials are found differently too: Google in
`auth/google.json`, the DrawTRICC key only in an environment variable or a file given on the
command line.

### What changes for an author

- Any input address (`-i`, or a segment entry in `tricc.yaml`) goes through the same list of
  **resolvers**. Each one recognises the addresses it knows, downloads what they point to, and
  hands back local files. Nothing changes in how an author writes their addresses.
- The first resolver that both recognises the address **and** returns files the input strategy
  accepts (for example `.drawio` files for DrawioStrategy, or a project folder with `tricc.yaml`)
  wins; the others are not tried. If none succeeds, the error lists what each one said.
- **Credentials** for a resolver live in `auth/<resolver>.json`, next to `auth/google.json`. For
  DrawTRICC, `auth/drawtricc.json`:

  ```json
  { "api_key": "tricc_…", "base_urls": ["dt-test.swisstph-mis.ch"] }
  ```

  The key is sent only to the hosts listed in `base_urls`. `TRICC_API_KEY` and `--api-key-file`
  still work and take precedence. Other entries (a `username` some services need) are passed to
  the resolver as they are; DrawTRICC does not need one.
- An organisation can add **its own resolver**, and its own input or output strategy, without
  changing `tricc`, even with `tricc` installed from pip: a Python file or module named in
  `TRICC_PLUGINS`, or a pip package that declares a TRICC plugin.

### Out of scope

- New remote sources besides DrawTRICC (git hosts…): the registry makes them possible later.
- Writing back to any source.

---

## Part II — Technical specification

### 1. Resolver interface and registry (`tricc_oo/resolvers/`)

```python
@dataclass
class ResolveContext:
    kind: Literal["project", "files"]   # -i of `tricc` (a project) / a segment or build.py input (files)
    dest_dir: str                        # cache folder for downloads
    project_root: Optional[str]          # for credentials lookup (auth/…)
    accepts: Callable[[List[str]], bool] # the input strategy's check (§2)
    options: Mapping[str, Any]           # e.g. {"proposal": …, "version": …, "api_key": …}

class SourceResolver(ABC):
    name: ClassVar[str]
    priority: ClassVar[int] = 100        # lower runs first
    @abstractmethod
    def handles(self, address: str) -> bool: ...
    @abstractmethod
    def resolve(self, address: str, ctx: ResolveContext) -> List[str]: ...  # local paths; [] = nothing

@register_resolver                       # tricc_oo/resolvers/registry.py, like strategies/registry.py
class GoogleDriveResolver(SourceResolver): ...

def resolve_source(address: str, ctx: ResolveContext) -> List[str]:
    """Try resolvers in priority order; the first whose paths pass ctx.accepts wins."""
```

- `resolve_source` calls `handles` on each resolver by priority; for each that handles the
  address it calls `resolve`, then `ctx.accepts(paths)`. First accepted result returns. A
  resolver that raises `ResolverError` (or returns paths that are refused) is recorded and the
  next is tried. No resolver handling the address, or none succeeding → `SourceResolutionError`
  whose message lists each attempt (`google-drive: folder has no .drawio files`, …).
- `ResolverError` messages never contain credentials.
- **Built-in resolvers:** `LocalResolver` (priority 1000, last: a local path or one-level glob,
  today's `_resolve_local_segment_glob` and folder listing), `GoogleDriveResolver` (100),
  `DrawTriccResolver` (100, phase 2).
- **Plugins** (`tricc_oo/plugins.py`), the same mechanism for resolvers and strategies, loaded
  once by `load_plugins()` before the first strategy lookup or resolution:
  - entry points in the group `tricc_oo.plugins` (a pip package declaring
    `[project.entry-points."tricc_oo.plugins"] my_org = "my_org.tricc_plugin"`), and
  - `TRICC_PLUGINS`: a list separated by `os.pathsep` of importable module names or paths to
    `.py` files (loaded with `importlib.util.spec_from_file_location`), so a pip-only user can
    drop one file next to their project.
  - Each plugin module registers with the existing decorators (`register_input_strategy`,
    `register_output_strategy`, `register_test_strategy`) and the new `register_resolver`.
  - A plugin registering a resolver or strategy under a name already taken replaces it, logged
    at info level. An import error stops with the module name and the error.
  - `tricc --list-plugins` prints the registered resolvers and strategies with their origin
    (built-in or plugin module).

### 2. What the input strategy accepts

- `BaseInputStrategy.accepts(paths, kind) -> bool` (classmethod). Default:
  - `kind="files"`: at least one path, every path a file ending in `file_extensions`;
  - `kind="project"`: exactly one folder containing `tricc.yaml` (`CONFIG_FILENAMES`), or files
    as above.
- A strategy may override it (YamlStrategy accepting a folder of `.activity.yaml`, …).
- The caller builds `ctx.accepts` from the resolved input strategy
  (`resolve_input_strategy` / `valid_exts_for_strategy`).

### 3. Callers

- `project_config.resolve_segment_globs`: every pattern goes through `resolve_source`
  (`kind="files"`); the `https://` special case and `_resolve_segment_drive_url` go away. The
  "matched no input files" message keeps the pattern and now adds the attempts.
- `tests/build.py`: the Google Drive branch for `-i` becomes `resolve_source(kind="files")`.
- `cli.py`: `-i` goes through `resolve_source(kind="project")` when it is not an existing local
  path; `_main_platform` and the `is_platform_url` special case go away (phase 2).
  `--proposal`, `--version`, `--api-key-file` become `ctx.options`; they still require an
  address a resolver handles that uses them (the DrawTRICC one), else a usage error.

### 4. Credentials (`tricc_oo/resolvers/credentials.py`)

- `find_auth_json(name, project_root)`: `TRICC_<NAME>_AUTH`, `<project_root>/auth/<name>.json`,
  `<cwd>/auth/<name>.json`, the tricc checkout's `auth/<name>.json` (git-ignored);
  `find_google_auth_json` becomes `find_auth_json("google", …)`.
- `load_credentials(name, project_root) -> Optional[dict]`: strict JSON object; not JSON → error
  naming the file and the position, plus "use double quotes" when a single quote starts a key.
  Values are never echoed.
- `allowed_for(credentials, url) -> bool`: when `base_urls` is set, the URL's host must equal one
  entry (FQDN, case-insensitive, no wildcard); when it is absent, a warning says the key may be
  sent to any host.

### 5. DrawTRICC resolver (phase 2)

- `tricc_oo/resolvers/drawtricc.py` wraps `converters/platform.py` (`is_platform_url`,
  `fetch_platform_project`, unchanged behaviour: bearer key, ETag cache, safe unzip, messages).
- Handles `kind="project"` only; for `kind="files"` it raises `ResolverError("a DrawTRICC address
  is a whole project; use it as -i")`.
- **Credentials**, first found wins: `ctx.options["api_key"]` (`--api-key-file`),
  `TRICC_API_KEY`, then `load_credentials("drawtricc")` (`api_key` required).
- The key from `auth/drawtricc.json` is sent only when `allowed_for` passes; otherwise
  `ResolverError("<host> is not in base_urls of auth/drawtricc.json")`. Keys from the variable or
  `--api-key-file` are the user's explicit choice and are not restricted.
- `username` and other entries are ignored by this resolver. The key is never logged.

### 6. Validation and errors

| Case | Result |
| ---- | ------ |
| No resolver handles the address | exit 1, "no resolver handles <address>" + registered names |
| Every handling resolver fails or is refused | exit 1, the address and one line per attempt |
| `--proposal`/`--version`/`--api-key-file` with an address no DrawTRICC resolver handles | exit 2 (usage) |
| `auth/drawtricc.json` unreadable, not JSON, no `api_key` | exit 1, the file and the problem |
| Host not in `base_urls` | exit 1, message above |
| Plugin in `TRICC_PLUGINS` or an entry point cannot be imported | exit 1, the module and the import error |

### 7. Tests

- Phase 1 (`tests/test_source_resolvers.py`):
  - priority order; first accepted result stops the chain (a later resolver's `resolve` is not
    called); a refused result falls through to the next; all failing → message lists each;
  - `TRICC_PLUGINS` with a `.py` path and with a module name loads a resolver handling `test://`
    and an input strategy; an entry point (faked `importlib.metadata.entry_points`) does the
    same; same-name override; an import error is reported; `--list-plugins`;
  - `load_credentials` / `allowed_for`: strict JSON, single-quote hint, `base_urls` match;
  - `BaseInputStrategy.accepts` for files and project, and a strategy override;
  - Google Drive through the registry with the Drive client mocked (folder, file, wrong
    extension);
  - **every existing test passes unchanged** (segment globs, Drive tests, CLI tests,
    `test_platform_input.py` while `_main_platform` still exists).
- Phase 2 (`tests/test_platform_input.py`, extended):
  - the local-server tests now go through `resolve_source`; same assertions;
  - `auth/drawtricc.json` in a temp project root is used when no env/file key is given; env wins
    over the file; missing `api_key`; a host outside `base_urls` is refused before any request;
  - the key never appears in `debug.log` or in error messages;
  - the live test also runs with credentials from `auth/drawtricc.json`.

### 8. Phases

1. Registry, `SourceResolver`, `accepts`, `LocalResolver`, `GoogleDriveResolver`, credentials
   helpers, plugin loading for resolvers and strategies; `resolve_segment_globs` and
   `tests/build.py` migrated. All current tests pass.
2. `DrawTriccResolver` with `auth/drawtricc.json`; `cli.py` platform special case removed;
   `20261216-platform-input.md` updated to point here.

---

## Implementation notes (2026-12-17)

- `ResolveContext` has an `extensions` field next to `accepts`: the local resolver filters glob
  hits by extension (as before) and `ctx.is_accepted` falls back to `default_accepts` with them
  when no `accepts` is given.
- `ResolverUsageError` (a `ResolverError`) stops the chain at once; the CLI exits 2 for it
  (missing key, bad `--proposal`/`--version`), keeping the exit codes of the platform input.
- `SourceResolutionError` is a `ValueError`, so callers catching `ValueError` keep working.
- The Google Drive resolver calls `converters.project_config.resolve_google_drive_source` (a
  re-export), so the existing tests that patch that name pass unchanged.
- A segment URL that no resolver handles keeps the message "not a supported Google Drive file or
  folder", now followed by the registered resolver names.
- Same-name strategy overrides keep the registry's existing warning; resolvers log at info.
- `credentials.PKG_ROOT` (the checkout's `auth/`) can be set to None; the tests do, so a real
  `auth/drawtricc.json` never leaks into them.
- `tricc -i` with several resolved files (a Drive folder) builds them from their folder with
  `precollected_files`.
- Docs: `docs/cli-and-inputs.md` § Source resolvers.

## Open questions

None.

## Decisions

- 2026-12-17: Credential files are strict JSON.
- 2026-12-17: `base_urls` (list of FQDNs) limits where a key from the file is sent.
- 2026-12-17: `username` is not checked; extra entries are passed to the resolver for services
  that need them.
- 2026-12-17: Plugins use one mechanism for resolvers and strategies (decorators, loaded from
  entry points or `TRICC_PLUGINS`), usable with a pip install; no `resolvers:` in `tricc.yaml`.
- 2026-12-17: Equal priorities run in registration order, built-ins first.
