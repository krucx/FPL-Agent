#!/bin/sh
# Lint infra files: launchd plists (plutil) and shell scripts (sh -n). No-op until files exist.
set -eu
cd "$(dirname "$0")"
for f in launchd/*.plist; do [ -e "$f" ] && plutil -lint "$f"; done
for f in *.sh; do sh -n "$f"; done
echo "infra ok"
