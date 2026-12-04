# Local Langfuse

This Compose stack runs Langfuse and its storage dependencies on localhost. It is the upstream
Langfuse v4 Compose deployment with secret defaults removed and host ports bound to loopback.

```sh
./infra/langfuse/init.sh
docker compose -f infra/langfuse/docker-compose.yml --env-file infra/langfuse/.env up -d
```

Open `http://localhost:3000`, create the local account and project, then create project API keys.
The Compose `.env` contains only generated database/storage credentials and is ignored by Git.
Set these variables in the shell that starts the FPL Agent to enable exporting:

```sh
export FPL_OBSERVABILITY_ENABLED=1
export LANGFUSE_HOST=http://localhost:3000
export LANGFUSE_OTLP_ENDPOINT=http://localhost:3000/api/public/otel/v1/traces
export LANGFUSE_PROJECT_ID=<project-id>
export LANGFUSE_PUBLIC_KEY=<project-public-key>
export LANGFUSE_SECRET_KEY=<project-secret-key>
```

The agent exports OTLP traces only. Prompts, responses, credentials and player data are never
attached to spans. Tests keep tracing disabled unless an in-memory exporter is injected. Stop the
stack with `docker compose -f infra/langfuse/docker-compose.yml --env-file infra/langfuse/.env down`.
