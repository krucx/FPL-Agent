#!/bin/sh
set -eu
cd "$(dirname "$0")"

if [ -e .env ]; then
  echo "infra/langfuse/.env already exists; leaving it unchanged"
  exit 0
fi
command -v openssl >/dev/null 2>&1 || { echo "openssl is required" >&2; exit 1; }

pg_password=$(openssl rand -hex 16)
minio_password=$(openssl rand -hex 16)
cat > .env <<EOF
DATABASE_URL=postgresql://postgres:${pg_password}@postgres:5432/postgres
POSTGRES_PASSWORD=${pg_password}
SALT=$(openssl rand -hex 16)
ENCRYPTION_KEY=$(openssl rand -hex 32)
NEXTAUTH_SECRET=$(openssl rand -hex 32)
CLICKHOUSE_PASSWORD=$(openssl rand -hex 16)
REDIS_AUTH=$(openssl rand -hex 16)
MINIO_ROOT_PASSWORD=${minio_password}
LANGFUSE_S3_EVENT_UPLOAD_SECRET_ACCESS_KEY=${minio_password}
LANGFUSE_S3_MEDIA_UPLOAD_SECRET_ACCESS_KEY=${minio_password}
LANGFUSE_S3_BATCH_EXPORT_SECRET_ACCESS_KEY=${minio_password}
EOF
chmod 600 .env
echo "Created infra/langfuse/.env with private random credentials."
