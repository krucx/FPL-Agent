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
| Prompt rubric | Four prompt-specific judges score faithfulness to Snapshot, clarity, tone, and owner strategy, each with a one-line reason and validated mean. | Local only |

Alpha is retrospective realised points, not causal proof that the agent improved the owner's
season. Availability in historical replays is approximate (whether a player appeared), and the
template baseline depends on the supplied template plan. Deterministic result bundles identify
prompt name/version and model (`none` in CI). Phoenix stores local judged results with prompt
version, models, call counts, and scores. Keep credentials and private tokens out of evaluations.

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

For judged evaluations, start Phoenix from the repository root after configuring Compose's
`.env`. The app can stay stopped.

```sh
docker compose --profile evaluation up -d phoenix
```

Run the CLI from `evals/`. Use a private copy of the app data directory for Preferences and the
history cache. Run `make fpl-login` from the repository root, or set `FPL_TEAM_ID` to read a
public entry's history. Select a finished Gameweek from the current season:

```sh
uv run fpl-eval replay --gameweek 12 --data-dir /path/to/copied/data \
  --prompt-version explain-v1 --model sonnet --call-cap 40 --judge
```

Add `--judge` for local rubric calls. The judge is optional and excluded from CI. It scores
available outputs from `explain`, `interpret`, `shortlist-curation`, and `retrospective` with
separate versioned rubrics. The replay runs the Swipe review like a live Run, so the
`shortlist-curation` prompt chooses the cards from its queries; it accepts every transfer card,
so the Plan may buy any of them, and runs on a clock set a day before the replayed Deadline. The
eval router has no web-search node, because today's expert pages would leak results into a past
Gameweek, so replayed cards carry "No expert input". The judge sees the curated cards with the
query results their reasons cite; cards picked by code (the prompt failed) are not judged. Use
`--judge-model` to select a separate model; if omitted, a separately configured `eval_judge`
router node is used when present, otherwise it follows the generator model:

```sh
uv run fpl-eval replay --gameweek 12 --data-dir /path/to/copied/data \
  --prompt-version explain-v1 --model sonnet --call-cap 40 --judge \
  --judge-model judge-model-name --estimated-cost-per-call 0.01
```

The per-call cost is an owner-supplied estimate in account currency. Before the run, the CLI
prints the call-cap upper estimate; afterward, it prints the estimate for calls actually used.
Without a supplied rate, it explicitly reports the cost estimate as unavailable instead of
guessing a model price.

The replay reads/writes its response cache under `data/eval-cache`, excludes target-GW outcomes
from the reconstructed pre-deadline projections, and runs in dry-run mode. The call cap applies
per Gameweek. A judged replay prints a Phoenix experiment link after saving its outputs, metrics
and judgments. Phoenix replaces the old judged JSON and Markdown result files. An unjudged
replay still prints JSON to stdout. Use `--prompt-name` with a short version such as `v1`.

### Compare prompt versions

Run both versions with the same Gameweek range, data directory, generator and judge model:

```sh
uv run fpl-eval judge-history --from-gameweek 2 --to-gameweek 3 \
  --prompt-version explain-v1 --model sonnet --data-dir /path/to/copied/data
uv run fpl-eval judge-history --from-gameweek 2 --to-gameweek 3 \
  --prompt-version explain-v2 --model sonnet --data-dir /path/to/copied/data
```

Pass a unique `--run-name` such as `fpl-eval-gw02-14-20261212` to name the experiment and
create a trace project with the same name. Each experiment run links to a Gameweek span.
The span input shows the pre-run squad. Its output shows the Plan, Projections and actual
points for the relevant players, plus the deterministic scores and any rubric judgments.

Open the printed link or go to **Datasets** at http://127.0.0.1:6006. Open the FPL dataset,
select both experiments in **Experiments**, then choose **Compare** with the older version
as the baseline. Compare aligns both experiments on the same Gameweek examples. Select an
example to inspect its output, deterministic scores, rubric scores, and reasons. Experiment
metadata records the selected prompt, model settings, Gameweeks, and dataset version.

The CLI reuses a dataset when the Gameweek examples, reconstructed inputs, Preferences, and
scoring references match. If the runs land in different datasets, rerun them from the same
copy of the data with a warm history cache and matching Gameweeks. Leave generated datasets
unmodified to preserve the paired examples. A batch reports Gameweeks whose history could not
be replayed and retains the available examples. An incomplete batch saves the observations it
reached and exits nonzero. A subscription usage limit stops the batch after saving that
Gameweek. After the limit resets, retry from that Gameweek with a fresh run name.
Compare the scores present for both versions on a Gameweek.

### Stop, restart, and prune

