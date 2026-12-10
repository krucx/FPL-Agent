# Performance baseline

Profiled on December 8, 2026 against the Gameweek workflow at `59cf755` with the timing
instrumentation from #177. The private capture contains the GW15 planning Snapshot (677 players),
two GW15 Runs, two GW14 Runs, saved Retrospectives and player photos. The measurements use
headless Chromium at 1280 px and the local backend on an Apple M5. The first render goal is 1 s,
the SPA revisit goal is 100 ms, and the API read goal is 200 ms.

## Reproduce

Use a stopped, private copy of the app data directory containing `agent.db`, `snapshots/` and
either `team.json` or `review-state.json`. Keep this input and any screenshots outside the repository.
The replay makes a disposable second copy, leaves saved Run history available and starts a new
planning Run at the captured clock. It uses the saved Snapshot for FPL reads, the saved team for
account reads, fake LLM answers and CLIs, and dry-run Apply. Image warm-up and scheduling are
disabled in the replay. HTTP calls are loopback and the backend does not use live FPL, LLMs or
subscriptions.

```sh
cd backend && uv sync --frozen
cd ../frontend && npm ci && npx playwright install chromium
npm run build
node scripts/profile-performance.mjs /absolute/path/to/stopped-data-copy 18777 3
node scripts/profile-performance.mjs /absolute/path/to/stopped-data-copy 18777 3 --final-prior
```

The second run exercises conditional paths. In the private capture, GW14 results were still
provisional and the database had zero Lessons. The scenario marks the prior Gameweek final,
replays a saved report in its pending slot, and seeds a zero-weight Lesson if needed. Its
measurements are labeled **fixture**. The profiler verifies the identity of its own backend
before exercising actions and stops that backend when finished.

- **Screens** use the median of three cold browser contexts and three SPA back navigations. Each
  sample ends after the target screen content is visible and has had a chance to paint.
- **Actions** list the HTTP duration and response size in the API table. Actions that trigger
  background work also include a completion measurement from dispatch through the first
  matching Run or job state (25 ms polling). Settings controls that save through the same
  endpoint share one measurement.
- **Reads** use seven sequential loopback samples per endpoint, except the first Review request,
  which is measured once after Plan generation. Body sizes are decoded response bytes; the
  release JS and CSS sizes are listed separately.
- **Startup** from launching the replay process to the first successful health response was
  1.4–2.0 s across runs, including copying the capture and starting Python. The app factory
  took 53–84 ms, measured after imports and data setup.

## Results

| Screen | First render (ms) | SPA revisit (ms) |
| --- | --- | --- |
| Data | 243.6 | 99.2 |
| History · Runs | 147.2 | 107.8 |
| History · Plan | 148.1 | 100.6 |
| History · Retrospective | 224.8 | 109.8 |
| Settings · Strategy and presets | 229.5 | 27.8 |
| Settings · Conviction bets | 128.1 | 26.9 |
| Settings · Formation | 209.5 | 28.0 |
| Settings · Transfers and hits | 127.2 | 25.8 |
| Settings · Reminders and automation | 214.8 | 26.3 |
| Settings · AI and Lessons | 147.5 | 29.3 |
| Settings · Appearance and connection | 127.3 | 27.4 |
| Component reference | 79.8 | 34.5 |
| Page not found | 94.0 | 35.2 |
| Prior Retrospective (fixture) | 251.6 | 107.4 |
| Strategy | 230.9 | 199.9 |
| Swipes | 331.0 | 187.8 |
| Plan | 347.6 | 103.7 |
| Approval | 328.9 | 200.7 |
| Apply | 229.4 | 204.2 |
| Retrospective | 212.4 | 111.1 |

| Action | Elapsed to completion (ms) | Outcome |
| --- | --- | --- |
| Start Run to Data complete | 688.8 | paused |
| Continue Strategy to Shortlist ready | 62.3 | paused |
| Continue Swipes to Plan ready | 984.5 | done |
| Run saved Retrospective | 4.2 | done |

