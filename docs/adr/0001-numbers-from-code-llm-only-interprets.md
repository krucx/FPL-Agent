# Numbers come from code; the LLM only interprets and explains

Every price, projection, fixture and team choice is produced by deterministic code from the run's Snapshot. The LLM turns the owner's wishes into rules and explains the Plan, and a grounding validator rejects any output naming a player or value that isn't in the Snapshot. Models learned FPL facts that are stale (transfers, injuries, prices), so trusting them would produce confident wrong plans; the cost is that the LLM adds little to the choice itself. LLMs are used in four places only: interpreting preferences, shortlist reasons, the Plan explanation and the retrospective narrative. Player availability is never an LLM job: it comes from FPL's own status and news fields.

Shortlist choice is superseded in part by [ADR 0011](0011-llm-curates-cards-from-python-query-results.md): the LLM now chooses Shortlist cards from Python query results, within code-set limits. Everything else here stands.
