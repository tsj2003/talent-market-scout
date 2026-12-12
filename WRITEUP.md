# Talent Market Scout design notes

## Architecture and evidence

A hiring reviewer needs to know which postings support a recommendation. LangGraph keeps the request, clarification history, search plan, attempts, retained postings and skill observations in a typed `StateGraph`. One conditional edge decides whether to ask for clarification. Another can widen the approved search up to twice if it falls short of the target. Qwen chooses a permitted search through the bound `search_jobs` tool. Recording each query and match count explains how the sample was selected. [Graph and state fields](ARCHITECTURE.md)

LangGraph’s `Send` dispatches batches of up to six postings to three workers. Qwen ranks a source-backed shortlist for each job by returning integer IDs. The graph resolves those IDs to exact quotes and merges the selections with deterministic extraction. Each comparable salary contributes one annualized midpoint from a geographically applicable tier. Selecting Cohere’s New York tier raised the lower quartile for a fixed nine-posting cohort from USD 290,000 to USD 305,000. Pydantic reconciles the salary distribution, skill frequencies and citations before export. [Employer posting](https://jobs.ashbyhq.com/cohere/c4192057-43fa-45c9-a40e-6f29131bf11d)

## Human review

Software Engineer in San Francisco skipped clarification and went straight to plan approval. Engineer in New York triggered questions about discipline and geography. The reviewer specified Software Engineer in New York City and shortened the proposed initial lookback from 30 to 28 days before the first fetch. [Both sample runs](samples/README.md)

Each pause calls `interrupt()`. SQLite saves the checkpoint under the run ID. The browser submits answers or plan approval with the revision it saw, and the worker invokes `Command(resume=...)` on that thread. Reloading the page recovers the pending review. Repeated submissions are safe, and the API rejects conflicting edits from stale tabs. A separate LangGraph Store carries currency across threads. Each run keeps the currency it started with.

## Failure modes

The eight boards favor technology employers. Reposts can inflate recent demand. A source quote verifies wording, but a label can still be vague. The San Francisco sample includes “designing” for two roles. A capability missing from the shortlist is unavailable to the model. San Francisco’s salary estimates draw on ten postings. The outlook abstains below ten postings or two employers. Larger samples still measure demand, while hiring difficulty also depends on candidate supply. [San Francisco evidence](samples/clear/brief.md)

## Next steps

I would independently double-label more markets and occupations, then measure skill precision and missed qualifications by role. A second jobs source would let me measure new employer coverage after deduplication. Observed time-to-fill data would let me test whether the outlook predicts recruiting difficulty.