| API request | Median (ms) | Body bytes | HTTP |
| --- | --- | --- | --- |
| `GET /api/preferences/options` | 21.7 | 300 | 200 |
| `GET /api/runs` | 15.0 | 322202 | 200 |
| `GET /api/retrospectives` | 2.9 | 10780 | 200 |
| `GET /api/health` | 0.8 | 15 | 200 |
| `GET /api/players` | 19.6 | 218326 | 200 |
| `GET /api/preferences` | 2.2 | 755 | 200 |
| `GET /api/settings` | 17.8 | 394 | 200 |
| `GET /api/schedule` | 1.2 | 48 | 200 |
| `GET /api/images/status` | 87.4 | 72 | 200 |
| `GET /api/images/warmup` | 1.5 | 129 | 200 |
| `GET /api/workflow/notifications` | 4.1 | 2 | 200 |
| `GET /api/workflow/progress` | 3.6 | 324 | 200 |
| `GET /api/metrics` | 4.6 | 233 | 200 |
| `GET /metrics` | 3.2 | 60985 | 200 |
| `PUT /api/preferences` | 21.4 | 755 | 200 |
| `PUT /api/settings` | 132.2 | 394 | 200 |
| `POST /api/settings/llm-status` | 39.5 | 42 | 200 |
| `POST /api/runs` | 13.2 | 25 | 202 |
| `POST /api/runs/{run_id}/prior-retrospective` | 10.2 | 1664 | 200 (fixture) |
| `POST /api/runs/{run_id}/strategy` | 22.6 | 1623 | 200 |
| `PUT /api/runs/{run_id}/swipes` | 23.5 | 79761 | 200 |
| `POST /api/runs/{run_id}/continue` | 973.5 | 85915 | 200 |
| `POST /api/runs/{run_id}/swipes` | 158.6 | 85231 | 200 (fixture) |
| `POST /api/runs/{run_id}/retry` | 4.8 | 55 | 409 |
| `GET /api/runs/{run_id}` | 15.3 | 85915 | 200 |
| `GET /api/runs/latest` | 23.3 | 85915 | 200 |
| `GET /api/review (cold)` | 1852.5 | 23296 | 200 |
| `GET /api/review` | 39.7 | 23296 | 200 |
| `POST /api/review/revalidate` | 38.6 | 28 | 200 |
| `POST /api/plans/{plan_id}/edit` | 302.8 | 4234 | 200 |
| `POST /api/plans/{plan_id}/check` | 23.5 | 27 | 200 |
| `POST /api/plans/{plan_id}/approve` | 125.9 | 1560 | 200 |
| `GET /api/apply` | 48.8 | 1560 | 200 |
| `PUT /api/apply/checklist` | 80.0 | 1560 | 200 |
| `POST /api/apply/confirm` | 47.9 | 96 | 409 |
| `POST /api/apply/check` | 40.6 | 1878 | 200 |
| `GET /api/retrospectives/{gameweek}` | 2.0 | 46 | 200 |
| `POST /api/retrospectives/{gameweek}` | 2.3 | 25 | 202 |
| `GET /api/retrospective-jobs/{job_id}` | 1.5 | 165 | 200 |
| `POST /api/retrospectives/{gameweek}/done` | 2.7 | 1069 | 200 |
| `PUT /api/lessons/{lesson_id}` | 4.5 | 123 | 200 (fixture) |
| `GET /assets/{kind}/{image_code}.png` | 1.9 | 108374 | 200 |
| `POST /api/telemetry/page-timing` | 2.7 | 0 | 204 |

| Asset | Raw bytes | Gzip bytes |
| --- | --- | --- |
| index-DFvFmg_1.js | 459741 | 140817 |
| index-DwQj2W7-.css | 69438 | 13892 |

A second real-data run measured the cold Review at 361 ms and Swipes-to-Plan at 211 ms. Under
concurrent local checks those samples rose to 1,853 ms and 985 ms, respectively. All measured
first renders were under 1 s. Several Workflow revisits exceeded 100 ms.
Apply confirmation exercised the preflight and dry-run guard (HTTP 409). Retry on a completed
Run exercised its state guard (HTTP 409). The Retrospective action measured a saved report;
live result collection, fresh narrative generation and external FPL write latency are outside
this offline sample.

## Ranked costs and follow-up opportunities

| Rank | Observation | Expected improvement to test |
| --- | --- | --- |
| 1 | A cold Review fetch re-runs projections, Chip advice and the optimiser, then serializes the review state. The same prepared Review took 28–40 ms on subsequent reads. | Use the prepared Plan or cache the Review by its Run, Snapshot and edit revision. The replay leaves roughly 330 ms of avoidable cold-path work in the faster run. Retain the Approval and Apply checks. |
| 2 | Workflow remounts load options and the latest Run before the stage, then several stages fetch again. History, Strategy, Swipes, Approval and Apply revisits took up to 204 ms. The settings tabs that preserve their state rendered in roughly 26–29 ms. | Render saved stage data during refresh. On the slowest measured revisits, reaching the 100 ms goal would recover about 100 ms or more. |
| 3 | History returned 322 KB for four Runs and the active Run alone was 86 KB. Both include projections for the player pool. Settings also loaded a 218 KB player index outside the bets tab. | Serve summaries to the stage map and history list and fetch details on demand. Dropping projection maps from summary reads could save more than 250 KB for this history. Defer the player index to skip 218 KB on Settings visits that never open search. |
| 4 | Image status took 73–87 ms for a 72-byte response. It parses the Snapshot and reads cached photo contents just to count them. Preferences options took 13–22 ms with Snapshot replay. | Read cache metadata or reuse the warm-up counts and independent Snapshot freshness. Budget roughly 50 ms off image status initially and 10–20 ms per avoided Snapshot decode in local replay. Live FPL round trips would be additional. |

