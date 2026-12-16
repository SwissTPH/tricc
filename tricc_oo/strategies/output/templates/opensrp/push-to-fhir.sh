#!/usr/bin/env bash
# Push TRICC OpenSRPStrategy JSON output to a FHIR R4 server (gateway or HAPI).
#
# This file is copied into the export directory by OpenSRPStrategy. Run from the
# package root (the folder that contains questionnaire/, plan-definition/, …)
# or pass CONTENT_DIR.
#
# Usage:
#   # .env is seeded once from env.fhir.example if missing; edit URL / APP_ID
#   # put KEYCLOAK_CLIENT_SECRET / passwords in .secrets (gitignored)
#   ./push-to-fhir.sh
#   ./push-to-fhir.sh /path/to/export/<form_id>
#   DRY_RUN=1 ./push-to-fhir.sh
#   SKIP_AUTH=1 FHIR_BASE_URL=http://localhost:8082/fhir ./push-to-fhir.sh
#   SKIP_CQL_COMPILE=1 ./push-to-fhir.sh      # upload the Libraries as CQL text only
#   APP_ID=bkm RETAG=1 ./push-to-fhir.sh      # publish this export for another app
#
# Env (see env.fhir.example): FHIR_BASE_URL, APP_ID, RETAG, KEYCLOAK_*, SKIP_AUTH, …
# A variable set in the environment wins over .env / .secrets.
#
# APP_ID: the app id(s) the package is for, comma-separated; the gateway App-Id header uses
# the first. RETAG=1 replaces the https://smartregister.org/app-id meta.tag of every resource by
# APP_ID before the PUT; without it, a package not tagged for APP_ID gets a warning
# (feature/20261216-opensrp-app-id.md).
#
# CQL Libraries: library/*.cql is compiled once to ELM (compile-cql.sh: cql-to-elm with the
# app engine's options) and each Library is PUT with an application/elm+json content after its
# text/cql one, so the app does not compile the CQL on the phone. A CQL translation error stops
# the upload; with no Java and no docker the Libraries go up as CQL only, with a warning.
# CQL_ELM_DIR=<dir> keeps the compiled ELM there; DRY_RUN=1 SKIP_AUTH=1 compiles without upload.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONTENT_DIR="${1:-$SCRIPT_DIR}"

# ---------------------------------------------------------------------------
# Load .env / .secrets; a variable already set in the environment wins over them
# ---------------------------------------------------------------------------
declare -A PRESET_ENV=()
for _k in $(compgen -e); do
  PRESET_ENV[$_k]="${!_k}"
done
load_env_file() {
  local f="$1"
  [[ -f "$f" ]] || return 0
  # shellcheck disable=SC1090
  set -a
  # shellcheck source=/dev/null
  source "$f"
  set +a
  echo "loaded $f"
}

# Prefer secrets next to the script, then CWD
load_env_file "$SCRIPT_DIR/.env"
load_env_file "$SCRIPT_DIR/.secrets"
load_env_file "$CONTENT_DIR/.env"
load_env_file "$CONTENT_DIR/.secrets"
load_env_file "${PWD}/.env"
load_env_file "${PWD}/.secrets"
# Monorepo openSRP-fhircore convenience
if [[ -f "$SCRIPT_DIR/../../../../.env" ]]; then
  load_env_file "$SCRIPT_DIR/../../../../.env"
fi
for _k in "${!PRESET_ENV[@]}"; do
  if [[ "${!_k-}" != "${PRESET_ENV[$_k]}" ]]; then
    export "$_k=${PRESET_ENV[$_k]}"
  fi
done
unset _k PRESET_ENV

FHIR_BASE_URL="${FHIR_BASE_URL:-${FHIR:-http://localhost:8082/fhir}}"
FHIR_BASE_URL="${FHIR_BASE_URL%/}"
APP_ID="${APP_ID:-cdss}"
APP_ID="$(echo "$APP_ID" | tr -d '[:space:]')"
APP_ID_HEADER="${APP_ID%%,*}"
RETAG="${RETAG:-0}"
if [[ ! "$APP_ID" =~ ^[A-Za-z0-9._-]+(,[A-Za-z0-9._-]+)*$ ]]; then
  echo "ERROR: E_OPENSRP_APP_ID — APP_ID '$APP_ID' is not a comma-separated list of app ids" >&2
  exit 1