Run `docker compose --profile evaluation stop phoenix` from the repository root to stop the
service. Experiments survive restart or removal of the container in the Compose project's
`phoenix_data` named volume. Keep that volume to retain history. To prune selectively, open
the dataset's **Experiments** list and delete an experiment from its row menu. Delete a dataset
only when you want to remove the dataset and all its experiments.

If the CLI cannot reach Phoenix, start the profile and check the URL. If you change the port
with `FPL_PHOENIX_PORT`, set `PHOENIX_BASE_URL=http://127.0.0.1:<port>` in the shell running
the CLI. A write failure exits nonzero. Check Phoenix for a partial experiment before retrying.
Evaluation records stay in Phoenix. The CLI sends no judged replay traces to Tempo, and
operational telemetry excludes prompt text, responses, and player data.

### Season replay and paired comparison (no LLM calls)

The deterministic replay plans every finished Gameweek of the current season with the
production graph's no-LLM fallback and scores it on the realised points. Use a copy of the
owner's data folder (it reads `agent.db` for Preferences and caches FPL responses in
`eval-cache`):

```sh
cd evals && uv run fpl-eval --data-dir /path/to/copied/data season --variant baseline \
  --team-id 6309720 --output ../docs/evals/round-4-baseline.json
```

To test a projection or rule change, register it as a named variant in
`src/fpl_evals/season.py` (`VARIANTS`; its `patch` switches the change on while each Plan is
made) and compare it with the baseline on the same Gameweeks:

```sh
cd evals && uv run fpl-eval --data-dir /path/to/copied/data compare baseline my-variant \
  --team-id 6309720 [--gameweeks 2-14] [--output result.json]
```

It prints each Gameweek's agent points for both variants and their difference (second minus
first), then the mean difference and its standard error over all paired Gameweeks, the early
season (GW2-8) and the later season (GW9 on). A change is kept only when it helps or is
neutral. `blind` is the round-3 replay assumption (everyone fully available), kept for reference.

Round 4 projection variants include `minutes-from-starts`, `team-strength` (blend weight 0.5),
`team-strength-full` (weight 1.0), and both combined at each weight. The live Settings page has
independent switches for minutes and team strength; minutes defaults on and team strength off.
The club-strength blend weight is configurable from 0 to 1 and defaults to 0.5. A live
Snapshot also captures FPL's whole-league live stats for up to the five most recent finished
Gameweeks, so the Run uses the same start/substitute calculation without per-player requests.

`round-four-combined` enables the early-season prior, minutes from starts, team strength at the
default blend weight 0.5, and the evidence-based Hit margin together. It is an evaluation variant;
the paired report determines whether this combination is supported by the replay.

The minutes variant builds a start/substitute profile from the five most recent earlier match
rows. Rows receive linear recency weights from 1 (oldest) to 5 (newest); the profile estimates
start and substitute appearance rates, minutes conditional on each case, and the share of each
case reaching 60 minutes. Expected minutes use those two cases separately, and appearance and
clean-sheet points use the corresponding 60-minute probabilities. When fewer than two earlier
Gameweeks are present for a player, the projection uses the existing season minutes share.

The strength variant computes venue-matched attack and defence ratios against the Snapshot mean
ratings, blends those with the existing difficulty multiplier at weight `w`, and clamps the
strength ratio to the range of difficulty multipliers in the Snapshot's fixtures. The attacking
and clean-sheet components use separate ratios. Missing ratings use a neutral factor of 1.0.
Historical replay uses current FPL fixture difficulty and club-strength ratings because those
values are not point-in-time; results that use team strength must state this limitation.

What the replay sees is rebuilt as FPL showed it before the Deadline:

- Player figures (minutes, points, form, points per game, xG and xA per 90, starts, price, club)
  come from earlier Gameweeks' match rows only. As FPL does, points per game averages the matches
  played and form averages the club's matches of the last 30 days; reports before
  `projection-bias-gw6-14.md` used every club match and the last three. Gameweeks and fixtures
  from the replayed one on keep their schedule only, and league-table fields are dropped.
- Availability is estimated from earlier matches: a player who played the last match is
  available; otherwise they are doubtful, with a chance of playing equal to the share of the last
  three matches they played, in FPL's 25% steps. FPL's injury news is not replayable.
- The candidate pool is every player with an earlier match. The optimiser then keeps its top 25
  per position, the same pool as a live Run.
- Target-Gameweek points, minutes and the owner's picks are used only to score the Plan.
- Known gaps: fixture difficulty ratings, club `strength` ratings and rescheduled fixtures are
  today's values, and a price change after a player's last match is missed. A variant that reads
  club strength (W4) must say so when reporting.

