# Architecture

Talent Market Scout gives a hiring reviewer a market brief whose figures trace back to the postings inspected. One Python service serves the browser and owns the LangGraph worker. The model and jobs provider are injected boundaries. The same workflow can analyze an online source or a capture with a fixed reference date.

```mermaid
C4Container
    title Talent Market Scout system and data flow
    Person(reviewer, "Hiring reviewer", "Specifies a market and reviews its evidence")
    System_Boundary(scout, "Talent Market Scout") {
        Container(ui, "Web UI", "HTML, CSS, JavaScript", "Intake, review and export")
        Container(api, "API and graph worker", "Python, LangGraph", "Orchestrates searches and calculates the brief")
        ContainerDb(store, "Local storage", "SQLite and JSON", "Run revisions, checkpoints, reviewer preferences and staged postings")
    }
    System_Ext(llm, "Ollama", "Local model inference")
    System_Ext(jobs, "Ashby", "Public employer job boards")
    Rel(reviewer, ui, "Submits and reviews requests")
    Rel(ui, api, "Polls runs and submits decisions", "JSON over HTTP")
    Rel(api, store, "Reads and writes durable state")
    Rel(api, llm, "Sends bounded search choices and posting batches", "Loopback HTTP")
    Rel(api, jobs, "Reads configured boards in live mode", "HTTPS")
```

## Graph

```mermaid
flowchart TD
    I[intake] --> Q{Questions pending?}
    Q -->|Yes| C["clarify · interrupt for answers"]
    C -->|Resume and validate| Q
    Q -->|No| P["plan · freeze date and search scope"]
    P --> R["review_plan · interrupt for approval or edits"]
    R -->|Valid decision on this thread| F["fetch · select and invoke search_jobs"]
    F --> E{Below target with another wider search available?}
    E -->|Yes, at most twice| F
    E -->|No| D[analyse]
    D -->|One Send per nonempty batch| B["analyse_batch · up to 6 postings"]
    D -->|No postings| M[merge_analysis]
    B -->|All batch tasks complete| M
    M --> W["brief · validate MarketBrief"]
```

A reviewer can edit titles, location, seniority, work mode, the initial maximum lookback, and the target of 1–500 unique postings. The target also caps the retained sample. The model chooses between recent and coverage options exposed by the bound LangChain `@tool("search_jobs")`. For the default plan those options span 21 or 30 days on the first search, 45 or 60 on the second, and 75 or 90 on the third. A recent search starts with the primary title. Coverage includes every approved title variant. When a search returns fewer postings than the target, both retry options include every approved title. The model can still select the shorter lookback. An edited initial maximum shifts the windows by the same number of days. Windows stay between 1 and 180 days, and fetching ends when the available options have been exhausted. Each selected query, source issue, match count and incremental unique count is recorded.

`analyse` dispatches independent `Send` tasks with a source-row offset and up to six postings. LangGraph runs up to three concurrently by default. Each worker builds a bounded list of candidate capabilities from each posting’s duties and qualifications. Every option carries a short source quote. Qwen returns integer posting and option indices under a Pydantic contract. Python resolves the indices to their original posting, verifies the evidence in context, and deduplicates the selections. One bounded follow-up covers postings with passages but no verified selection. Workers write their results under their own offsets in the reducer. The merge reads offsets numerically, so completion order cannot change the assembled batch order. Malformed model output gets one retry. The affected batch records a caveat on retry exhaustion or model unavailability. Aggregation merges grounded proposals with terms found in qualification lists and a curated vocabulary. Each counted skill carries a short source quote. [Skill extraction](src/talent_scout/skills.py)

Each comparable posting contributes one annualized range in the requested currency and approved geography. More specific city or state tiers take precedence, and an unresolved conflict removes the posting from the salary statistics. Source rows expose the selected bounds and tier. Below ten postings or two employers the visible outlook abstains, while `outlook.evidence_status` records the decision for API clients. [Tier selection](src/talent_scout/compensation.py) · [Brief schema](src/talent_scout/schemas.py)

## Typed checkpoint state

`ScoutState` is a Pydantic model. LangGraph hydrates its nested domain objects for each node and routing decision. Lists start empty, and the plan, approval and brief are optional until their producing nodes run. Nodes publish JSON-compatible partial updates so existing SQLite checkpoints can resume in the same format. The LangGraph thread ID is the API run ID and lives in the invocation configuration. [Graph implementation](src/talent_scout/graph.py) · [Domain contracts](src/talent_scout/schemas.py)

| Field | Meaning |
| --- | --- |
| `request` | Masked `HiringRequest` with role, location, seniority, work mode and currency. Answers and accepted scope edits update the effective request. |
| `questions` | Pending `Question` records keyed by role or location. An empty list routes to planning. |
| `clarifications` | Ordered `Clarification` history. Each answer is linked to its question, including an answer that required a follow-up. |
| `plan` | `SearchQuery` with approved titles, geography, work mode, seniority, initial lookback, target and reference date. Holds the proposal while approval is pending. |
| `approval` | `PlanApproval` with the action and complete proposed and approved plans. Older completed runs can lack this field. |
| `attempts` | Ordered `SearchAttempt` records with the executed query, model or fallback choice, boards, errors, matched count and newly retained count. |
| `postings` | Unique retained `Posting` records with source ID and URL, employer, geography, description, publication date and structured salaries. |
| `batch_results` | Offset-keyed map of observations and an optional caveat for each dispatched batch. Updates merge by key so a replay replaces that batch's entry. |
| `observations` | Merged `SkillObservation` records containing posting IDs, skill names and supporting quotes. Aggregation separately checks aliases and counts once per posting. |
| `assumptions` | Ordered caveats collected while selecting the search tool and analyzing batches. |
| `brief` | Validated `MarketBrief` containing the effective request, summary, insights, recommendations, outlook, metrics, evidence and run notes. Both exports use this value. |

