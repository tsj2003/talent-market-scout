# Verification report

## December 14 Azure deployment

The direct Azure HTTPS workspace serves the application, jobs tool and local Qwen3 4B from a dedicated Ubuntu VM in Central India. The guest bootstrapped from repository revision `8ba3076`. Azure provider validation and the infrastructure preview passed. The only public inbound rules are for HTTP and HTTPS. The app and model listen on loopback. The release check passed 127 tests, Ruff, strict mypy, JavaScript validation, and both Python package builds. [Azure workspace](https://talent-scout-qfrx24yhisfgc.centralindia.cloudapp.azure.com/) · [Deployment files](deploy/azure/README.md)

An anonymous Chromium session completed two San Francisco investigations. Each model-selected search found 17 matches across eight live Ashby boards with zero reported board errors. The first run used a target of one posting and an explicit EUR preference. After the worker restarted, the second run inherited EUR, paused for two clarification answers, reloaded its review, and analyzed the seven postings approved by the reviewer. A separate browser profile had no saved currency. Both JSON downloads passed Pydantic validation and both Markdown downloads matched the renderer. The second brief contained 35 skill citations. One model request reached the three-minute timeout and the brief recorded the deterministic fallback. The public check took about six minutes, including the Azure management operation between runs. [Browser check](scripts/verify_public.py)

A third investigation provided the 84-second agent-running demo. Two model-selected searches returned seven and then 20 matching New York City postings. The approved target was 10, of which seven had comparable salaries. The agent grounded 18 model selections across four postings and recorded the fallback for affected steps. The downloaded brief reconciled with the Markdown, and the displayed TypeScript excerpt matched the employer’s public posting. Both Azure-hosted MP4s matched their repository bytes, served HTTP 206 byte ranges and played and sought successfully in a signed-out browser. [Recordings](DEMO.md)

## December 13 public release

Application revision `7633e2c` passed **127 tests** in 44.39 seconds on macOS arm64 with Python 3.12.13. A separate clone of the public repository at `37ff7d1`, which includes the final samples, passed the same **127 tests** in 48.79 seconds. Both ran `make verify` with the loopback-only test sandbox. Ruff lint and formatting, strict mypy on 36 source files, JavaScript syntax, the wheel and the source distribution all passed in both checkouts. The deployed wheel’s SHA-256 was `67ae976b1f857f2f8cf3dc7bde67bbfb8e5e02678248523cc297969764a35871`. Its three browser assets matched the deployed files. [Verification commands](README.md#verify) · [Public clone revision](https://github.com/tsj2003/talent-market-scout/tree/37ff7d1) · [Release measurements](evaluation/measurements.json)

A separate AI reviewer scored the application **95/100**, following an 82-point baseline and a 93-point intermediate release. In a paired comparison of 13 real postings, selected-ability coverage improved from 15/40 to 20/40 and semantic precision held at 91.3%. All 59 model selections resolved to valid source options across all 13 postings. [Category scores and limitations](RUBRIC_EVALUATION.md) · [Per-post adjudication](evaluation/measurements.json)

## Public browser checks

Chromium completed **five investigations** from the public launcher. Each downloaded brief passed Pydantic validation and its Markdown matched the application renderer. For the three original regressions, Chromium also reopened the completed run URLs and checked the **Hiring outlook** heading. Those searches used the model-selected jobs tool nine times across eight live boards, with zero reported source issues. [Public launcher](https://tsjj-talent-market-scout.static.hf.space/) · [Release measurements](evaluation/measurements.json)

| Intake | Human review | Live evidence |
| --- | --- | --- |
| Data Analyst, Bangalore | Straight to plan approval, explicit INR | Zero matching postings across three windows. The visible brief abstained and omitted a salary band. |
| Engineer, Texas | Two clarification questions, then an edit to the posting target | The thread inherited INR, searched Austin and found zero matches. The visible brief abstained. |
| Product Designer, San Francisco | Straight to plan approval, USD and a target of six | Queries found 0, 4 and 9 matches. Six postings contributed comparable salaries. The visible outlook abstained below the ten-posting floor. |

All three displayed **Insufficient posting evidence**. Their JSON exports set `outlook.evidence_status` to `insufficient_evidence`. The older three-value `outlook.level` field retains its `Competitive` default, so clients must check the status before displaying a grade.

The other two investigations exercised currency memory. A reviewer specified EUR for Software Engineer in San Francisco and set a target of one posting. The next run, Engineer in California, inherited EUR without sending a currency field. The reviewer reloaded the clarification form, narrowed the search to Software Engineer in San Francisco, reloaded the plan, and changed the target to seven. It found 18 matches, analyzed seven and retained the same thread. A separate browser profile had no saved currency. [Public browser test](scripts/verify_public.py)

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
