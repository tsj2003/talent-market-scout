# Verification report

## December 13 public release

Application revision `7633e2c` passed **127 tests** on macOS arm64 with Python 3.12.13. The suite ran under the loopback-only sandbox. Ruff lint and formatting, strict mypy, JavaScript syntax, the wheel and source distribution all passed. The packaged application contains all three browser assets. [Verification commands](README.md#verify) · [Published release](https://github.com/tsj2003/talent-market-scout/tree/7633e2c)

A separate AI reviewer scored the application **95/100**, following an 82-point baseline and a 93-point intermediate release. In a paired comparison of 13 real postings, selected-ability coverage improved from 15/40 to 20/40 and semantic precision held at 91.3%. All 59 model selections resolved to valid source options across all 13 postings. [Category scores and limitations](RUBRIC_EVALUATION.md) · [Per-post adjudication](evaluation/measurements.json)

## Public browser checks

Three investigations started at the public launcher, paused for review, resumed on their original threads and downloaded both formats. Chromium reopened the same run URLs and checked the actual **Hiring outlook** heading. The JSON validated and the Markdown matched the application renderer. The three-window searches used the model-selected jobs tool nine times across eight live boards, with zero reported source issues. [Public launcher](https://tsjj-talent-market-scout.static.hf.space/)

| Intake | Human review | Live evidence |
| --- | --- | --- |
| Data Analyst, Bangalore | Straight to plan approval, explicit INR | Zero matching postings across three windows. The visible brief abstained and omitted a salary band. |
| Engineer, Texas | Two clarification questions, then an edit to the posting target | The thread inherited INR, searched Austin and found zero matches. The visible brief abstained. |
| Product Designer, San Francisco | Straight to plan approval, USD and a target of six | Queries found 0, 4 and 9 matches. Six postings contributed comparable salaries. The visible outlook abstained below the ten-posting floor. |

The worker upgrade preserved the public hostname, its stored preferences and the pending plan review. The compatibility audit read 75 post-intake states across nine historical threads. Six replays from analysis or merge checkpoints finished with the model explicitly offline. A Quick Tunnel forwards the static launcher's visitors to a dedicated worker on the operator's Mac. The host needs to remain online and awake. [Operations](deploy/README.md)

## Reconciled reviewer samples

| Starting request | Distinct maximum matches | Retained | Comparable USD pay | Annual USD P25 / median / P75 |
| --- | ---: | ---: | ---: | --- |
| Software Engineer, San Francisco | 18 | 12 | 10 | 316,250 / 336,000 / 385,875 |
| Engineer, New York | 18 | 12 | 9 | 305,000 / 312,500 / 355,500 |

Both runs used the same fresh capture of 1,638 postings across eight boards and real local Qwen3 4B. Each CSV contains all query ranks and identifies the retained postings. The sample tests independently recompute the pay, coverage, employer and skill summaries, recency, citations and retained order. Both transcripts record the actual approval or edit. The release ran both workflows end to end on fresh SQLite storage. San Francisco finished in 55.9 seconds and New York in 55.4 seconds. Qwen selected 48 and 50 source-backed options respectively without a model warning. All 197 final skill quotes, including deterministic contributions, occur verbatim in the capture and contain three to eight words. [Sample index and replay details](samples/README.md) · [Sample reconciliation tests](tests/integration/test_published_samples.py)

An independent audit of the original nine New York salaries also reproduced the USD 305,000 lower quartile using the applicable employer tier. Pooling tiers in the earlier release gave USD 290,000. The corrected median remained USD 312,500 on that fixed cohort. [Tier selection](src/talent_scout/compensation.py) · [Source posting](https://jobs.ashbyhq.com/cohere/c4192057-43fa-45c9-a40e-6f29131bf11d)

## Regression coverage and limits

The unchanged intake and workflow audit passed 11/11 checks, up from 8/11. Six additional intakes initially passed 5/6 and passed 6/6 after the unnamed-city fix. Both reviews survived a SQLite restart. Frozen retrieval cases recovered all nine labeled Product Designer positions and both ML Engineer positions under either title spelling, with zero extra IDs. Schema probes rejected an unknown citation, contradictory evidence count and reversed quartiles. A temporary 503 during export recovered on the second GET. [Graph tests](tests/integration/test_graph.py) · [Schema and source tests](tests/unit/test_skill_evidence.py) · [Exporter tests](tests/integration/test_sample_export.py)

A literal citation establishes source traceability. A reviewer also judged the meaning of each emitted label. On 13 independently labeled postings 95/104 emitted labels were concrete and relevant. The last untouched panel returned one of six selected abilities. The shortlist can miss a core duty, a vague phrase can be chosen, and a multi-role posting can lead the system to attribute a duty to the wrong position. [Evaluation method](evaluation/README.md) · [One-page write-up](WRITEUP.md)

The eight boards favor technology employers. Salary statistics describe advertised base pay in the requested geography and currency. The hiring outlook uses demand without applicant supply or time-to-fill. The separately audited dependency stack includes grants outside the parent MIT/Apache-only production policy. [Dependency and model provenance](DEPENDENCIES.md)

The project used LangGraph and LangChain skills for workflow design, Webapp Testing for browser verification, and API Design, Security Best Practices and Code Review Excellence for boundary validation. The write-up was checked on one Letter page and one A4 page. The previously recorded 2:22 walkthrough demonstrates both review steps. [Walkthrough](DEMO.md)
