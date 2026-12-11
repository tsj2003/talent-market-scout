# Architecture

```mermaid
flowchart TD
    R[Reviewer in local browser] --> A[Loopback HTTP API]
    A --> I[Validate and mask intake]
    I --> C{Role and location clear?}
    C -->|Clarify| H[interrupt with targeted questions]
    H -->|Command resume on same thread| C
    C -->|Clear| P[Plan date window and title variants]
    P --> F[Model selects a bound jobs tool call]
    F --> J[Ashby live API or normalized snapshot]
    J --> D[Filter and deduplicate]
    D --> E{Target reached or two expansions used?}
    E -->|Expand window| P
    E -->|Continue| B[Analyze bounded batches]
    B --> M[Merge source-grounded metrics]
    M --> O[Pydantic market brief]
    O --> A
    A <--> S[(SQLite run state and graph checkpoints)]
    F --> L[Ollama model on loopback]
    B --> L
```

## Contracts and state

- `POST /api/runs` takes role, location, seniority, work mode, and currency. It returns a run ID with status. An optional idempotency key safely replays a matching start.
- `GET /api/runs/{id}` returns the request, status, pending questions, version, brief, and any safe error. `POST /api/runs/{id}/resume` takes answers keyed by question and the observed version.
- `GET /api/runs/{id}/brief.json` and `GET /api/runs/{id}/brief.md` export the same completed result.
- The typed graph state stores the masked request, pending questions, clarification history, selected queries and attempts, normalized postings, analysis assumptions, and final brief. A run ID is also the LangGraph thread ID.
- SQLite stores run identity, request and status, idempotency key, revision, and the current API result. LangGraph maintains versioned `checkpoints` and `writes` tables for node state and pending interrupts. The single worker serializes processing and claims a revision before resume.

## Evidence

A search option fixes allowed titles, location, work mode, lookback, target, and the run's reference date. The adapter computes the full deduplicated match count, then retains up to the requested analysis cap. The choices and counts are saved with the run. Broadening widens the lookback with the requested location and remote intent. Date and title filtering and deduplication occur before counting. Every insight lists its contributing posting IDs. Salary statistics are computed from comparable structured base pay in the requested currency. Skill extraction uses posting IDs and source quotes, then merges aliases and counts once per posting.

## Security boundary

The web service and model bind to numeric loopback. Runtime data sources are a local snapshot or an explicitly selected HTTPS Ashby host. The application bounds bodies, response sizes, tool arguments, timeout, and requests. The macOS offline launcher also restricts outbound sockets to loopback. The live launcher permits the implemented fixed-host provider requests. The browser uses same-origin assets and APIs. Mask hiring and provider text before checkpointing or sending it to the model. Treat posting descriptions as data, and validate model replies against schemas and source text. Store user data locally and keep it out of version control.
