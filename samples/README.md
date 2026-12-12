# Sample runs

These investigations used a 13 December 2026 reference date, local Qwen3 4B and a saved capture of 1,638 public postings from eight Ashby boards. The capture finished at 00:21 India time on 13 December. Qwen selected all three searches through the bound jobs tool. No board errors were recorded. Each reviewer approved a target of 12 postings.

Each run used a fresh SQLite thread and executed the complete graph with the bound jobs tool and local Qwen. For skill analysis, Qwen selected integer IDs from each posting’s shortlist of capabilities and source quotes. The graph checked that each selection belonged to the referenced posting and counted each accepted capability once per posting.

| Original request | Human review | Search results | Artifacts |
| --- | --- | --- | --- |
| Software Engineer, San Francisco | The request went directly to plan approval. The reviewer accepted the proposed plan. | 18 matches in 21 days. 12 retained, 10 with comparable USD base pay. | [Questions and approval](clear/questions.md) · [Markdown brief](clear/brief.md) · [JSON brief](clear/brief.json) · [Posting evidence](clear/evidence.csv) |
| Engineer, New York | The reviewer answered two questions, specified Software Engineer in New York City and changed the initial lookback from 30 to 28 days. | 7 matches in 19 days, then 18 matches in 43 days. 12 retained, 9 with comparable USD base pay. | [Questions and answers](clarified/questions.md) · [Markdown brief](clarified/brief.md) · [JSON brief](clarified/brief.json) · [Posting evidence](clarified/evidence.csv) |

## Check a finding

Each CSV lists the postings matched by every recorded search. The attempt columns give each posting’s rank in that query. A numbered `retained_order` identifies an analyzed posting and its source in the Markdown. Each JSON source includes the counted skills and their short supporting quotes, and each comparable salary includes its selected range and any geographic tier. Employer links can expire when openings close.

For San Francisco, the median of the 10 comparable salary midpoints was USD 336,000. In New York, 9 comparable postings gave an annual USD band of 305,000–355,500, with a median of 312,500. The independent sample tests recalculate the percentiles, counts and citations from the artifacts in a clone. [Sample tests](../tests/integration/test_published_samples.py)

Both runs completed with zero model warnings. The checkpoints retained 48 grounded model mentions across 12 San Francisco postings and 50 across 12 New York postings. Combining these observations with deterministic extraction produced 98 cited skill mentions for San Francisco and 99 for New York. All 197 quotes occur verbatim in the captured source descriptions.

## Run the scenarios again

After setup, run the following commands from the repository root. The capture uses the current boards, so results can change as postings open and close. The default reference date is the current UTC date.

```sh
make capture
SCOUT_TARGET=12 make serve
```

In another terminal, run the exporter against that same local service and capture. It starts two new investigations and writes the transcripts, both brief formats and CSV evidence to `data/sample-exports/`.

```sh
.venv/bin/python scripts/export_samples.py --snapshot data/ashby.json
```

These runs started the worker with `--as-of 2026-12-13` to fix the reference date for replay. The capture has SHA-256 `d3519e4013c20a0bbd100bbd0286bf47e1d4bdeb5f4f70ddaea918d27f23d796`. [Setup instructions](../README.md)
