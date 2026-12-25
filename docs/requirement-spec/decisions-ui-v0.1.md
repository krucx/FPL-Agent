# FPL-Agent: UI/UX overhaul decisions

- **Date:** 2026-12-04
- **Applies to:** spec section 6.2 (Recommendation UI) and [decisions-v0.2.md](decisions-v0.2.md). Where this file differs from them, this file wins for the UI.
- Terms are in [../GLOSSARY.md](../GLOSSARY.md); the hard-to-reverse choice is [ADR 0005](../adr/0005-ui-built-on-tailwind-and-shadcn.md).
- **Navigation update:** the [Gameweek workflow consolidation](gameweek-workflow-v0.1.md) supersedes this document's three-area navigation decision; the other UI decisions continue unless that consolidation explicitly changes them.
- **Why:** the first UI is functional but primitive: no player photos or club identity, no dark mode or consistent theme, plain forms, a swipe flow that cannot go back, and pages split into too many places.

## Confirmed decisions

| # | Topic | Decision |
|---|---|---|
| 1 | Foundation | Tailwind with shadcn/ui and theme tokens (ADR 0005). |
| 2 | Theme | Follows the Mac's light/dark setting by default; the owner can switch Light / Dark / System in Settings. Club colours are accents only (badge ring, card edge, pitch shirt); text contrast stays WCAG 2.2 AA in both themes, so a club colour that fails contrast is adjusted, not used raw. |
| 3 | Images | The backend downloads each player photo and club badge once, caches it on disk under `data/`, and serves it from localhost. The browser never hotlinks the Premier League's image server. A shirt in club colours or the player's initials appears when an image is missing. Photos are display only: search never depends on them. |
| 4 | Navigation | Three areas. **This Gameweek** (one guided Shortlist, Plan, Approve flow with a stepper; the "Run now" button lives here). **History** (Run history and Retrospective as two tabs). **Settings** (everything configurable). |
| 5 | Settings | One page with sub-navigation on the left on desktop and expandable sections at phone width. Every subsection has its own address (for example `/settings/formation`) so other screens can link to it. Two groups: **Preferences** (Strategy and presets; Conviction bets; Formation; Transfers and hits: Horizon, hit margin, max hits) and **Agent and app** (Reminders and automation: notification timing, auto-apply; AI and Lessons: backend, call caps, Lessons on/off; Appearance and connection: theme, dry-run status, FPL connection status). This replaces the owner's earlier idea of keeping Preferences as a separate page. |
| 6 | Saving | Autosave per field with a "Saved" indicator and an undo toast. Text saves when the field loses focus; toggles, steppers and sliders save at once. Risky switches (auto-apply) open a confirmation dialog first. Every change says it applies from the next Run. |
| 7 | Form widgets | Presets as toggle chips with the description in a popover. Strategy text with a character counter and tap-to-insert examples. Formation as a visual picker with a mini pitch plus per-position min and max steppers. Horizon as a slider in Gameweeks, hit margin as a stepper in points. Conviction bets as rows (photo, Lock/Ban toggle, "until Gameweek" dropdown) added through the shared player search in a dialog. |
| 8 | Swipe flow | Every Swipe shows an undo toast for about 5 seconds (a Super like says "Locked until deadline, undo?"). A Back button and Z or Backspace step back through the whole review. An overview strip shows every card with its current reaction, and any card can be opened and changed before "Continue to Plan". |
| 9 | Gesture feel | The card follows the pointer and tilts, shows a coloured stamp (green Accept, red Reject, grey Skip, gold Lock) and springs back if released before the threshold. |
| 10 | Device target | Desktop first, but the layout works down to about 390 px and touch works now. Phone access (Tailscale or similar) stays deferred per spec section 12. |
| 11 | After "Continue to Plan" | The Plan screen has "Back to Shortlist". Changing any reaction marks the Plan out of date and re-optimises it (deterministic code, no new Snapshot). It stays editable until Approval and is locked after. The new explanation counts against the normal LLM call caps. |
| 12 | Shared player search | One `PlayerSearch` component used in four places, each passing its own restriction: Conviction bet (any player); Swap out (own squad); Swap in (same position as the player going out; players over the Bank stay visible and pickable with a red "£0.4m over" label; see [plan budget and replace v0.1](plan-budget-and-replace-v0.1.md) R6); Captain and vice-captain (own starting XI). No global command bar for now. |
| 13 | Search matching | Typed text matches web name, full name, club name and code, and position words (GK, DEF, "mid", "forward"). Accent-insensitive ("Odegaard" finds Ødegaard) and tolerant of small typos. Ranking: exact, then name starts with, then a word starts with, then fuzzy; ties break by projected points where the place has them, otherwise price. Filter chips: Position, Club, Max price, Availability, and "Mine" where it applies. Typing "mid ars" turns into a Midfielder chip and an Arsenal chip. No price syntax. Each result shows photo or initials, name, club badge, position, price and availability. |
| 14 | Players index | The backend serves one players index built from the latest Snapshot. Stable fields (name, club, position, photo code) and volatile fields (price, availability, news) come from that same Snapshot, so every number traces to it (Grounding). The page shows "prices as of <Snapshot time>". The browser loads it once and searches in memory (about 700 players). Images are cached separately by image code. Reason for not fetching only prices per Gameweek: FPL returns everything in one call, prices change overnight and availability changes any time, and the index is only about 150 KB. If staleness becomes a problem the answer is a refresh that takes a lightweight Snapshot, not unsourced prices. |
| 15 | Player visual language | Four shared pieces used on every screen: Avatar (photo or initials, club ring, small badge), Row (avatar, name, club, position, price, availability dot), Card (swipe card with form, xGI, fixture chips and the grounded reason), Pitch slot (shirt or photo, captain and vice-captain marks, price or projected points, availability flag). The fixture grid and fixture chips use one difficulty colour scale (1 easiest to 5 hardest) and always print the number beside the colour. |
| 16 | Done means | Each ticket's PR shows screenshots of its screens in light and dark at 1280 px and 390 px. Automated accessibility scan (axe in Playwright) with no serious or critical issues; WCAG 2.2 AA contrast in both themes; swipe and search fully usable from the keyboard; existing unit and e2e tests pass. Screenshots are PR attachments, not committed baselines. |
| 17 | Branching | Everything lands on `integration/ui-overhaul`, one PR per ticket into it. The owner views the finished result once and merges one PR to `main`. Each ticket updates its own tests and e2e specs. |

