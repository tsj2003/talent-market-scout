# Implementation plan

Build a local, single-reviewer Talent Market Scout that gathers real public job postings, keeps the evidence behind its findings, and resumes a hiring request on its original thread.

1. Pin the Python graph and schema stack. Record wheel licenses and the local model's provenance. Limit public HTTP to the explicitly enabled jobs source.
2. Define the request, posting, search trace, and brief schemas. Implement Ashby search, its normalized snapshot format, location and date filtering, and deduplication.
3. Wire typed LangGraph nodes and SQLite checkpoints. Route vague requests to clarification, then allow at most two search expansions. Offer the local model a bounded set of tool arguments.
4. Analyze postings in bounded batches. Validate quoted skill evidence and compute volume, recency, pay, and confidence in Python. Export the same brief as JSON and Markdown.
5. Build the loopback web UI and API for starting, resuming, and inspecting a run.
6. Run unit, integration, and Playwright tests, strict typing, lint, and packaging checks. Exercise both example routes using real postings and a local model.
7. Deliver a reviewer write-up, a walkthrough, and sample briefs with their evidence and clarification history.

## Dependency decisions

Direct runtime choices are LangGraph, LangChain Core, the SQLite checkpointer, and Pydantic. Their project licenses are MIT. The required frameworks bring additional licenses, which are tracked at the exact locked versions. SQLite, HTTP and HTML parsing use Python's standard library. The UI uses browser APIs and local assets. A Qwen checkpoint runs through a separately provisioned local Ollama service. Its model rights and weights are tracked independently of Python dependencies.

## Trade-offs

- Public ATS boards supply inspectable evidence and require no API credentials. The count measures the configured sample of employers and discovery window.
- Model calls help choose search breadth and extract skills. Calculating the figures in Python makes them reproducible from evidence IDs and avoids generated numbers.
- Per-run checkpointing keeps the clarification route durable. The loopback service is designed for one operator.