fi
SKIP_AUTH="${SKIP_AUTH:-0}"
DRY_RUN="${DRY_RUN:-0}"
KEYCLOAK_BASE_URL="${KEYCLOAK_BASE_URL:-${KEYCLOAK:-}}"
KEYCLOAK_REALM="${KEYCLOAK_REALM:-opensrp}"
KEYCLOAK_CLIENT_ID="${KEYCLOAK_CLIENT_ID:-fhir-core-client}"
KEYCLOAK_CLIENT_SECRET="${KEYCLOAK_CLIENT_SECRET:-}"
KEYCLOAK_USER="${KEYCLOAK_USER:-demo}"
KEYCLOAK_PASSWORD="${KEYCLOAK_PASSWORD:-demo}"
FHIR_ACCESS_TOKEN="${FHIR_ACCESS_TOKEN:-}"
FHIR_RESOURCE_TYPES="${FHIR_RESOURCE_TYPES:-}"
SKIP_CQL_COMPILE="${SKIP_CQL_COMPILE:-0}"
CQL_ELM_DIR="${CQL_ELM_DIR:-}"

# Curl insecure optional (self-signed)
CURL_OPTS=(-sS)
if [[ "${CURL_INSECURE:-0}" == "1" ]]; then
  CURL_OPTS+=(-k)
fi

echo "=== push TRICC OpenSRP package ==="
echo "CONTENT_DIR=$CONTENT_DIR"
echo "FHIR_BASE_URL=$FHIR_BASE_URL"
echo "APP_ID=$APP_ID RETAG=$RETAG"
echo "SKIP_AUTH=$SKIP_AUTH DRY_RUN=$DRY_RUN SKIP_CQL_COMPILE=$SKIP_CQL_COMPILE"

# Optional type filter
type_allowed() {
  local rt="$1"
  [[ -z "$FHIR_RESOURCE_TYPES" ]] && return 0
  local IFS=','
  for t in $FHIR_RESOURCE_TYPES; do
    [[ "$(echo "$t" | tr -d '[:space:]')" == "$rt" ]] && return 0
  done
  return 1
}

# ---------------------------------------------------------------------------
# Compile CQL → ELM once, before auth and any upload (fails fast)
# ---------------------------------------------------------------------------
# ELM_DIR stays empty when the Libraries go up as CQL only.
ELM_DIR=""
ELM_TMP=""
cleanup_elm() {
  if [[ -n "$ELM_TMP" ]]; then
    rm -rf "$ELM_TMP"
  fi
}
trap cleanup_elm EXIT
COMPILE_CQL="${SCRIPT_DIR}/compile-cql.sh"
# The library/ folders of the package: CONTENT_DIR is the package folder or the export folder
# above it (CodeSystems at the top, the package with library/ one level down).
CQL_LIB_DIRS=()
while IFS= read -r d; do
  compgen -G "$d/*.cql" >/dev/null && CQL_LIB_DIRS+=("$d")
done < <(find "$CONTENT_DIR" -maxdepth 3 -type d -name library 2>/dev/null | sort)
if [[ "$SKIP_CQL_COMPILE" == "1" ]]; then
  echo "=== CQL → ELM skipped (SKIP_CQL_COMPILE=1): Libraries upload as CQL only ==="
elif ! type_allowed Library; then
  :
