# Platform input: `tricc -i` reads a project, a proposal or a version from the TRICC platform

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Phase 1 implemented (2026-12-16); phase 2 (live test on dt-test) pending the platform export |
| **Branch target** | `feature/platform-input` → `develop` |
| **Scope**         | `tricc_oo/cli.py`, `tricc_oo/runner.py`, `tricc_oo/converters/platform.py` (new) |
| **Related**       | `20261217-source-resolvers.md` (since 2026-12-17 the download runs as the `drawtricc` source resolver; the key may also come from `auth/drawtricc.json`).  tricc_platform `feature/20261216-api-keys.md` (API keys, export endpoint, named versions; the server side). `tricc_oo/converters/google_drive.py` (the other remote input, same cache pattern). |
| **RFC**           | SwissTPH/tricc_platform#10 |

---

## Part I — Business description

### The problem

Projects are now edited on the TRICC platform. To convert one, an author exports a `.tricc`
file in the browser, copies it to the machine or CI job that runs `tricc`, and repeats this after
every change. A proposal cannot be converted before it is merged, and the state sent for a review
cannot be rebuilt without doing it by hand.

### What changes for an author

- `tricc -i` accepts the project's platform address, as shown in the browser:
  `TRICC_API_KEY=… tricc -i https://dt-test.swisstph-mis.ch/project/<id> -o out/`.
- `--proposal <tag>` converts the guideline as it would be with that open proposal merged;
  `--version <tag>` converts a tagged version (a frozen state). Without either, the current
  guideline.
- The key is a personal, read-only platform API key (created in the platform's Preferences),
  given through `TRICC_API_KEY` or `--api-key-file`, never as a command-line value.
- The download is cached: running again downloads only when the project changed.
- Clear messages when the key is missing, expired or revoked, or when the project, proposal or
  version does not exist or the key cannot read it.

### Out of scope

- Writing back to the platform; conversion on the platform (a server-side worker).
- Other remote sources (git hosts); Google Drive input is unchanged.

---

## Part II — Technical specification

### 1. Design

- `tricc_oo/converters/platform.py`:
  - `is_platform_url(url) -> bool`: `http(s)://<host>/project/<uuid>` (app address, optional
    trailing path) or `…/api/projects/<uuid>/export`, with optional `?proposal=` / `?version=`.
  - `export_url(url, proposal=None, version=None) -> str`: `<origin>/api/projects/<uuid>/export`
    with the selector as a query parameter; a selector given both in the URL and as an option
    must match, else `ValueError`; proposal and version together → `ValueError`.
  - `fetch_platform_project(url, dest_dir, api_key, proposal=None, version=None) -> str`:
    `requests.get(export_url, headers={"Authorization": f"Bearer {api_key}", "If-None-Match":
    <cached etag>}, timeout=60)`; 200 → unzip (stdlib `zipfile`, refuse absolute paths and `..`)
    into `dest_dir/<uuid>[-proposal-<tag>|-version-<tag>]/` after clearing it, store the `ETag` in
    `.etag` there; 304 → keep the folder; returns the folder holding `tricc.yaml` (the folder, or
    its single top-level directory when the archive has one). Logs the `X-Tricc-Source` header.
  - `PlatformInputError` with the messages: 401 → "API key missing, expired or revoked"; 404 →
    "no such project, proposal or version, or the key cannot read it"; other → status and
    address.
- `cli.py`: `--proposal`, `--version` (mutually exclusive), `--api-key-file`. When `-i` is a
  platform URL it is not passed through `os.path.abspath`; the key is read from
  `TRICC_API_KEY` or the file (missing → error before any request); default output `./output`.
  The project is fetched into `<output>/.tricc-platform-cache/` and `run_project_build` runs on
  the returned folder, so `tricc.yaml` there drives strategies as for a local project.
- `tests/build.py` keeps its own input handling; it may call the same helper later.
- The key never appears in logs (`debug.log` included) or in exception messages.

### 2. Validation and errors

| Case | Result |
| ---- | ------ |
| Platform URL and no key | exit 2, "set TRICC_API_KEY or --api-key-file" |
| `--proposal` and `--version` together, or conflicting with the URL | exit 2 |
| 401 / 404 / other from the platform | exit 1 with the messages above |
| Archive with an unsafe path | exit 1, nothing written outside the cache folder |

### 3. Tests

`tests/test_platform_input.py`:

- URL parsing: app and API addresses, selectors in the URL and as options, conflicts.
- Against a local `http.server` in a thread serving fixture archives (zipped from a
  `tests/data/yaml/` project, plus a variant standing for a proposal): `cli.main(["-i",
  "http://127.0.0.1:<port>/project/<uuid>", "-o", tmp])` builds the output; the server saw
  `Authorization: Bearer <key>` and `?proposal=` / `?version=`; a second run sends `If-None-Match`
  and reuses the cache on 304; 401 and 404 give the messages; an archive with `../x` is refused.
- **Live test against the platform**, skipped unless `TRICC_PLATFORM_URL`, `TRICC_API_KEY` and
  `TRICC_TEST_PROJECT` are set (optional `TRICC_TEST_PROPOSAL`, `TRICC_TEST_VERSION`): fetches the
  project from dt-test and builds it, then the proposal and the version.

### 4. Phases

1. `platform.py`, CLI options, local-server tests (can be built against the fixture before the
   server side ships).
2. Live test against dt-test once tricc_platform#10 phase 2 is deployed.

---

## Open questions

None (decided on SwissTPH/tricc_platform#10).
