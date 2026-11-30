#!/usr/bin/env bash
# One-time setup for a capability package on npmjs (capabilities/README.md): publish the
# packages that are not on npm yet, then let .github/workflows/publish-capabilities.yml
# publish them by trusted publishing. Run it in a terminal as a `tricc` org member
# (`npm login` first); npm asks for 2FA, tick "skip for 5 minutes" on the first prompt.
# Usage: scripts/bootstrap-capabilities-npm.sh [strategy-id ...]   (default: all)
set -euo pipefail
cd "$(dirname "$0")/../capabilities"

ids=("$@")
[ ${#ids[@]} -gt 0 ] || ids=(xlsform xlsform-cdss xlsform-cht xlsform-cht-hf fhir opensrp html openmrs dhis2 spice)

for id in "${ids[@]}"; do
  name=$(node -p "require('./$id/package.json').name")
  version=$(node -p "require('./$id/package.json').version")
  if npm view "$name" version >/dev/null 2>&1; then
    echo "$name is already on npm"
  else
    echo "Publishing $name@$version"
    (cd "$id" && npm publish --access public)
  fi
  # Fails when the trust already exists: check with `npm trust list <name>`.
  npm trust github "$name" --repo SwissTPH/tricc --file publish-capabilities.yml --allow-publish -y \
    || echo "WARNING: no trust added for $name"
done
