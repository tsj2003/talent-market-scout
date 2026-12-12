# Talent Market Scout rubric evaluation

**95/100 on the supplied rubric**, up from 82/100 on `f7a66c1` and 93/100 on `f575b1f`. The final application revision is `7633e2c`. This is a project evaluation by a separate AI reviewer using real employer postings, locally recorded Qwen replies, browser runs and reproducible software checks. The assessment organizer assigns its own grade. [Measured cases and judgments](evaluation/measurements.json) · [Verification report](VERIFICATION_REPORT.md)

| Rubric area | Original | Final | Basis |
| --- | ---: | ---: | --- |
| Graph architecture and state | 23/25 | **25/25** | Typed nested state, tested checkpoint compatibility and both decisions executed by graph edges. |
| Human review and robustness | 16/20 | **20/20** | All 11 original intake/workflow checks pass. Clarifying a discipline preserves the occupation and seniority. Both reviews resume on their original thread after a restart. |
| Output quality | 14/20 | **17/20** | The fixed New York salary cohort reconciles to applicable tiers. Empty searches abstain. Across 13 independently labeled postings, the release recovered 20 of 40 selected abilities. Some phrases overlap and some relevant capabilities remain absent. |
| Prompting and structured output | 10/15 | **13/15** | Qwen selected 59 valid source options across 13 postings. All 59 resolved to their source, and the reviewer judged 54 concrete and relevant. The model sometimes ranked weak options above a better capability. |
| Code quality and README | 9/10 | **10/10** | Public clone, locked setup, test suite, lint, strict typing and both package builds. The exporter recovered from a transient status read without repeating an approval. |
| Integrated stretch features | 5/5 | **5/5** | Editable plan, parallel LangGraph Send, bounded model retry, browser UI, public deployment and durable cross-run currency memory. |
| One-page write-up | 5/5 | **5/5** | Graph decisions, review lifecycle, measured failure modes and proposed validation against time-to-fill. |

## What changed between 93 and 95

The 93-point version asked Qwen to copy short evidence quotes. A first experiment asked it to identify a passage and copy a skill phrase. On the same 34 selected abilities that experiment recovered 12, compared with 14 on the published version. Long or truncated phrases failed source checks. That version stayed out of the public deployment.

The final version generates a bounded shortlist of capabilities from posting duties and qualifications. Each option carries its source wording and an evidence quote. Qwen selects integer IDs, and the application verifies, deduplicates and counts them. Source-grounded deterministic extraction also contributes skills. In the four-panel comparison, every model call produced a parseable reply in one attempt. All 104 final quotes were literal, three-to-eight-word substrings of the corresponding captured posting. [Model and graph](src/talent_scout/graph.py) · [Source phrases](src/talent_scout/keyphrases.py)

| Fixed panel | Postings | 93-point release | Final release |
| --- | ---: | ---: | ---: |
| Mixed business roles | 4 | 7/16 | 7/16 |
| Community recruiting and applied AI | 2 | 1/6 | 3/6 |
| Engineering, sales and public-sector counsel | 4 | 6/12 | 9/12 |
| Final untouched confirmation | 3 | 1/6 | 1/6 |
| **Selected abilities recovered** | **13** | **15/40** | **20/40** |
| **Concrete, supported labels among all emitted** | | **63/69 (91.3%)** | **95/104 (91.3%)** |

The final three postings and their labels were frozen before the reviewer saw the integer-based candidate’s output. They held at 1/6. One support posting described two different positions. A selected “testing” quote belonged to the neighboring role. A recruiting posting contributed the generic label “growing.” These cases limit confidence in skill coverage on a new role, even when a quote is verbatim. The panels are small, selectively labeled and adjudicated once. [Per-post claims and omissions](evaluation/measurements.json)

Two separate four-post technical panels compared the final graph to the original 82-point version on the same older capture. The paired baseline recovered 1/8 target skills on each panel. The final graph recovered 8/8 on the original engineering panel and 4/8 on the additional design, data, frontend and security panel. These figures use exact names and prespecified aliases. [Frozen labels](evaluation/skill-panels.json) · [Repeat the checks](evaluation/README.md)

## Salary and retrieval regressions

Cohere disclosed USD 275,000–335,000 for its California, New York and Washington tier. Applying that tier to the original nine comparable New York postings raised P25 from USD 290,000 to USD 305,000. The median remained USD 312,500 and P75 remained USD 355,500. The refreshed New York sample independently reproduces the corrected figures. [Employer source](https://jobs.ashbyhq.com/cohere/c4192057-43fa-45c9-a40e-6f29131bf11d) · [New York posting ledger](samples/clarified/evidence.csv)

On a frozen 90-day San Francisco capture, Product Designer recovered all nine labeled positives among 24 candidates. Both “ML Engineer” and “Machine Learning Engineer” recovered the two labeled positives in their four-candidate panel. None of those three queries returned an extra posting. [Retrieval measurements](evaluation/measurements.json)