elif [[ ${#CQL_LIB_DIRS[@]} -eq 0 ]]; then
  echo "=== CQL → ELM: no library/*.cql under $CONTENT_DIR ==="
else
  if [[ ! -f "$COMPILE_CQL" ]]; then
    echo "ERROR: $COMPILE_CQL missing — re-export with OpenSRPStrategy, or SKIP_CQL_COMPILE=1" >&2
    exit 1
  fi
  if [[ -n "$CQL_ELM_DIR" ]]; then
    mkdir -p "$CQL_ELM_DIR"
    ELM_OUT="$CQL_ELM_DIR"
  else
    ELM_TMP="$(mktemp -d)"
    ELM_OUT="$ELM_TMP"
  fi
  for lib_dir in "${CQL_LIB_DIRS[@]}"; do
    echo "=== CQL → ELM (compile-cql.sh $lib_dir) ==="
    set +e
    bash "$COMPILE_CQL" "$lib_dir" "$ELM_OUT"
    rc=$?
    set -e
    if [[ $rc -eq 0 ]]; then
      ELM_DIR="$ELM_OUT"
    elif [[ $rc -eq 3 ]]; then
      echo "WARN: CQL not compiled (no Java, no docker): Libraries upload as CQL only;" >&2
      echo "  the app compiles them on first use" >&2
      ELM_DIR=""
      break
    else
      echo "ERROR: E_CQL_COMPILE — CQL → ELM failed for $lib_dir (translator messages above);" >&2
      echo "  nothing uploaded. Fix the CQL, or SKIP_CQL_COMPILE=1 to upload CQL only." >&2
      exit 1
    fi
  done
fi

# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------
AUTH_HDR=()
if [[ "$SKIP_AUTH" != "1" ]]; then
  if [[ -z "$FHIR_ACCESS_TOKEN" ]]; then
    if [[ -z "$KEYCLOAK_BASE_URL" ]]; then
      echo "ERROR: KEYCLOAK_BASE_URL (or KEYCLOAK) required when SKIP_AUTH=0 and FHIR_ACCESS_TOKEN unset" >&2
      exit 1
    fi
    if [[ -z "$KEYCLOAK_CLIENT_SECRET" ]]; then
      echo "ERROR: KEYCLOAK_CLIENT_SECRET required (set in .secrets)" >&2
      exit 1
    fi
    TOKEN_URL="${KEYCLOAK_BASE_URL%/}/realms/${KEYCLOAK_REALM}/protocol/openid-connect/token"
    echo "=== token ($KEYCLOAK_USER @ $TOKEN_URL) ==="
    FHIR_ACCESS_TOKEN=$(
      curl "${CURL_OPTS[@]}" -X POST "$TOKEN_URL" \
        -H 'Content-Type: application/x-www-form-urlencoded' \
        -d "grant_type=password" \
        -d "client_id=${KEYCLOAK_CLIENT_ID}" \
        -d "client_secret=${KEYCLOAK_CLIENT_SECRET}" \
        -d "username=${KEYCLOAK_USER}" \
        -d "password=${KEYCLOAK_PASSWORD}" |
        python3 -c 'import sys,json; d=json.load(sys.stdin); print(d.get("access_token") or sys.exit("no access_token: "+json.dumps(d)))'
    )
  fi
  AUTH_HDR=(-H "Authorization: Bearer ${FHIR_ACCESS_TOKEN}" -H "App-Id: ${APP_ID_HEADER}")
fi

# ---------------------------------------------------------------------------
# Discover FHIR JSON resources under CONTENT_DIR
# ---------------------------------------------------------------------------
# Filenames are human-readable (PlanDefinition-demo-….json). REST addressing
# ALWAYS uses the JSON ``id`` field (UUID), never the filename stem.
# Skip: fsh/, contract/ (tooling metadata; Basic often 403 on gateways),
# non-FHIR json, env files
mapfile -t FILES < <(
  find "$CONTENT_DIR" -type f -name '*.json' \
    ! -path '*/fsh/*' \
    ! -path '*/contract/*' \
    ! -name 'env.fhir.example' \
    ! -name '*.elm.json' \
    ! -name 'resource-ids.json' \
    ! -name 'related-person-contract.json' \
    ! -name '.secrets' \
    ! -name '.env' |
    sort
)

if [[ ${#FILES[@]} -eq 0 ]]; then
  echo "ERROR: no JSON files under $CONTENT_DIR" >&2
  exit 1
fi

# Parse resourceType + id from JSON body (not from filename).
# FHIR id = [A-Za-z0-9.-]{1,64}  — underscores are rejected by HAPI (HAPI-0521)
read_fhir_meta() {
  python3 - "$1" <<'PY'
import json, re, sys
path = sys.argv[1]
try:
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
except Exception:
    sys.exit(1)
if not isinstance(d, dict):
    sys.exit(1)
rt = d.get("resourceType")
rid = d.get("id")
if not rt or not rid:
    sys.exit(1)
# Skip non-deployable / gateway-unfriendly types by default
if rt in {"Basic"}:
    sys.exit(1)
if not re.match(r"^[A-Za-z0-9.\-]{1,64}$", str(rid)):
    print(
        f"INVALID_ID\t{rt}\t{rid}\t{path}",
        file=sys.stderr,
    )
    sys.exit(2)
# filename is informational only
print(f"{rt}\t{rid}")
PY
}

# Prefer non-Composition first, Composition last (gateway ACL often needs Composition
# present; when bootstrapping via HAPI, order matters less)
declare -a ORDERED=()
declare -a COMPOSITIONS=()
INVALID_IDS=0

for f in "${FILES[@]}"; do
  # Capture stderr for invalid-id diagnostics
  meta_err=$(mktemp)
  set +e
  meta=$(read_fhir_meta "$f" 2>"$meta_err")
  rc=$?
  set -e
  if [[ $rc -eq 2 ]]; then
    cat "$meta_err" >&2
    echo "  → re-export with current OpenSRPStrategy (resource id must be a valid FHIR id / UUID)" >&2
    INVALID_IDS=1
    rm -f "$meta_err"
    continue
  fi
  rm -f "$meta_err"
  [[ $rc -eq 0 ]] || continue
  rt="${meta%%$'\t'*}"
  # rid from meta is only for ordering/display; put_one re-reads JSON id
  type_allowed "$rt" || continue
  if [[ "$rt" == "Composition" ]]; then
    COMPOSITIONS+=("$f")
  else
    ORDERED+=("$f")
  fi
done
ORDERED+=("${COMPOSITIONS[@]}")

if [[ "$INVALID_IDS" -ne 0 ]]; then
  echo "ERROR: one or more resources have invalid FHIR ids (HAPI-0521). Fix export and retry." >&2
  exit 1
fi

if [[ ${#ORDERED[@]} -eq 0 ]]; then
  echo "ERROR: no FHIR resources (resourceType+id) found under $CONTENT_DIR" >&2
  exit 1
fi

# A package not tagged for APP_ID uploads fine but never reaches the app: say so
if [[ "$RETAG" != "1" ]]; then
  python3 - "$APP_ID" "${ORDERED[@]}" <<'PY' || true
import json, sys
system = "https://smartregister.org/app-id"
wanted = [a for a in sys.argv[1].split(",") if a]
found, missing = set(), 0
for path in sys.argv[2:]:
    try:
        with open(path, encoding="utf-8") as f:
            tags = ((json.load(f).get("meta") or {}).get("tag")) or []
    except (OSError, ValueError, AttributeError):
        continue
    codes = {t.get("code") for t in tags if isinstance(t, dict) and t.get("system") == system}
    found |= codes
    if not set(wanted) <= codes:
        missing += 1
if missing:
    print(
        f"WARN: {missing} resource(s) are not tagged for APP_ID={','.join(wanted)} "
        f"(package tags: {','.join(sorted(c for c in found if c)) or 'none'}); the app will not see them.\n"
        "  Re-export with --app-id / tricc.yaml outputs.opensrp.app_id, or RETAG=1 to re-tag at upload.",
        file=sys.stderr,
    )
PY
fi

echo "=== uploading ${#ORDERED[@]} resources (URL uses JSON id, not filename) ==="

COMPILE_SM="${SCRIPT_DIR}/compile-structuremap.sh"
if [[ ! -x "$COMPILE_SM" && -f "$COMPILE_SM" ]]; then
  chmod +x "$COMPILE_SM" || true
fi

# Overlay identity (id/url/meta/…) from the export JSON onto HAPI-compiled groups.
merge_compiled_structuremap() {
  python3 - "$1" "$2" "$3" <<'PY'
import json, sys
shell_path, compiled_path, out_path = sys.argv[1], sys.argv[2], sys.argv[3]
with open(shell_path, encoding="utf-8") as f:
    shell = json.load(f)
with open(compiled_path, encoding="utf-8") as f:
    compiled = json.load(f)
if compiled.get("resourceType") != "StructureMap":
    sys.exit("compiled output is not a StructureMap")
groups = compiled.get("group") or []
if not groups:
    sys.exit("compiled StructureMap has no group[]")
for key in (
    "id",
    "url",
    "name",
    "title",
    "version",
    "status",
    "description",
    "meta",
    "extension",
    "text",
):
    if key in shell:
        compiled[key] = shell[key]
compiled["resourceType"] = "StructureMap"
with open(out_path, "w", encoding="utf-8") as f:
    json.dump(compiled, f, indent=2, ensure_ascii=False)
    f.write("\n")
print(
    f"groups={len(groups)} topRules={len(groups[0].get('rule') or [])}",
    file=sys.stderr,
)
PY
}

structuremap_payload() {
  # If a sibling .map exists, compile it. Never PUT the TRicc JSON stub.
  local file="$1"
  local mapfile="${file%.json}.map"
  if [[ "${file##*.}" != "json" ]]; then
    echo "$file"
    return 0
  fi
  if [[ ! -f "$mapfile" ]]; then
    echo "$file"
    return 0
  fi
  if [[ ! -x "$COMPILE_SM" ]]; then
    echo "ERROR: $mapfile exists but compile-structuremap.sh is missing/not executable" >&2
    return 1
  fi
  local compiled merged
  compiled="$(mktemp)"
  merged="$(mktemp)"
  echo "  compile FML ← ${mapfile#$CONTENT_DIR/}" >&2
  if ! "$COMPILE_SM" "$mapfile" "$compiled"; then
    rm -f "$compiled" "$merged"
    echo "ERROR: HAPI FML compile failed for $mapfile (refusing to upload stub JSON)" >&2
    return 1
  fi
  if ! merge_compiled_structuremap "$file" "$compiled" "$merged"; then
    rm -f "$compiled" "$merged"
    echo "ERROR: could not merge compiled StructureMap with $file" >&2
    return 1
  fi
  rm -f "$compiled"
  # stdout is captured as the curl payload path — only the file path
  printf '%s\n' "$merged"
}

# Add the compiled ELM, compacted (no annotated source, localId or locator), to a Library:
# {contentType: application/elm+json, data: base64} right
# after its text/cql content. The ELM file is found by library identifier (= Library.name),
# else by the .cql file stem.
library_payload() {
  local file="$1"
  local out
  out="$(mktemp)"
  if ! python3 - "$file" "$ELM_DIR" "$out" <<'PY'; then
import base64, json, os, sys
lib_path, elm_dir, out_path = sys.argv[1], sys.argv[2], sys.argv[3]
with open(lib_path, encoding="utf-8") as f:
    lib = json.load(f)
by_name = {}
for fn in sorted(os.listdir(elm_dir)):
    if not fn.endswith(".elm.json"):
        continue
    p = os.path.join(elm_dir, fn)
    by_name.setdefault(fn[: -len(".elm.json")], p)
    try:
        with open(p, encoding="utf-8") as f:
            by_name[json.load(f)["library"]["identifier"]["id"]] = p
    except (OSError, ValueError, KeyError, TypeError):
        pass
name = lib.get("name") or ""
elm_path = by_name.get(name)
if not elm_path:
    sys.exit(f"no compiled ELM for Library name={name!r} in {elm_dir}")


def compact(node, top=False):
    # Drop what only the editor and error messages use (the annotated CQL source, localId,
    # locator): about 90 % of the ELM. Keep the CqlToElmInfo annotation, which the engine
    # compares with its own options to decide whether to reuse the ELM.
    if isinstance(node, list):
        return [compact(n) for n in node]
    if not isinstance(node, dict):
        return node
    out = {}
    for k, v in node.items():
        if k in ("localId", "locator"):
            continue
        if k == "annotation":
            info = [a for a in v if top and isinstance(a, dict) and a.get("type") == "CqlToElmInfo"]
            if info:
                out[k] = info
            continue
        out[k] = compact(v)
    return out


with open(elm_path, encoding="utf-8") as f:
    doc = json.load(f)
doc["library"] = compact(doc["library"], top=True)
elm = base64.b64encode(json.dumps(doc, separators=(",", ":")).encode("utf-8")).decode("ascii")
content = [c for c in lib.get("content") or [] if c.get("contentType") != "application/elm+json"]
at = next((i + 1 for i, c in enumerate(content) if c.get("contentType") == "text/cql"), len(content))
content.insert(at, {"contentType": "application/elm+json", "data": elm})
lib["content"] = content
with open(out_path, "w", encoding="utf-8") as f:
    json.dump(lib, f, indent=2, ensure_ascii=False)
    f.write("\n")
print(f"  ELM ← {os.path.basename(elm_path)}", file=sys.stderr)
PY
    rm -f "$out"
    echo "ERROR: could not add the ELM to $file" >&2
    return 1
  fi
  printf '%s\n' "$out"
}

# Replace the app-id meta.tag Codings of a resource by one per APP_ID (RETAG=1). Prints the
# path of the re-tagged copy.
retag_payload() {
  local file="$1"
  local out
  out="$(mktemp)"
  if ! python3 - "$file" "$APP_ID" "$out" <<'PY'; then
import json, sys
src, app_ids, out_path = sys.argv[1], sys.argv[2], sys.argv[3]
system = "https://smartregister.org/app-id"
with open(src, encoding="utf-8") as f:
    res = json.load(f)
meta = res.get("meta") if isinstance(res.get("meta"), dict) else {}
tags = [t for t in meta.get("tag") or [] if not (isinstance(t, dict) and t.get("system") == system)]
tags += [{"system": system, "code": a, "display": f"{a} application package"} for a in app_ids.split(",") if a]
meta["tag"] = tags
res["meta"] = meta
with open(out_path, "w", encoding="utf-8") as f:
    json.dump(res, f, indent=2, ensure_ascii=False)
    f.write("\n")
PY
    rm -f "$out"
    echo "ERROR: could not re-tag $file" >&2
    return 1
  fi
  printf '%s\n' "$out"
}

put_one() {
  # Always re-read resourceType + id from the JSON body for the REST URL.
  # Package filenames are human-readable and must not drive PUT paths.
  local file="$1"
  local meta rt rid url code
  meta=$(read_fhir_meta "$file") || {
    echo "  SKIP (not a FHIR resource with id): ${file#$CONTENT_DIR/}" >&2
    return 1
  }
  rt="${meta%%$'\t'*}"
  rid="${meta#*$'\t'}"
  url="${FHIR_BASE_URL}/${rt}/${rid}"
  echo "PUT ${rt}/${rid}  ← ${file#$CONTENT_DIR/}"
  local payload="$file"
  local cleanup=""
  if [[ "$rt" == "StructureMap" ]]; then
    payload="$(structuremap_payload "$file")" || return 1
    if [[ "$payload" != "$file" ]]; then
      cleanup="$payload"
    fi
  elif [[ "$rt" == "Library" && -n "$ELM_DIR" ]]; then
    payload="$(library_payload "$file")" || return 1
    cleanup="$payload"
  fi
  if [[ "$RETAG" == "1" ]]; then
    local retagged
    retagged="$(retag_payload "$payload")" || { rm -f "$cleanup"; return 1; }
    rm -f "$cleanup"
    payload="$retagged"
    cleanup="$retagged"
  fi
  if [[ "$DRY_RUN" == "1" ]]; then
    rm -f "$cleanup"
    return 0
  fi
  code=$(
    curl "${CURL_OPTS[@]}" -o /tmp/tricc-fhir-push-body.$$ -w '%{http_code}' \
      -X PUT "$url" \
      "${AUTH_HDR[@]}" \
      -H 'Content-Type: application/fhir+json' \
      --data-binary @"$payload"
  ) || true
  rm -f "$cleanup"
  if [[ "$code" =~ ^2 ]]; then
    echo "  OK $code"
  else
    echo "  FAIL HTTP $code" >&2
    head -c 500 /tmp/tricc-fhir-push-body.$$ >&2 || true
    echo >&2
    rm -f /tmp/tricc-fhir-push-body.$$
    return 1
  fi
  rm -f /tmp/tricc-fhir-push-body.$$
}

FAIL=0
for file in "${ORDERED[@]}"; do
  if ! put_one "$file"; then
    FAIL=1
  fi
done

if [[ "$FAIL" -ne 0 ]]; then
  echo "=== finished with errors ===" >&2
  exit 1
fi
echo "=== done ==="