## After preparing the next stage ahead (#181)

Medians of five Runs on a private copy of the same data, with the offline replay server above and
a fake LLM, waiting just over a second on each stage as an owner would. Before is `a426573`.

| Request | Before (ms) | After (ms) |
| --- | --- | --- |
| `POST /api/runs/{run_id}/continue` (Swipes to Plan) | 129 | 83 |
| First `GET /api/review` after the Plan | 249 | 16 |
| Strategy confirmed to Shortlist ready | 76 | 78 |

Projections and the Shortlist cost a few milliseconds, so preparing them changes little; the
optimiser, Chip advice and the cold Review were the costs worth moving. With a real LLM the Plan
explanation still dominates Swipes to Plan and shows as progress. The replay profiler's own action
rows press Continue at once, before anything is prepared, so they do not show this gain.

## First load and API reads within budget (#182)

Medians from the same offline replay of the private GW15 copy (five Runs now), three browser
contexts per screen, on an Apple M5. Before is `52fa7c0`; after is this change on top of #179.

| Request | Before (ms) | After (ms) | Before body (bytes) | After body / sent gzip (bytes) |
| --- | --- | --- | --- | --- |
| `GET /api/review` (cold, Plan not prepared ahead) | 202.5 | 60.5 | 23,271 | 23,271 / 3,360 |
| `POST /api/plans/{plan_id}/edit` | 85.5 | 18.9 | 4,209 | 4,209 / 1,048 |
| `GET /api/images/status` | 49.6 | 9.8 | 72 | 72 |
| `GET /api/runs` (history) | 6.1 | 1.9 | 408,050 | 32,254 / 4,827 |
| `GET /api/runs/latest` (finished Run) | 2.1 | 1.1 | 85,878 | 13,065 / 3,042 |
| `PUT /api/runs/{run_id}/swipes` | 10.9 | 8.4 | 79,723 | 6,910 / 1,777 |
| `GET /api/players` | 11.4 | 12.3 | 218,326 | 218,326 / 26,165 |
| `GET /api/preferences/options` | 10.5 | 9.6 | 300 | 300 |

- **Cold Review.** Projections, Chip advice and the optimiser took about 45 ms of the 200 ms; the
  rest was saving `review-state.json` twice, each time with `json.dump`, which writes the
  5.3 MB state (it carries the Snapshot) in many small chunks. The review is now encoded once and
  written once per change (15 ms). The file's format and content are unchanged. The review stays
  cached by Run, Snapshot and Plan revision, and #181 still prepares it ahead; Approval and Apply
  keep their live FPL checks.
- **Summary reads.** Every Run read, history included, leaves out the Projection of every player.
  SQLite removes it (`json_remove`) before Python decodes the document; the saved Run keeps it
  for the Retrospective. An index on `runs(started_at)` serves the newest-first reads.
- **Options and image status** no longer decode anything large: the Run's Snapshot is decoded
  once per process and kept, and the latest Run is read without its Projections. What remains of
  their ~10 ms is the request thread and the Run checkpoint read.
- **Image status** lists the photo directory once and reads the negative entries once, instead of
  reading and CRC-checking every cached photo twice. A photo is still validated when it is served.
- **Compression.** Responses of 1 KB or more are gzipped (level 6) for clients that accept it;
  images are not. Built scripts and styles are named by content hash and served with
  `Cache-Control: public, max-age=31536000, immutable`; the page itself with `no-cache`.
- **First load.** Settings and the component reference are separate chunks, loaded without
  React Suspense (its reveal throttle made a direct Settings load take 820 ms). Settings is
  fetched 1.5 s after the app opens; a chunk that fails to load says so and offers Retry. The players index (218 KB) is read only
  when Conviction bets are opened. All 19 screens' first renders took 59–125 ms and every SPA
  revisit took 22–51 ms on the replay.
