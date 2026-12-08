#!/bin/sh
# Check shell syntax and Compose configuration.
set -eu
cd "$(dirname "$0")"
for f in *.sh; do sh -n "$f"; done
if command -v docker >/dev/null 2>&1; then
  services=$(FPL_DATA_DIR=/tmp/fpl-test-data FPL_CREDENTIAL_DIR=/tmp/fpl-test-secret \
    docker compose -f ../compose.yaml config --services | sort | tr '\n' ' ')
  [ "$services" = "backend grafana prometheus tempo " ] || { echo "unexpected services: $services"; exit 1; }
  eval_services=$(FPL_DATA_DIR=/tmp/fpl-test-data FPL_CREDENTIAL_DIR=/tmp/fpl-test-secret \
    docker compose -f ../compose.yaml --profile evaluation config --services | sort | tr '\n' ' ')
  [ "$eval_services" = "backend grafana phoenix prometheus tempo " ] || { echo "unexpected evaluation services: $eval_services"; exit 1; }
fi
grep -q 'FPL_DRY_RUN: "1"' ../compose.yaml
grep -Fq '127.0.0.1:${FPL_APP_PORT:-8080}:8000' ../compose.yaml
grep -q 'FPL_CREDENTIAL_DIR' ../compose.yaml
if grep -Eq 'restart:|FPL_NOTIFICATION_QUEUE_DIR' ../compose.yaml; then
  echo "Compose starts manually and does not queue host notifications"; exit 1
fi
grep -q 'stop_grace_period: 15s' ../compose.yaml
grep -q '^data$' ../.dockerignore
if grep -rqi 'langfuse' ../compose.yaml ../.env.example; then echo "Langfuse is gone"; exit 1; fi
echo "infra ok"
