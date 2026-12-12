# Implementation plan

Build a hiring research workflow that can resume a reviewer’s decisions on the same thread and explain every published figure through retained job postings.

1. Pin the Python graph, schema and checkpoint packages. Audit the locked artifacts and record model provenance before choosing a release target.
2. Define the request, search, approval, posting and brief contracts. Implement the public Ashby adapter, source capture, location and date filtering, and deduplication.
3. Route ambiguous requests to focused clarification. Freeze the search date and interrupt every new run for plan approval or edits. Save both versions before calling the bound jobs tool.
4. Give the model bounded search options and widen the search up to twice when the target has not been reached. Record executed queries and incremental coverage.
5. Dispatch six-posting analysis batches with LangGraph Send. Bound concurrency, validate quoted evidence, merge results in source order and retain successful batches on partial failure. Compute comparable pay, volume, confidence and evidence counts from source records.
6. Expose intake, both pauses, polling, JSON and Markdown through the browser and HTTP API. Use revision checks, durable decisions and SQLite checkpoints for retries and restart recovery.
7. Exercise both routes in Playwright. Verify concurrent fan-out, malformed replies, sparse and empty results, old checkpoints and more than 200 postings. Run the automated suite, type checks, lint and build before updating the traceability matrix.
8. Deliver sample runs, a reviewer write-up, walkthrough and verification report. Verify any reviewer-facing deployment from its public origin.
9. Persist currency in a reviewer-scoped LangGraph Store. Verify cross-run inheritance, changes, browser isolation, idempotent retries and recovery after a service restart.

## Dependency decisions

LangGraph, LangChain Core, the SQLite checkpointer and Pydantic are direct MIT dependencies. The locked transitive stack includes mandatory BSD, MPL and PSF grants and therefore conflicts with the parent workspace's production MIT/Apache-only rule. The inventory records these grants, bundled notices and model provenance. Python's standard library supplies HTTP serving, source parsing, SQLite access and logging. The browser uses local assets. Qwen3 runs in a separately provisioned Ollama process. [Dependency audit](DEPENDENCIES.md)

## Trade-offs

- A finite set of public employer boards offers inspectable evidence without API credentials. A full match count describes those boards, the approved scope and the selected time window.
- Choosing bounded tool options limits which searches a model can request. Computing numerical metrics in Python makes them reproducible from normalized postings. Model extraction can still surface skills outside the fallback dictionary.
- A second approval costs one interaction even on a precise request. It lets the reviewer correct geography, titles and scope before any jobs call. Persisting the decision separately ties it to the interrupt and allows retry after a process interruption.
- Three parallel batch workers overlap independent calls and bound pressure on the local inference service. Actual throughput depends on available memory and the serving process's own concurrency. SQLite coordinates one graph worker per data directory.
