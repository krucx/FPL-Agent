#!/bin/sh
set -eu

: "${FPL_TEAM_ID:=6309720}"
: "${FPL_EVAL_DATA_DIR:?Set FPL_EVAL_DATA_DIR to a private copy of the app data directory}"

cd "$(dirname "$0")"

eval_cmd() {
  uv run fpl-eval --data-dir "$FPL_EVAL_DATA_DIR" "$@"
}

eval_cmd season --variant baseline --team-id "$FPL_TEAM_ID" --gameweeks 2-14 \
  --output ../docs/evals/round-4-baseline-rerun.json
eval_cmd compare baseline prior --team-id "$FPL_TEAM_ID" --gameweeks 2-14 \
  --output ../docs/evals/round-4-prior-rerun.json
eval_cmd compare baseline hits --team-id "$FPL_TEAM_ID" --gameweeks 2-14 \
  --output ../docs/evals/round-4-hits-rerun.json
eval_cmd compare prior prior-hits --team-id "$FPL_TEAM_ID" --gameweeks 2-14 \
  --output ../docs/evals/round-4-prior-hits-rerun.json
eval_cmd compare baseline minutes-from-starts --team-id "$FPL_TEAM_ID" --gameweeks 2-14 \
  --output ../docs/evals/round-4-minutes-rerun.json
eval_cmd compare baseline team-strength --team-id "$FPL_TEAM_ID" --gameweeks 2-14 \
  --output ../docs/evals/round-4-strength-rerun.json
eval_cmd compare baseline minutes-and-team-strength --team-id "$FPL_TEAM_ID" --gameweeks 2-14 \
  --output ../docs/evals/round-4-minutes-strength-rerun.json
eval_cmd compare baseline round-four-combined --team-id "$FPL_TEAM_ID" --gameweeks 2-14 \
  --output ../docs/evals/round-4-combined-rerun.json
