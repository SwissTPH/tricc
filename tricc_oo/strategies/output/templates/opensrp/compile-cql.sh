#!/usr/bin/env bash
# Compile the CQL Libraries of a TRICC OpenSRP package to ELM JSON (cql-to-elm).
#
# Usage:
#   ./compile-cql.sh <library dir> <out dir>
#
# Writes <out dir>/<name>.elm.json for every <library dir>/<name>.cql. Includes between the
# package libraries (the Helper) are resolved from <library dir>.
#
# The translator and its options match the app's CQL engine (android-fhir FhirOperator,
# cqf-fhir-cql 3.8 CqlOptions.defaultOptions()); the engine recompiles ELM made with other
# options. Override only when the app changes:
#   FHIR_CQL_TRANSLATOR_VERSION   info.cqframework version (default 3.8.0; the other jars
#                                 stay those of 3.8 — use FHIR_CQL_COMPILER_CLASSPATH for
#                                 a translator with other dependencies)
#   FHIR_CQL_OPTIONS              comma list, replaces the default
#                                 EnableAnnotations,EnableLocators,DisableListDemotion,
#                                 DisableListPromotion,signatureLevel=All,
#                                 compatibilityLevel=1.5,errorLevel=Info
#
# Resolution order for the compiler:
#   1. FHIR_CQL_COMPILER_JAR          — runnable jar taking <library dir> <out dir> [options]
#   2. FHIR_CQL_COMPILER_CLASSPATH    — CompileCql class + cql-to-elm jars
#   3. Cached Maven jars + CompileCql.java (javac, or docker eclipse-temurin)
#
# Exit 0: every library compiled. 1: a library did not translate (E_CQL_COMPILE, messages on
# stderr) or the compiler could not be set up. 2: usage. 3: no Java and no docker.

set -euo pipefail

LIB_DIR="${1:-}"
OUT_DIR="${2:-}"
if [[ -z "$LIB_DIR" || -z "$OUT_DIR" || ! -d "$LIB_DIR" ]]; then
  echo "Usage: $0 <library dir> <out dir>" >&2
  exit 2
fi
LIB_DIR="$(cd "$LIB_DIR" && pwd)"
mkdir -p "$OUT_DIR"
OUT_DIR="$(cd "$OUT_DIR" && pwd)"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JAVA_SRC="${COMPILE_CQL_JAVA:-$SCRIPT_DIR/CompileCql.java}"
CQL_VER="${FHIR_CQL_TRANSLATOR_VERSION:-3.8.0}"
CQL_OPTIONS="${FHIR_CQL_OPTIONS:-}"
CACHE_ROOT="${FHIR_CQL_COMPILER_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/tricc/cql-to-elm-compiler}"
CACHE_DIR="$CACHE_ROOT/$CQL_VER"
MAVEN_BASE="${FHIR_CQL_MAVEN_BASE:-${FHIR_SM_MAVEN_BASE:-https://repo1.maven.org/maven2}}"
DOCKER_IMAGE="${FHIR_CQL_COMPILER_IMAGE:-${FHIR_SM_COMPILER_IMAGE:-eclipse-temurin:17-jdk}}"

# Host JDK: JAVA_HOME first, then PATH.
JAVA_BIN=""
JAVAC_BIN=""
if [[ -n "${JAVA_HOME:-}" && -x "$JAVA_HOME/bin/java" ]]; then
  JAVA_BIN="$JAVA_HOME/bin/java"
  [[ -x "$JAVA_HOME/bin/javac" ]] && JAVAC_BIN="$JAVA_HOME/bin/javac"
fi
[[ -z "$JAVA_BIN" ]] && JAVA_BIN="$(command -v java || true)"
[[ -z "$JAVAC_BIN" ]] && JAVAC_BIN="$(command -v javac || true)"
DOCKER_BIN="$(command -v docker || true)"

no_toolchain() {
  echo "WARN: no Java and no docker — cannot compile CQL to ELM" >&2
  echo "  install a JDK 17+ or docker, or set FHIR_CQL_COMPILER_JAR / FHIR_CQL_COMPILER_CLASSPATH" >&2
  exit 3
}

if [[ -n "${FHIR_CQL_COMPILER_JAR:-}" ]]; then
  [[ -n "$JAVA_BIN" ]] || no_toolchain
  exec "$JAVA_BIN" -jar "$FHIR_CQL_COMPILER_JAR" "$LIB_DIR" "$OUT_DIR" "$CQL_OPTIONS"
fi

if [[ -n "${FHIR_CQL_COMPILER_CLASSPATH:-}" ]]; then
  [[ -n "$JAVA_BIN" ]] || no_toolchain
  exec "$JAVA_BIN" -cp "$FHIR_CQL_COMPILER_CLASSPATH" CompileCql "$LIB_DIR" "$OUT_DIR" "$CQL_OPTIONS"
fi

if [[ -z "$JAVA_BIN" && -z "$DOCKER_BIN" ]]; then
  no_toolchain
fi
if [[ -z "$JAVAC_BIN" && -z "$DOCKER_BIN" ]]; then
  echo "WARN: java found but no javac (and no docker) to build CompileCql.java" >&2
  no_toolchain
fi
if [[ ! -f "$JAVA_SRC" ]]; then
  echo "ERROR: CompileCql.java not found at $JAVA_SRC" >&2
  exit 1
