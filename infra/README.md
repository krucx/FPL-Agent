# macOS scheduling service

The launch agent starts the local review server and scheduler at login. The server binds only to
`127.0.0.1:8000`; the scheduler reads public FPL data and never applies a Plan. An unapproved
Plan has no effect at the Deadline.

## Install by hand

1. From the checkout, run `cd backend && uv sync`.
2. Install `terminal-notifier` so notification clicks open the review page:
   `brew install terminal-notifier`.
3. Copy `infra/launchd/com.krucx.fpl-agent.plist` to
   `~/Library/LaunchAgents/com.krucx.fpl-agent.plist`.
4. Edit the copy's `ProgramArguments`: replace the executable placeholder with the absolute path
   to this checkout's `backend/.venv/bin/fpl-agent`, and replace `REPLACE_ME` with your macOS
   account name in the data directory. Keep the data directory outside the checkout.
5. Load it with `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.krucx.fpl-agent.plist`.
   To stop it, run `launchctl bootout gui/$(id -u)/com.krucx.fpl-agent`.

The service checks the FPL-published Deadline once a minute. If the Mac sleeps past a scheduled
time, the first check after wake catches up any still-actionable Run. The −3h check only starts a
new Run when a planned player's FPL status changed or a transfer target rose above its planned
price. A changed Plan needs a new Approval; an unchanged Plan keeps its Approval. Notifications
include the manual FPL transfers link in case the local service or notification click-through is
unavailable. Logs go to `/tmp/fpl-agent.{out,err}.log`.

The main Run starts 24 hours before the FPL Deadline by default. To change that lead time, create
`~/Library/Application Support/FPL-Agent/scheduler.json` with, for example,
`{"main_lead_hours": 18}`. Values from 1 to 168 hours are accepted.

Tests exercise the scheduler with a simulated clock and fake workflow, notification and process
callbacks. They do not install the launch agent or post OS notifications.
