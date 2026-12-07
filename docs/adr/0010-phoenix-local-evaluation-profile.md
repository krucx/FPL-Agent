# ADR 0010: Phoenix as the local evaluation result store

- **Status:** accepted
- **Date:** 2026-12-07
- **Context:** The CLI writes evaluation results as JSON, while the removed Langfuse stack was too large for the normal Compose setup. The owner wants a review and comparison UI without making the normal app stack heavier.
- **Decision:** Keep the normal four-service stack unchanged and offer Phoenix in an opt-in Compose evaluation profile. Developers launch evaluations through the existing CLI; local LLM-judged runs send their dataset, prompt version, judgments, scores, and comparison results to Phoenix. Phoenix is the local source of truth for evaluation results and remains outside the FPL app navigation. CI stays deterministic and does not use an LLM judge. Prompt versions remain immutable files in the repository. Retain Phoenix experiment history until a maintainer manually prunes it.
- **Consequences:** This supersedes ADR 0008's decision to keep eval results in JSON and omit an evaluation UI, while preserving its four-service default stack and prompt-free operational telemetry. Evaluation records in Phoenix are kept separately from Tempo traces and Prometheus metrics.

See the [evaluation guide](../../evals/README.md#local-history-replay-and-judge) for operating the
profile and comparing experiments.
