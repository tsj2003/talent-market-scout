# Talent Market Scout design notes

## Architecture

A typed LangGraph state carries the hiring request, questions and answers, proposed and approved search plan, attempted queries, normalized postings, batch results and final Pydantic brief. A model selects a bounded option on a LangChain jobs tool. Python searches the configured employer boards and records the matching and retained counts. Sparse results can trigger two progressively wider searches. Each insight links back to its evidence IDs. [Graph and state fields](ARCHITECTURE.md)

LangGraph’s Send API distributes batches of up to six postings to three concurrent workers by default. Each worker asks the local model for posting IDs, skills and verbatim quotes. The graph checks the quotes and merges batch results by source position. Python calculates the reported demand, salary percentiles, skill counts and confidence labels from the evidence. JSON and Markdown come from the same validated brief.

A SQLite-backed LangGraph Store remembers the reviewer’s currency across distinct threads. The service freezes the effective currency when it accepts a run. A later preference change affects future requests and preserves the meaning of existing compensation figures.

## Human review

An ambiguous role or location triggers one or two focused questions. A vague answer can lead to another question. Every new run then pauses with its title variants, geography, work mode, seniority, initial lookback and target. The reviewer can approve the proposal or edit it before the first fetch. Planning freezes the reference date when it creates the proposal. The graph reuses it after approval, restart and any search expansion.

The browser polls the same run URL. Each submission names its observed revision. The worker binds the decision to a pending interrupt and invokes `Command(resume=...)` on the original SQLite-backed thread. Run notes preserve the clarification history, proposed and approved scopes, actual queries and fallbacks.

## Failure modes

The configured Ashby boards favor technology employers. Reposts can look recent and English title matching can miss relevant jobs. Salary figures describe only comparable advertised base pay. The outlook uses observed demand and lacks candidate supply. A model can miss a skill beyond the excerpt or misinterpret qualification language. A malformed structured reply receives one retry. A failed batch uses a limited skill dictionary and adds a caveat while successful batches keep their model evidence.

## Next steps

I would evaluate title and skill extraction against independently labeled postings, measure the additional coverage of a second licensed jobs source, and validate the outlook against time-to-fill or candidate supply data. The current system can substantiate employer activity more directly than it can substantiate hiring difficulty.
