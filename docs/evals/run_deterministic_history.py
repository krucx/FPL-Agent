"""Run the history replay and deterministic scorers without any LLM calls.

Kept so the round-3 report's command still runs. It now runs the current replay
(``season --variant baseline``: point-in-time availability and the live candidate pool), so it
does not reproduce ``deterministic-gw1-13.json``. Prefer the eval CLI, which also compares
variants:

    cd evals && uv run fpl-eval --data-dir /path/to/copied/data season \
      --team-id 6309720 --output /path/to/result.json
"""

from __future__ import annotations

import sys

from fpl_evals.cli import main

if __name__ == "__main__":
    arguments = sys.argv[1:]
    data_dir = arguments.index("--data-dir") if "--data-dir" in arguments else None
    prefix = arguments[data_dir : data_dir + 2] if data_dir is not None else []
    rest = [
        a for i, a in enumerate(arguments) if data_dir is None or i not in (data_dir, data_dir + 1)
    ]
    raise SystemExit(main([*prefix, "season", *rest]))
