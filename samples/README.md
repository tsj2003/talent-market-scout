# Sample runs

Both investigations ran on 12 December 2026. Local Qwen3 4B selected the searches through the jobs tool, and eight public Ashby boards responded to all three queries. Each run had an analysis target of 12 postings.

| Original request | What the reviewer saw | Search results | Downloads |
| --- | --- | --- | --- |
| Software Engineer, San Francisco | Skipped clarification and went straight to plan approval. The reviewer accepted the proposed plan. | 18 matches in 21 days. Of the 12 analyzed postings, 10 had comparable USD base pay. | [Questions and approval](clear/questions.md) · [Markdown brief](clear/brief.md) · [JSON brief](clear/brief.json) · [Posting evidence](clear/evidence.csv) |
| Engineer, New York | Answered two questions to specify Software Engineer in New York City. The reviewer edited the initial lookback from 30 to 28 days and approved the plan. | The first query found 7 matches in 19 days. The expanded query found 20 in 43 days, including those first 7. Of the 12 analyzed postings, 9 had comparable USD base pay. | [Questions and answers](clarified/questions.md) · [Markdown brief](clarified/brief.md) · [JSON brief](clarified/brief.json) · [Posting evidence](clarified/evidence.csv) |

## Check a finding

The CSVs list every matching posting recovered by replaying the recorded queries against an independent capture from the same day. A numbered attempt column gives a posting’s rank in that query. The 12 rows with a `retained_order` correspond to the numbered sources in the Markdown brief. Their salary and skill values come from the original analysis. For example, sorting the midpoints of the ten comparable San Francisco pay ranges gives a median annual base pay of USD 336,000. Employer links may change as openings close.

## Run the scenarios again

Start the app with `SCOUT_TARGET=12 make serve-live`. In a second terminal, run `.venv/bin/python scripts/export_samples.py`. The exporter creates two new investigations and writes their briefs and review transcripts under `data/sample-exports/`. Live inventory and model choices can change the results.