- `POST /api/plans/{plan_id}/check` was removed: nothing called it after #178, and Confirm
  approval makes the same live comparison.
- Storage format was not the bottleneck, so it was not changed. `review-state.json` keeps a full
  copy of the Run's Snapshot (5.3 MB on real data); saving it now takes about 15 ms. A cold
  Review still computes projections, Chip advice and the optimiser once per Plan (about 45 ms);
  revisits and restarts reopen the saved review. If that grows,
  storing a reference to the Run's Snapshot file instead is the owner's decision.

CI budgets (`e2e/performance-budget.spec.ts`, fixture data): each API read's warmed median within
25 ms (the agreed target is 200 ms on real data; fixture medians are 1–3 ms), now including image
status; each first page load (Data, Plan, Approval and Settings in a new browser context) within
1 s; Run reads without `projections` and large reads gzipped; the first-load bundle (entry
script and styles) within 140,000 gzip bytes (138,115 measured, down from 158,962); every chunk
together within 163,000 (162,184: each file is compressed on its own, so the split adds about
3 KB in total).

## Last season's history (the early-season prior)

The Data stage of the first Run of a season reads about 100 players' histories from FPL at one
request a second: 101.4 s measured for 102 players, under 0.1 s once cached. It happens once per
player per season, in the Run and never on a page read, and counts towards the Run's time budget;
the fetch gives up at 150 s. See [the measurement](evals/live-prior.md).

## Regression checks and runtime panels

The frontend E2E job and `make check` exercise the guard rails with the existing
fixture-data server. The initial fixture medians were roughly 1.0–1.5 ms across ten routes on a
quiet machine and rose to 6–10 ms with parallel E2E workers. Each route gets a 25 ms ceiling for the
median of nine warmed HTTP samples. That leaves room for runner load and still fails a read that
starts doing real work, such as recomputing the Review. The test records each median as an
annotation so follow-up issues can tighten the ceiling from CI numbers.
The production bundle ceiling is 158,000 gzip bytes across all JS and CSS. It was 156,000, rounded
up from 154,709 bytes; #175 added the shared progress component, its server-action hook and busy
buttons (about 1.9 KB gzip, 157,121 bytes in all), so it was rounded up again from there. #179
added the shared client data layer and its Updating marker (158,962 bytes in all), so the ceiling is
160,000. #182 split Settings and the component reference into their own chunks; see below for the
budgets that replaced this one.
`e2e/cached-revisits.spec.ts` guards the revisit goal: with every API read delayed by 1.5 s, a
Settings revisit and the return from Apply to Approval must still report a page-timing revisit
under 100 ms, rendered from the client cache with the Updating marker shown.

### Client data layer (#179)

Every screen reads the backend's GET endpoints through `frontend/src/data/query.ts`, keyed by the
API path. A screen seen before renders its saved copy at once and is read again quietly; the
newer answer swaps in place, and form fields with unsaved edits keep them. A floating "Updating…"
status shows while a refresh of data already on screen takes longer than 150 ms; background polls
do not show it. Its invalidation rules, each covered by tests:

- every mount and every invalidation reads the server again; polled reads refresh on their
  interval;
- a mutation's answer replaces the saved copy, and any read started before it is dropped;
- each mutation invalidates only the reads it changes (`afterMutation`): for example, a Swipe
  refreshes the Run, the Plan it may reopen and Apply but not Settings, while a Preferences save
  or a checklist tick changes only its own answer; these refetches are quiet;
- a Run that finishes invalidates the Plan and Apply;
- a 4xx answer replaces the saved copy; a network or 5xx failure keeps it;
- Approve, Apply and Continue (in Data, Prior Retrospective and Swipes, and Retry) read the
  server again before acting (`stillCurrent`) and send nothing when the Plan, Run, Swipes or Apply
  state moved since it was shown.

The progress polling of a running action (`/api/actions/{kind}` and Retrospective jobs) stays with
the action, because it follows that request rather than screen data.

The real-data table remains the baseline for tightening budgets as the follow-up issues land.

The **FPL Agent Performance** dashboard in the normal Grafana stack shows API and frontend p95.
API timing uses FastAPI's OpenTelemetry server histogram, grouped by HTTP method and the route
template. Its 200 ms bucket matches the read target. The frontend sends a same-origin beacon
after the selected screen commits and has a chance to paint. The labels are the screen name and
first visit or revisit within the current document. The screen render beacon tracks the stage
shell; nested async validation or background work can finish after it, which the offline
content-ready and action timings capture separately. The beacon carries no URL, Gameweek,
Run ID or player data. Both histograms are served from the existing Prometheus scrape.