## Further decisions and open assumptions

- Settings in "Agent and app" such as reminder timing, call caps and the LLM backend order are today files (`llm.json`, `apply-settings.json`) or fixed in code, with no API. Ticket U7 adds a settings API for them.
- **Dry-run is a switch in Settings, behind a confirm dialog** (owner decision, 2026-12-04). Turning it off allows real FPL writes, so the dialog says so plainly and the switch defaults to on. "Transfers write verified" stays read-only: it records whether an owner-approved live transfer has been read back identically (ADR 0003), so it is a fact, not a preference.
- Reminder timing is editable only within safe bounds, and the main Run at deadline − 24 h and the re-check at deadline − 3 h keep their defaults.
- Lessons on/off stays where it works today (Retrospective) and is also shown in Settings, switching the same value.

## Ticket plan

Published as GitHub issues with blocking links, all targeting `integration/ui-overhaul`.

| # | Ticket | Blocked by |
|---|---|---|
| U1 | Foundation: Tailwind and shadcn, theme tokens, dark mode, club colours, app shell and three-area navigation | none |
| U2 | Players data: image cache, players index, Avatar, Row and shared `PlayerSearch` | U1 |
| U3 | Swipe flow: drag feel, undo, back, overview strip | U1, U2 |
| U4 | Settings: the page and its Preferences group with the new form widgets | U1, U2 |
| U5 | This Gameweek: Shortlist, Plan and Approve flow, pitch, Plan diff, fixture grid, "Back to Shortlist" | U1, U2, U3 |
| U6 | History: Run history and Retrospective restyle | U1 |
| U7 | Settings: the Agent and app group, with its settings API | U1, U4 |

Parallel: U3, U4 and U6 once their blockers land; U5 and U7 follow U3 and U4.