## API and storage

| Endpoint | Contract |
| --- | --- |
| `GET /api/preferences` | Returns the saved three-letter currency or null. The app homepage and this endpoint each issue a profile cookie if needed. |
| `POST /api/runs` | Supply a hiring request. For cookie-bearing requests, explicit currency saves a preference and omission inherits the current default. Returns HTTP 202 with a run ID and version. An optional `Idempotency-Key` replays a matching start. |
| `GET /api/runs/{id}` | Returns the current version, status and request, plus questions for `awaiting_input`, a proposal for `awaiting_plan`, a brief for `completed`, or a safe error for `failed`. |
| `POST /api/runs/{id}/resume` | Send the observed version and `answers` keyed by the pending question keys. Returns HTTP 202. The worker passes the masked answers to `Command(resume=...)`. |
| `POST /api/runs/{id}/approve` | Send the observed version to approve. To edit, include the complete proposed `plan` with the desired changes and original `as_of`. Returns HTTP 202. The worker resumes with `{"action":"approve"}` or `{"action":"edit","edits":{...}}`. |
| `GET /api/runs/{id}/brief.json` and `/brief.md` | Download the completed brief. HTTP 409 indicates that execution is pending. |

A repeated identical decision at the same observed revision returns the current run. A conflicting or stale decision receives HTTP 409. Invalid payloads receive HTTP 422. The single worker processes one run at a time. The service admits up to eight running or queued investigations. [HTTP adapter](src/talent_scout/server.py) · [Worker and storage transactions](src/talent_scout/service.py)

| Location | Stored data and write rule |
| --- | --- |
| `runs.sqlite3` / `runs` | `id` primary key, status, current serialized API payload including version, optional unique idempotency key and request digest. Older resume-version and resume-digest columns support previously accepted requests. |
| `runs.sqlite3` / `decisions` | Composite primary key `(run_id, version)`, decision kind, request signature, masked resume command and target interrupt ID. The service inserts the decision and advances the run revision in one immediate transaction. |
| `checkpoints.sqlite3` | LangGraph's SQLite saver persists thread checkpoints and task writes, including pending interrupts. The worker resumes graph execution with synchronous checkpoint durability. |
| Snapshot JSON | An atomic capture of normalized jobs and source issues supports offline replay against a fixed date. |

Before sending a stored command, the worker binds it to the current LangGraph interrupt ID. After a restart it can replay that command while its interrupt is pending, publish the subsequent pause, or continue from an unfinished graph step. This prevents clarification answers from approving a later plan when the process stops between graph progress and publishing its API status. Older checkpoints pending their first fetch enter plan review. Older runs with an existing search use their collected evidence and can enter the same parallel analysis path. Their briefs preserve the original absence of an approval decision.

## Cross-run preferences

The service compiles its graph with LangGraph’s native `SqliteStore`. Each browser profile has a `preferences` item under the namespace `("reviewers", sha256(profile_token))` in `runs.sqlite3`. The item contains its saved currency. The per-thread `SqliteSaver` in `checkpoints.sqlite3` continues to hold the request and its interrupt state. New threads can use a preference before any earlier thread finishes.

Run admission validates the request, then checks its idempotency key and queue capacity. Within one SQLite write transaction, it calls the Store to read an inherited default or save a supplied currency and inserts the run with its effective currency. A failed insertion rolls back both changes. An identical retry returns the original run. Concurrent starts see accepted preferences in SQLite transaction order. An explicit USD and an omitted currency have different meanings for a profiled idempotent request. The worker and its resumed checkpoints use the frozen request.

The server issues a 256-bit opaque cookie with a one-year lifetime, `HttpOnly` and `SameSite=Lax`. Behind the configured HTTPS origin it uses a host-only `__Host-` cookie with `Secure`. The browser sends the cookie automatically. Neither the token nor its digest appears in a run URL, brief or graph state. Reading or approving a shared run leaves the viewer’s preference intact. The Azure demo keeps the same public hostname across worker restarts and stores its SQLite files on the managed OS disk. A different deployment hostname has its own browser cookies.

## Security and operating boundary

The service and model bind to loopback. An HTTPS reverse proxy can present the UI under an explicitly configured public origin. The HTTP adapter validates the Host header, browser Origin, request sizes and content type. The browser uses same-origin assets and APIs. Masking runs on request fields, human edits and provider text before their normal persistence and inference paths. Model tool arguments select from validated options, and the provider constructs requests to fixed Ashby hosts. The macOS offline launcher confines outbound sockets to loopback. The live launcher explicitly enables public job-board reads.

The service uses local files and run IDs for a single reviewer or an assessment demonstration. It has no account boundary between holders of the same run URL. Public model and provider rate, storage, and exposure limits depend on the deployment. Runtime, data and model provenance are recorded separately. [Dependency inventory](DEPENDENCIES.md)
