# Reproducing the market scout evaluation

The regression started from [f7a66c1](https://github.com/tsj2003/talent-market-scout/tree/f7a66c1). The assessment results combine software checks, published posting evidence, local Qwen inference, browser observations and reviewer judgments of the outputs.

## Checks available in a clone

Run `make setup` and `make verify` from the repository root. The published-sample tests recompute both salary bands from source rows, recalculate skill frequencies, check query ranks and retained order, check citations against the stated findings and compare each Markdown export with the JSON renderer. They use the committed briefs and CSVs. [Sample evidence](../samples/README.md) · [Independent arithmetic and citation checks](../tests/integration/test_published_samples.py)

The offline suite also includes SQLite restart and resume, stale and duplicate submissions, cross-run currency memory, source failure, parallel batch failure, contradictory payloads, location-specific pay and missing evidence. The public browser check creates two real investigations on the deployed app, downloads their briefs and verifies the displayed outlook and remembered currency.

```sh
.venv/bin/python scripts/verify_public.py https://talent-scout-qfrx24yhisfgc.centralindia.cloudapp.azure.com/
```

## Fixed skill coverage panels

The first two panels each contain four real postings and two prespecified capabilities per posting. The original panel sampled the San Francisco software-engineer cohort by posting-ID hash. The additional panel sampled design, data engineering, frontend and security roles by seeded hash. A match requires an accepted skill name or a listed equivalent on the correct posting. These labels cover selected skills and omit other valid qualifications. [Posting IDs and accepted names](skill-panels.json)

The runner supplies those postings directly to the approved graph. This isolates extraction from title retrieval. Tool selection, batch analysis, validation, aggregation and export use the real application and staged local model. The runner reports the input hash, missing postings, accepted quote counts, model warnings and terms found. The operator retains the exact historical captures locally. For a current-data repeat, use the commands below. The runner identifies any changed capture, even if all eight postings are still open.

```sh
make capture
.venv/bin/python scripts/evaluate_skill_panel.py data/ashby.json
```

The independent mixed-role review used a separate four-board sample. A reviewer labeled four abilities per role before inspecting the extractor. Precision counts only emitted labels that name an identifiable ability supported by their source passage. A verbatim quote can still refer to a customer, employer, or product category. The review records those as semantic errors. The reviewer subsequently froze two more comparison panels and a final three-post, six-ability confirmation panel. All four were paired against the 93-point release on the same captured postings. The final panel remained unseen by the implementation team until the scored model calls finished. A separate AI reviewer made the semantic judgments and graded the supplied rubric.
