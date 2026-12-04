#!/bin/sh
# Lint infra files: launchd plists (plutil) and shell scripts (sh -n). No-op until files exist.
set -eu
cd "$(dirname "$0")"
for f in launchd/*.plist; do [ -e "$f" ] && plutil -lint "$f"; done
for f in *.sh; do sh -n "$f"; done
sh -n langfuse/init.sh
ruby -e 'require "yaml"; YAML.parse_file("langfuse/docker-compose.yml"); text = File.read("langfuse/docker-compose.yml"); abort "missing Compose services" unless text.include?("  langfuse-web:") && text.include?("  postgres:")'
echo "infra ok"
