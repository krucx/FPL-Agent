#!/bin/sh
# Lint infra files: launchd plists (plutil) and shell scripts (sh -n). No-op until files exist.
set -eu
cd "$(dirname "$0")"
for f in launchd/*.plist; do [ -e "$f" ] && plutil -lint "$f"; done
for f in *.sh; do sh -n "$f"; done
sh -n langfuse/init.sh
ruby -e 'require "yaml"; compose = YAML.load_file("langfuse/docker-compose.yml", aliases: true); abort "missing Compose services" unless compose.fetch("services").key?("langfuse-web") && compose.fetch("services").key?("postgres")'
echo "infra ok"
