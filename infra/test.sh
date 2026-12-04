#!/bin/sh
# Lint infra files: launchd plists (plutil) and shell scripts (sh -n). No-op until files exist.
set -eu
cd "$(dirname "$0")"
for f in launchd/*.plist; do [ -e "$f" ] && plutil -lint "$f"; done
for f in *.sh; do sh -n "$f"; done
python3 -m py_compile notify-host.py
sh -n langfuse/init.sh
ruby -e 'require "yaml"; YAML.parse_file("langfuse/docker-compose.yml"); text = File.read("langfuse/docker-compose.yml"); abort "missing Compose services" unless text.include?("  langfuse-web:") && text.include?("  postgres:")'
if command -v docker >/dev/null 2>&1; then
  created_langfuse_env=false
  if [ ! -e langfuse/.env ]; then
    cat > langfuse/.env <<'EOF'
DATABASE_URL=postgresql://postgres:compose-test-only@postgres:5432/postgres
POSTGRES_PASSWORD=compose-test-only
SALT=compose-test-only
ENCRYPTION_KEY=compose-test-only
NEXTAUTH_SECRET=compose-test-only
CLICKHOUSE_PASSWORD=compose-test-only
REDIS_AUTH=compose-test-only
MINIO_ROOT_PASSWORD=compose-test-only
LANGFUSE_S3_EVENT_UPLOAD_SECRET_ACCESS_KEY=compose-test-only
LANGFUSE_S3_MEDIA_UPLOAD_SECRET_ACCESS_KEY=compose-test-only
LANGFUSE_S3_BATCH_EXPORT_SECRET_ACCESS_KEY=compose-test-only
EOF
    created_langfuse_env=true
  fi
  FPL_DATA_DIR=/tmp/fpl-test-data FPL_CREDENTIAL_FILE=/tmp/fpl-test-secret LANGFUSE_PUBLIC_KEY=pk-test \
    LANGFUSE_SECRET_KEY=sk-test LANGFUSE_AUTH_B64=cGstdGVzdDpzay10ZXN0 \
    docker compose -f ../compose.yaml config --quiet
  if [ "$created_langfuse_env" = true ]; then rm -f langfuse/.env; fi
fi
grep -q 'FPL_DRY_RUN: "1"' ../compose.yaml
grep -q '127.0.0.1:' ../compose.yaml
grep -q 'FPL_CREDENTIAL_FILE' ../compose.yaml
grep -q 'FPL_NOTIFICATION_QUEUE_DIR' ../compose.yaml
grep -q '^data$' ../.dockerignore
echo "infra ok"
