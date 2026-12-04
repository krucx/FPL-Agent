# Evaluation suite

## Design note

The suite answers three questions over completed current-season Gameweeks. CI consumes cached
JSON bundles only and never constructs an FPL client or LLM Router. The local `replay` workflow
reconstructs the Recommendation workflow from FPL history; `--judge` adds an LLM judge and is
never used by CI.

| Question / metric | Computation and baseline | Mode |
|---|---|---|
| Schema validity | Required plan fields are present; report valid fraction. Baseline: schema contract. | CI and local |
| Grounding/source validity | Each cited field/value must exist exactly in the Snapshot and cite its Gameweek; report count of missing, stale, wrong-GW or mismatched claims. Baseline: Snapshot. | CI and local |
| Preference adherence | Share of applicable locks, bans and hit-policy checks satisfied. Baseline: saved owner preferences. | CI and local |
| Plan/chip maths | Deterministic realised points; captain adds one extra return, Triple Captain adds two more, Bench Boost adds bench returns, hits subtract their stated cost. | CI and local |
| Alpha vs owner | Agent realised points minus the owner's actual historical points, per GW. | CI and local |
| Alpha vs keep team | Agent points minus a no-transfer plan using the owner's prior squad. | CI and local |
| Alpha vs template | Agent points minus a template-following plan supplied in the bundle/replay. | CI and local |
| Effects | Report captain, hit, chip, and transfer point contributions separately. Alpha reports each GW, mean and population standard deviation (spread). | CI and local |
| Prompt rubric | Judge scores faithfulness to Snapshot, clarity, tone, and owner strategy for the selected prompt name/version. | Local only |

Alpha is retrospective realised points, not causal proof that the agent improved the owner's
season. Availability in historical replays is approximate (whether a player appeared), and the
template baseline depends on the supplied template plan. Deterministic result bundles identify
prompt name/version and model (`none` in CI); local replay results include prompt version, model,
call count and deterministic scores. Store JSON results alongside a readable summary; do not
put credentials, prompts, or private tokens in bundles.

## Deterministic CI mode

CI runs `uv run pytest -q` in this project as part of the repository `ci` aggregate. The tests
exercise the offline evaluator, source checks, and scoring without network or model calls. To
evaluate a cached bundle locally with exactly the CI metrics:

```sh
uv run fpl-eval ci --input path/to/cached-eval.json
```

Add `--output data/eval-results/gw.json` to write the structured result and a sibling
`gw.txt` summary.

The input has a top-level `prompt_name`, `prompt_version`, and `gameweeks` array. Each row has
`gameweek`, `snapshot` (`gameweek` and a `facts` object), `claims` (objects with `field`,
`value`, `gameweek`), `plan`, `actual_points`, `availability`, `owner_plan`,
`keep_team_plan`, and `template_plan`. Point maps use player IDs as JSON keys. The command
prints machine-readable JSON followed by a one-line summary and exits nonzero for invalid schema
or source claims. Keep the bundle in the local data folder; it may contain private team history.

## Local history replay and judge

Run `make fpl-login`, then select a finished Gameweek from the current season:

```sh
FPL_TEAM_ID=6309720 uv run fpl-eval replay --gameweek 12 \
  --prompt-version explain-v1 --model claude-sonnet --call-cap 40
```

Add `--judge` only for a local rubric call. The judge is optional and excluded from CI. Use
`--judge-model` to select a separate model; if omitted, a separately configured `eval_judge`
router node is used when present, otherwise it follows the generator model:

```sh
FPL_TEAM_ID=6309720 uv run fpl-eval replay --gameweek 12 \
  --prompt-version explain-v1 --model claude-sonnet --call-cap 40 --judge \
  --judge-model judge-model-name --estimated-cost-per-call 0.01
```

The per-call cost is an owner-supplied estimate in account currency. Before the run, the CLI
prints the call-cap upper estimate; afterward, it prints the estimate for calls actually used.
Without a supplied rate, it explicitly reports the cost estimate as unavailable instead of
guessing a model price.

The replay reads/writes its response cache under `data/eval-cache`, excludes target-GW outcomes
from the reconstructed pre-deadline projections, and runs in dry-run mode. A call cap applies
to the session. The current command prints the result JSON; redirect it to a file to retain a
machine-readable record. Use `--prompt-name` when a selected version does not make the prompt
name clear. Compare per-GW points deltas and effects before interpreting an overall average; a
positive mean with a wide spread can hide inconsistent performance. Use `--data-dir` before or
after `replay` to select the agent data directory.

### Round 3 run and early report

The full-season deterministic fallback replay (no LLM calls) is reproducible from a copied data
folder with:

```sh
cd evals && uv run python ../docs/evals/run_deterministic_history.py \
  --team-id 6309720 --data-dir /path/to/copied/data \
  --output ../docs/evals/deterministic-gw1-13.json
```

This replay loads each player's historical summary so the candidate pool is based on the previous
three player-history records, not the target Gameweek's points. It also reconstructs historical
selling prices and club IDs from season-start costs, transfer records, player histories and
fixtures. Target-GW minutes are used only to mask unrealised points during scoring. GW1 has no
prior squad in current-season history and is listed as skipped. A historical template baseline is
not available unless a template plan is supplied.

The partial paid sample for ticket #89 was run for GWs 3, 8 and 13 with this command shape (one
session per Gameweek):

```sh
FPL_TEAM_ID=6309720 uv run fpl-eval --data-dir /path/to/copied/data replay \
  --gameweek 3 --prompt-name explain --prompt-version explain-v1 \
  --model claude-sonnet --call-cap 40 --judge
```

The other sampled Gameweeks replace `--gameweek` with `8` or `13`. No per-call monetary cost is
available for the subscription CLI backends. See [the partial results](../docs/evals/round-3-early-results.md)
for the observed call counts, scores and limitations.

## Prompt files

Production prompts live in `backend/src/fpl_agent/prompt_files/<name>/v<number>.toml`: one folder
per prompt and one immutable file per version. Each TOML file declares its prompt `name`, `version`,
`model_parameters`, placeholder names, user `template`, and `system_template`. The loader validates
declared placeholders when a file is loaded and reports missing render values and unknown selections
as errors. The grounding retry template is stored in the same file. Keep prompt templates free of
credentials and secrets.

The current inventory includes `interpret` (preference interpretation), `explain` (Plan
explanation), `shortlist-reasons` (Shortlist cards), `retrospective` (Retrospective narrative), and
`eval-judge` (local eval rubric). Each prompt is versioned independently; the production workflow
defaults to the latest production version, and `RecommendationWorkflow` accepts a `prompt_versions`
mapping keyed by prompt name. The eval runner resolves `eval-judge/v1` through the same
`load_prompt` and `prompt_identity` APIs, and records it as `eval-judge-v1` in the router call.

```python
from fpl_agent.llm.prompts import load_prompt, prompt_identity

name, version = prompt_identity("explain", "v1")
prompt = load_prompt(name, version)
rendered_user, rendered_system = prompt.render({"facts": "grounded Plan facts"})
```

Use a new `v<number>.toml` file for every prompt revision. Do not edit a released version; select
versions by prompt name and version so evals can compare them without code changes.
