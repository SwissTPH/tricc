<!-- rfc: slug=opensrp-library-elm -->

# OpenSRP package: ship the compiled ELM with each CQL Library, compiled by the push script

| Field             | Value |
| ----------------- | ----- |
| **Status**        | Implemented |
| **Branch target** | `feature/opensrp-library-elm` → `develop` |
| **Scope**         | `OpenSRPStrategy` package templates (`push-to-fhir.sh`, new `compile-cql.sh` and `CompileCql.java`, next to `compile-structuremap.sh` and `CompileStructureMap.java`) |
| **Related**       | `fix/20261208-pd-condition-identifier.md` (#170), `fix/20261207-cql-typed-populate-reads.md` (#166) |
| **RFC**           | #172 |

Valid status values: `Draft` → `Approved` → `Implemented` → `Superseded`.

---

## Part I — Business description

### The problem

The OpenSRP package uploads each CQL Library as CQL text only. The app (fhircore, cqf-fhir 3.8)
compiles a Library on the phone the first time it is used: about 8 seconds for the child Helper
of Global ALMANACH, about 2 seconds for the young infant one. The health worker waits at the
start of a consultation.

### What changes for an implementer

- `push-to-fhir.sh` compiles the CQL of every Library before uploading and sends both the CQL
  and the compiled form (ELM). The app reads the ELM as is and no longer compiles on the phone.
- A Library whose CQL does not compile stops the upload of that package, with the translator's
  messages, instead of failing later on the phone.
- Without Java and without docker the script warns and uploads the CQL only, as today.
  `SKIP_CQL_COMPILE=1` does the same on purpose.

### Out of scope

- Compiling in `tricc_oo` itself (no Java in the Python export).
- The CHT and ODK outputs.

---

## Part II — Technical specification

### 1. Design

- `templates/opensrp/CompileCql.java`: compiles every `library/*.cql` of the package to
  `<out>/<file stem>.elm.json` with `info.cqframework:cql-to-elm` 3.8.0. One `LibraryManager`
  whose source provider is the package's `library/` folder resolves includes (the Helper); files
  are matched by their `library "<name>" version '<v>'` declaration, since TRICC file names
  (`<form>-Helper.cql`) carry hyphens that `DefaultLibrarySourceProvider` reads as a version.
- Options are those of the app's engine (android-fhir `FhirOperator` with
  `EvaluationSettings.getDefault()`, i.e. cqf-fhir-cql 3.8 `CqlOptions.defaultOptions()`):
  `CqlCompilerOptions.defaultOptions()` (`EnableAnnotations`, `EnableLocators`,
  `DisableListDemotion`, `DisableListPromotion`) plus `SignatureLevel.All`, compatibility level
  1.5, error level Info. The engine compares them with the ELM's `CqlToElmInfo` annotation and
  recompiles on a mismatch. `FHIR_CQL_TRANSLATOR_VERSION` and `FHIR_CQL_OPTIONS` (comma list of
  option names and `signatureLevel=` / `compatibilityLevel=` / `errorLevel=`) override them.
- `templates/opensrp/compile-cql.sh <library dir> <out dir>`: resolves the compiler like
  `compile-structuremap.sh`: `FHIR_CQL_COMPILER_JAR`, `FHIR_CQL_COMPILER_CLASSPATH`, else the
  pinned Maven Central jars of cql-to-elm 3.8.0 cached in
  `~/.cache/tricc/cql-to-elm-compiler/<version>/`, with `CompileCql.java` built by `javac`
  (`JAVA_HOME` first) or run in the `eclipse-temurin:17-jdk` image. Exit 0 compiled, 1
  translation or setup error, 3 no Java and no docker.
- `push-to-fhir.sh`: before auth and any upload, runs `compile-cql.sh` once for the package
  (when `library/*.cql` exist and Libraries are not filtered out by `FHIR_RESOURCE_TYPES`).
  Each Library PUT then carries `{contentType: "application/elm+json", data: <base64>}` right
  after its `text/cql` content; the ELM is matched by library identifier = `Library.name`.
  `CQL_ELM_DIR` keeps the ELM; otherwise a temp dir is removed on exit.
- `OpenSRPStrategy._copy_push_scripts` copies the two new templates into each package.

### 2. Validation and errors

- A Library that does not translate: `E_CQL_COMPILE <file>: n error(s)` with `file:line:col`
  messages, then the push stops with exit 1 before anything is uploaded.
- No Java and no docker (exit 3): a warning, Libraries upload as CQL only.
- A failed jar download or a non-jar response stops with a message naming the URL.

### 3. Tests

- `tests/test_strategies/test_opensrp_strategy.py`:
  - `TestPushScriptCqlTemplates`: the package has `compile-cql.sh` (executable) and
    `CompileCql.java`; `push-to-fhir.sh` calls them.
  - `TestPushScriptWithoutJava`: no Java/docker → warning and CQL-only Libraries;
    `SKIP_CQL_COMPILE=1` → CQL only.
  - `TestPushScriptCompilesCql` (skipped without a JDK): the fever fixture's libraries compile,
    each Library body sent has `text/cql` then `application/elm+json` with the expected
    annotation; a broken CQL stops the upload with no PUT. The script runs against a fake
    `curl` that records PUT bodies; nothing is uploaded.
- End to end: Global ALMANACH (5 packages, 31 Libraries) compiles, every Library gets its ELM.

### 4. Phases

1. The push script compiles and uploads the ELM (this spec).

---

## Open questions

None.

## Decisions

- 2026-12-08: the compile options are the app's (`CqlOptions.defaultOptions()` of cqf-fhir-cql
  3.8), since a mismatch makes the engine recompile.
- 2026-12-08: approved by the user, with the translator pinned to cql-to-elm 3.8.0 so the ELM is
  read as is.
- 2026-12-08: includes are resolved by the `library` declaration of each file, not by file name
  (implementation; TRICC file names contain hyphens).
- 2026-12-09: the uploaded ELM is compacted: the annotated CQL source, `localId` and `locator`
  are dropped and only the `CqlToElmInfo` annotation is kept (the engine compares it). With
  annotations and locators the Global ALMANACH ELM was 39 MB for child + yi (14.5 MB for the
  child Helper); the app downloads all Libraries in one bundle and ran out of memory. Compacted:
  2.9 MB. `CQL_ELM_DIR` still keeps the full ELM.