GW1 has no prior squad in current-season history and is listed as skipped with that reason. A
historical template baseline is not available. Hit weeks and hit points are counted from the
Gameweek rows in the result JSON.

Replay variants (`fpl-eval compare <base> <other>`): `baseline`, `blind`, `prior` (#132), `hits`
(baseline plus the evidence margin for Hits, #135) and `prior-hits` (prior plus the evidence
margin, the product default). A variant may set AgentStore settings; `baseline`, `blind` and
`prior` switch the evidence margin off so their numbers stay the round-4 reference.

`live` is the owner's settings in December 2026 and `appearance-paid-twice` is the same with the
fault described in [the Projection bias report](../docs/evals/projection-bias-gw6-14.md). Add
`--preset default` (or a preset such as `aggressive_hits`) to plan without the owner's Preferences.
Nobody swipes in this replay, so a Plan may buy any candidate, not only accepted cards.

### Projection accuracy (no LLM calls)

Measures whether Projections are too high or too low, overall and by position, price, expected
minutes, fixture and term, before and after the appearance-points fix. It also scores any saved
Snapshot whose Gameweek is final. See
[the report](../docs/evals/projection-bias-gw6-14.md). It shares the cache of the Lesson replay:

```sh
cd evals && uv run fpl-eval --data-dir /path/to/copied/data projections \
  [--no-club-strength] [--prior] [--gameweeks 2-5]
```

The report was written before form and points per game were pulled towards the average, so the same
commands now give slightly different numbers.

### Projection spread (no LLM calls)

Tests whether high Projections are too high and low ones too low, and four simple corrections. Each
value is chosen on GW2-8 and tested on GW9 on, and with one Gameweek left out at a time. See
[the report](../docs/evals/projection-spread-gw2-14.md). It shares the same cache:

```sh
cd evals && uv run fpl-eval --data-dir /path/to/copied/data spread [--prior] [--gameweeks 2-14]
```

The season replay variants `form-at-face-value` and `form-at-face-value-prior` are `live` and
`round-four-combined` without the correction.

### Lesson accuracy (no LLM calls)

Compares the error of replayed Projections with and without Lessons, deriving each Gameweek's
Lessons from earlier Gameweeks only. It prints the Markdown table used in
[the report](../docs/evals/lessons-gw6-14.md). The first run reads every player's public FPL
history (about 12 minutes) and caches it under `lesson-eval-cache`:

```sh
cd evals && uv run fpl-eval --data-dir /path/to/copied/data lessons
```

Ticket #89 paid replays use the selected CLI model name `sonnet` (one session per Gameweek):

```sh
FPL_TEAM_ID=6309720 uv run fpl-eval --data-dir /path/to/copied/data replay \
  --gameweek 3 --prompt-name explain --prompt-version explain-v1 \
  --model sonnet --call-cap 40 --judge
```

The `claude-sonnet` convenience alias is normalized to `sonnet` by the CLI. No per-call monetary cost is available for the subscription CLI backends. See [the round-3 report](../docs/evals/round-3-early-results.md) for observed call counts, scores and limitations.

## Prompt files

Production prompts live in `backend/src/fpl_agent/prompt_files/<name>/v<number>.toml`: one folder
per prompt and one immutable file per version. Each TOML file declares its prompt `name`, `version`,
`model_parameters`, placeholder names, user `template`, and `system_template`. The loader validates
declared placeholders when a file is loaded and reports missing render values and unknown selections
as errors. The grounding retry template is stored in the same file. Keep prompt templates free of
credentials and secrets.

The current inventory includes `interpret` (preference interpretation), `explain` (Plan
explanation), `shortlist-curation` (Shortlist cards chosen from query results; the older
`shortlist-reasons` is no longer called by a Run), `retrospective` (Retrospective narrative), and
`eval-judge-explain`, `eval-judge-interpret`, `eval-judge-shortlist-curation`, and
`eval-judge-retrospective` (local rubrics). Each prompt is versioned independently; the production workflow
defaults to the latest production version, and `RecommendationWorkflow` accepts a `prompt_versions`
mapping keyed by prompt name. The eval runner resolves each prompt rubric through the same
`load_prompt` and `prompt_identity` APIs, and records its selected rubric version in router calls.

```python
from fpl_agent.llm.prompts import load_prompt, prompt_identity

name, version = prompt_identity("explain", "v1")
prompt = load_prompt(name, version)
rendered_user, rendered_system = prompt.render({"facts": "grounded Plan facts"})
```

Use a new `v<number>.toml` file for every prompt revision. Do not edit a released version; select
versions by prompt name and version so evals can compare them without code changes.
