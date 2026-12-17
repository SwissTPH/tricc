# Source resolvers: one registry for remote inputs (Google Drive, DrawTRICC, your own)

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Draft |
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
- **DrawTRICC credentials** can live in `auth/drawtricc.json` next to `auth/google.json`:

  ```json
  { "api_key": "tricc_…", "username": "me@example.org" }
  ```

  `TRICC_API_KEY` and `--api-key-file` still work and take precedence. When `username` is set,
  `tricc` checks the key belongs to that account and stops with a clear message if not.
- An organisation can add **its own resolver** (a small Python class) without changing `tricc`:
  installed as a plugin, or named in an environment variable.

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
- **Your own resolvers** are loaded once, before the first resolution:
  - entry points in group `tricc_oo.resolvers` (a pip-installed plugin), and
  - `TRICC_RESOLVERS=package.module[,other.module]`: modules imported for their
    `@register_resolver` side effect.
  A plugin resolver with the same `name` as a built-in replaces it (logged at info level).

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

### 4. DrawTRICC resolver (phase 2)

- `tricc_oo/resolvers/drawtricc.py` wraps `converters/platform.py` (`is_platform_url`,
  `fetch_platform_project`, unchanged behaviour: bearer key, ETag cache, safe unzip, messages).
- Handles `kind="project"` only; for `kind="files"` it raises `ResolverError("a DrawTRICC address
  is a whole project; use it as -i")`.
- **Credentials**, first found wins: `ctx.options["api_key"]` (`--api-key-file`),
  `TRICC_API_KEY`, then `auth/drawtricc.json` looked up like `find_google_auth_json`:
  `TRICC_DRAWTRICC_AUTH`, `<project_root>/auth/`, `<cwd>/auth/`, the tricc checkout's `auth/`
  (already git-ignored). The file is JSON: `api_key` (required), `username` (optional).
- With `username` set: `GET <origin>/api/me` with the key; a different `email` (case-insensitive)
  → `ResolverError("the API key in auth/drawtricc.json belongs to another account than <username>")`.
  The key is never logged; the username appears only in that message.
- A file that is not valid JSON → `ResolverError` naming the file and the JSON error position
  (the key's value is not echoed).

### 5. Validation and errors

| Case | Result |
| ---- | ------ |
| No resolver handles the address | exit 1, "no resolver handles <address>" + registered names |
| Every handling resolver fails or is refused | exit 1, the address and one line per attempt |
| `--proposal`/`--version`/`--api-key-file` with an address no DrawTRICC resolver handles | exit 2 (usage) |
| `auth/drawtricc.json` unreadable, not JSON, no `api_key` | exit 1, the file and the problem |
| Username mismatch | exit 1, message above |
| Plugin module in `TRICC_RESOLVERS` cannot be imported | exit 1, the module and the import error |

### 6. Tests

- Phase 1 (`tests/test_source_resolvers.py`):
  - priority order; first accepted result stops the chain (a later resolver's `resolve` is not
    called); a refused result falls through to the next; all failing → message lists each;
  - `TRICC_RESOLVERS` loads a test module whose resolver handles `test://`; same-name override;
  - `BaseInputStrategy.accepts` for files and project, and a strategy override;
  - Google Drive through the registry with the Drive client mocked (folder, file, wrong
    extension);
  - **every existing test passes unchanged** (segment globs, Drive tests, CLI tests,
    `test_platform_input.py` while `_main_platform` still exists).
- Phase 2 (`tests/test_platform_input.py`, extended):
  - the local-server tests now go through `resolve_source`; same assertions;
  - `auth/drawtricc.json` in a temp project root is used when no env/file key is given; env wins
    over the file; invalid JSON, missing `api_key`, username mismatch (fake `/api/me`);
  - the key never appears in `debug.log` or in error messages;
  - the live test also runs with credentials from `auth/drawtricc.json`.

### 7. Phases

1. Registry, `SourceResolver`, `accepts`, `LocalResolver`, `GoogleDriveResolver`, plugin loading;
   `resolve_segment_globs` and `tests/build.py` migrated. All current tests pass.
2. `DrawTriccResolver` with `auth/drawtricc.json`; `cli.py` platform special case removed;
   `20261216-platform-input.md` updated to point here.

---

## Open questions

1. **Auth file format.** Strict JSON (`{"api_key": "…", "username": "…"}`, double quotes, a
   comma between entries)? Your current file uses single quotes and no comma, which no JSON reader
   accepts. *Recommended: strict JSON, with an error that says "use double quotes" when single
   quotes are found.*
2. **Several platforms.** One `auth/drawtricc.json` for every DrawTRICC host, or a map by host
   (`{"https://dt-test.swisstph-mis.ch": {"api_key": …}}`)? *Recommended: one key now, plus an
   optional `"url"` entry; when set, the key is only sent to that host (so a dt-test key never
   goes to another server).*
3. **What `username` does.** Check the key's account (as above), or only a label? *Recommended:
   check, since it catches a key copied from someone else.*
4. **Plugin loading.** Entry points and `TRICC_RESOLVERS`, or also a `resolvers:` list in
   `tricc.yaml`? *Recommended: entry points and the variable only; a project file that makes
   `tricc` import code is a risk when converting someone else's project.*
5. **Order among equal priorities.** Registration order (built-ins first, then plugins)?
   *Recommended: yes.*