fi

mkdir -p "$CACHE_DIR"

download_jar() {
  local rel="$1"
  local dest="$CACHE_DIR/$(basename "$rel")"
  if [[ -f "$dest" ]]; then
    return 0
  fi
  echo "fetch $rel" >&2
  if ! curl -fsSL "$MAVEN_BASE/$rel" -o "$dest.partial"; then
    rm -f "$dest.partial"
    echo "ERROR: could not download $MAVEN_BASE/$rel" >&2
    echo "  set FHIR_CQL_MAVEN_BASE to a reachable mirror, or SKIP_CQL_COMPILE=1 to upload CQL only" >&2
    exit 1
  fi
  if [[ "$(head -c 2 "$dest.partial")" != "PK" ]]; then
    rm -f "$dest.partial"
    echo "ERROR: $MAVEN_BASE/$rel is not a jar" >&2
    exit 1
  fi
  mv "$dest.partial" "$dest"
}

# cql-to-elm and its runtime dependencies (POMs of info.cqframework 3.8.0).
for a in cql model elm cql-to-elm quick elm-jackson model-jackson; do
  download_jar "info/cqframework/$a/$CQL_VER/$a-$CQL_VER.jar"
done
download_jar "org/antlr/antlr4-runtime/4.13.1/antlr4-runtime-4.13.1.jar"
download_jar "org/fhir/ucum/1.0.8/ucum-1.0.8.jar"
download_jar "jakarta/xml/bind/jakarta.xml.bind-api/4.0.1/jakarta.xml.bind-api-4.0.1.jar"
download_jar "jakarta/activation/jakarta.activation-api/2.1.2/jakarta.activation-api-2.1.2.jar"
download_jar "codes/rafael/jaxb2_commons/jaxb2-basics-runtime/3.0.0/jaxb2-basics-runtime-3.0.0.jar"
download_jar "org/apache/commons/commons-text/1.10.0/commons-text-1.10.0.jar"
download_jar "org/apache/commons/commons-lang3/3.12.0/commons-lang3-3.12.0.jar"
download_jar "org/slf4j/slf4j-api/1.7.36/slf4j-api-1.7.36.jar"
download_jar "org/slf4j/slf4j-nop/1.7.36/slf4j-nop-1.7.36.jar"
for a in jackson-core jackson-databind jackson-annotations; do
  download_jar "com/fasterxml/jackson/core/$a/2.16.1/$a-2.16.1.jar"
done
download_jar "com/fasterxml/jackson/dataformat/jackson-dataformat-xml/2.16.1/jackson-dataformat-xml-2.16.1.jar"
download_jar \
  "com/fasterxml/jackson/module/jackson-module-jakarta-xmlbind-annotations/2.16.1/jackson-module-jakarta-xmlbind-annotations-2.16.1.jar"
download_jar "com/fasterxml/woodstox/woodstox-core/6.5.1/woodstox-core-6.5.1.jar"
download_jar "org/codehaus/woodstox/stax2-api/4.2.1/stax2-api-4.2.1.jar"

# Explicit classpath — javac wildcards + SELinux docker mounts are unreliable.
build_cp() {
  local prefix="$1"
  local cp="$prefix"
  local f
  for f in "$CACHE_DIR"/*.jar; do
    [[ -f "$f" ]] || continue
    cp="$cp:$prefix/$(basename "$f")"
  done
  printf '%s' "$cp"
}

# Rebuild when the package's CompileCql.java differs from the one the class was built from.
CLASS_FILE="$CACHE_DIR/CompileCql.class"
BUILT_SRC="$CACHE_DIR/CompileCql.java"
if [[ ! -f "$CLASS_FILE" || ! -f "$BUILT_SRC" ]] || ! cmp -s "$JAVA_SRC" "$BUILT_SRC"; then
  cp "$JAVA_SRC" "$BUILT_SRC"
  rm -f "$CLASS_FILE"
  if [[ -n "$JAVAC_BIN" ]]; then
    "$JAVAC_BIN" --release 11 -nowarn -cp "$(build_cp "$CACHE_DIR")" -d "$CACHE_DIR" "$BUILT_SRC"
  else
    # :z relabels for Fedora/RHEL SELinux so the container can read the cache.
    "$DOCKER_BIN" run --rm \
      --user "$(id -u):$(id -g)" \
      -e HOME=/tmp \
      -v "$CACHE_DIR:/cache:z" \
      -w /cache \
      "$DOCKER_IMAGE" \
      javac --release 11 -nowarn -cp "$(build_cp /cache)" -d /cache /cache/CompileCql.java
  fi
fi

if [[ -n "$JAVA_BIN" ]]; then
  exec "$JAVA_BIN" -cp "$(build_cp "$CACHE_DIR")" CompileCql "$LIB_DIR" "$OUT_DIR" "$CQL_OPTIONS"
fi
exec "$DOCKER_BIN" run --rm \
  --user "$(id -u):$(id -g)" \
  -e HOME=/tmp \
  -v "$CACHE_DIR:/cache:ro,z" \
  -v "$LIB_DIR:/library:ro,z" \
  -v "$OUT_DIR:/out:z" \
  "$DOCKER_IMAGE" \
  java -cp "$(build_cp /cache)" CompileCql /library /out "$CQL_OPTIONS"
