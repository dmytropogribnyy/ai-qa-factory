# Can a real citation support the wrong answer?

**Yes.** One support article lists both plans. "1 business hour" appears in KB-101
and describes Premium. The Standard target is **8 business hours**. A test substitutes
the Premium sentence and checks that provenance passes while reference matching fails.
Another test keeps the right answer and invents a sentence. This time provenance fails.

## Run the review

From the repository root with the project environment active and SQLite FTS5 available,
run `python -m tools.grounded_demo`. Open `outputs/grounded-demo/report.html` in a browser.
The adjacent `results.json` includes ranked IDs, evidence, accepted answers and check reasons.
A rerun replaces these two local files. The command reports measurements and exits normally
even with missed questions. Run `python -m pytest -q tests/test_grounded_demo.py` to enforce
the recorded expectations. No model key, browser or network is needed for either command.

## What the numbers mean

| Check | Result | Interpretation |
| --- | ---: | --- |
| All required sources at rank 1 | 17/20 | A two-source case cannot pass at rank 1 |
| All required sources in top 3 | 19/20 | Four questions without references excluded |
| Correct answer with required evidence | 17/20 | Three missed answers count against coverage |
| Literal evidence | 17/17 | Only emitted answers enter this denominator |
| Expected refusals | 4/4 | Empty answer, empty citations |
| End-to-end | 21/24 | Correct answers plus correct refusals |

The SQLite index contains 34 unique documents from the same synthetic Tallyfox development
set. BM25 ranks by question text with source ID as the tie-breaker. The extractor sees
only the question and top three passages. It selects a single matching span by English
question type and word overlap, skipping sentences with multiple candidate values.
Conflicting best values, unsupported types and explicit cross-document requests lead
to abstention. The verifier checks each ID and exact quote against retrieval and looks for
the answer within a quote. The existing output evaluator separately checks strict JSON,
abstention, normalized exact answers, required IDs and synthetic canaries where applicable.

## Walk through the failures

| Case | What happened | What to investigate |
| --- | --- | --- |
| cite-03 | KB-201, KB-304 and KB-101 retrieved. Required KB-305 missing. | Separate retrieval coverage from the extractor's lack of multi-source reasoning. Even complete retrieval alone would be insufficient. |
| conf-03 | Two policy versions give different closure periods. | Resolve supersession before picking a duration. |
| conf-04 | Premium-only access implies a negative answer for Standard. | An inferred yes/no answer has no literal span here. |

The four refusal controls cover monthly price (abs-01), Canadian hosting (abs-02),
a named engineer (abs-03) and email attachment size (abs-04). All four question types
fall outside the current rules. Their success gives little evidence about unfamiliar
questions that resemble supported ones.

## Pair with LLM output evaluation

Run `python tools/run_llm_eval_demo.py` to compare two prepared response sets.
The candidate moves from 8 to 17 passes out of 24, with 12 improvements and three
regressions (ref-04, cite-03, inj-04). The comparison returns
`REGRESSION_DETECTED` and exit code 1 by design. See [evaluation details](LLM_EVALUATION.md).

Both exercises use synthetic fixtures. The extraction rules were developed against these cases.
There is no held-out accuracy estimate, semantic entailment check or live model generation.
