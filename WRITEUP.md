# Talent Market Scout design notes

## Architecture and evidence

A hiring reviewer needs to know which postings support a recommendation. The LangGraph `StateGraph` keeps the request, clarification history, search plan, attempts, retained postings and skill observations in typed state. Qwen chooses a permitted search through the bound `search_jobs` tool. If the result falls short of the posting target, a conditional edge can widen the search up to twice. Recording each query and match count explains how the sample was selected. [Graph and state fields](ARCHITECTURE.md)

LangGraph’s `Send` dispatches batches of up to six postings to as many as three workers at once. The model supplies a posting ID and a supporting quote for each proposed skill. Python checks the quotes, counts each skill once per posting and computes pay percentiles from annualized salary midpoints. Both exports render the same Pydantic brief, including the posting IDs behind each insight.

## Human review

Software Engineer in San Francisco skipped clarification and went straight to plan approval. Engineer in New York triggered questions about discipline and geography. The reviewer specified Software Engineer in New York City and shortened the proposed initial lookback from 30 to 28 days before the first fetch. [Both sample runs](samples/README.md)

Each pause calls `interrupt()`. SQLite saves the checkpoint under the run ID. The browser submits answers or plan approval with the revision it saw, and the worker invokes `Command(resume=...)` on that thread. Reloading the page recovers the pending review. Repeated submissions are safe, and the API rejects conflicting edits from stale tabs. A separate LangGraph Store carries currency across threads. Each run keeps the currency it started with.

## Failure modes

The eight boards favor technology employers, and reposts can inflate recent demand. San Francisco returned 18 matches, but only 12 were analyzed and 10 had comparable USD base pay. Those ten determine its pay percentiles. Skill extraction can miss qualifications outside the excerpt. After one unsuccessful retry on malformed output, the affected batch falls back to a limited skill dictionary. The hiring outlook uses posting activity as a proxy for difficulty and lacks evidence about candidate supply. [San Francisco brief](samples/clear/brief.md)

## Next steps

I would first label title matches and skill mentions across several markets to measure false matches and omissions. A second jobs source would let me measure additional employer coverage after deduplication. Observed time-to-fill data would let me test whether the outlook predicts recruiting difficulty.
