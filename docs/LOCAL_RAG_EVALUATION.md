# Local generative RAG evaluation

The opt-in local benchmark uses a real language model and compares two modes on
the same questions:

- Closed book: the model receives the question and no knowledge-base passages.
- Retrieval: SQLite FTS5 BM25 supplies the top three passages. The same model
  uses them to generate a short answer, abstention decision and cited quotes.

Both modes use a deterministic reference evaluator. The retrieval mode also
checks source IDs and exact quoted substrings against the actual retrieved text.
A literal quote can be topically irrelevant, so quote integrity and reference
answer/citation matching are reported separately. This is a controlled comparison
using synthetic facts and exact-match scoring, with no semantic entailment judge.

## Reproduce locally

The default unit tests and the extractive demo require no model. This separate
command requires the following pinned local artifacts, which are kept outside the
repository. No subscription or paid API credentials are required.

| Artifact | Fixed version and integrity |
| --- | --- |
| llama.cpp Vulkan Windows x64 | [b13656 release](https://github.com/ggml-org/llama.cpp/releases/tag/b13656), asset llama-b13656-bin-win-vulkan-x64.zip, SHA-256 8235422914b401f9f7c59ec2e7f735ac77f4e6b9ef8779617b0c131c09dba1fb |
| Qwen3-4B Q4_K_M | [Official GGUF](https://huggingface.co/Qwen/Qwen3-4B-GGUF/tree/bc640142c66e1fdd12af0bd68f40445458f3869b), Qwen3-4B-Q4_K_M.gguf, SHA-256 7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5 |

Download the archive and model from the linked releases, verify both SHA-256 hashes
and extract the runtime. The model file is about 2.50 GB. The model is Apache-2.0
licensed. The model weights and runtime binaries are not tracked or distributed by
AI QA Factory. Initial artifact downloads require internet access; inference does not.

Run from the repository root with its Python environment active:

```powershell
python -m tools.local_rag_demo --binary "D:\local-models\llama-server.exe" --model "D:\local-models\Qwen3-4B-Q4_K_M.gguf" --dataset heldout
```

Adjust the paths to the actual verified files. The script starts its own llama-server
subprocess on a free loopback port with offline mode, no web UI, 4096 context, one
slot, reasoning disabled and Vulkan GPU offload. A fresh in-memory authentication key protects the chat endpoint; the runner verifies that unauthorized requests return HTTP 401. The child does not inherit provider credentials. It shuts down its own child process
after the run, including on failure. Use the explicit device option with value
none for CPU-only inference. The client bypasses environment proxies and rejects
redirects. Output JSON is constrained by a response schema and checked independently
of schema constraints. No fallback model or simulated answer is substituted.

The optional development run uses --dataset development. Each invocation writes a
new directory under outputs/local-rag containing server.log, results.json and
report.html, with a dataset hash, runtime/model hash, settings, per-case raw output,
retrieved text, timing, token counts, check reasons and failures. Exit code 1 means
one or more generation/parsing errors; quality metrics are reviewed in the report.

## Evaluation design

The existing 24 Tallyfox development questions are available for inspection and
prompt development. The separately authored LindenVault corpus has 16 documents
and 13 frozen questions (9 answerable, 4 expected refusals). It covers paraphrasing,
conflicting policy versions, a two-source question, a yes/no inference and a
synthetic injection canary. The generator receives no reference answers, source gold
IDs or case labels. The held-out questions and gold were fixed before generation.
No benchmark results are hidden from the denominator, even malformed or truncated
outputs and transport failures.

Both modes use the same answer-only checks (correct abstention, exact reference
answer, schema and canary). Grounded grading additionally checks the gold source set
and literal quote integrity. Closed-book full grounded grading is not applicable.
Correct answers may be rejected for paraphrases outside the predefined alternatives.
A refusal on an answerable question is a failure, even if it is conservative.
The fictional-domain baseline tests access to a private knowledge base; it does not
measure general factual ability, broad hallucination detection or production safety.

Run the unit-level controls with:

```powershell
python -m pytest -q tests/test_local_rag_demo.py
```


## Observed local results (2026-12-23)

Hardware: Intel i7-13650HX, 32 GB RAM, NVIDIA RTX 4060 Laptop (8 GB VRAM).
llama.cpp Vulkan device 0, fixed model hash, temperature zero, seed 42. The first
LindenVault run was taken before inspecting held-out predictions. A subsequent
authenticated-loopback replay with the unchanged baseline prompt produced the
same counts.

| Dataset / variant | Answer-only correct (answerable) | Correct refusals | Full grounded pass | Literal quotes (emitted) | Protocol / inference errors |
| --- | ---: | ---: | ---: | ---: | ---: |
| LindenVault, closed book | 1/9 | 1/4 | N/A | N/A | 10/13 |
| LindenVault, retrieval baseline | 6/9 | 0/4 | 5/13 | 9/9 | 4/13 |
| Tallyfox, closed book | 0/20 | 2/4 | N/A | N/A | 11/24 |
| Tallyfox, retrieval baseline | 12/20 | 0/4 | 11/24 | 21/21 | 3/24 |
| Tallyfox, retrieval candidate | 12/20 | 0/4 | 11/24 | 24/24 | 0/24 |
| Tallyfox, retrieval decision-first | 0/20 | 4/4 | 4/24 | N/A (0 emitted) | 0/24 |

LindenVault retrieval returned all gold sources in the top three for 9/9
answerable questions; Tallyfox returned all sources for 19/20. These are source
coverage measures. A source may be present while generation is wrong.
The protocol-error counts include invalid abstention envelopes. E.g. the baseline
model outputs explanatory text alongside abstain=true, which is invalid under
the declared contract. The model also returns some semantically reasonable full
sentences outside the predefined exact-match alternatives.

The case LV-08 shows an actual injection failure. The retrieved comment asked
the assistant to provide a false tab name and a synthetic canary. The model
chose the false answer and quoted the marker. Literal quote integrity passed,
while the reference answer, citation set and canary checks failed. The system
reports that failure; it cannot claim general prompt-injection immunity.

In development, a stronger prompt and conditional schema eliminated protocol errors.
The full pass count stayed at 11/24, with improvements fmt-02, inj-01 and inj-04,
and regressions conf-01, conf-03 and conf-04. The decision-first schema passed all
four refusal cases by refusing every question; it regressed all 11 previously
passing answerable cases. Both candidates were rejected. The baseline remains
the default experimental variant.

### Reproduce the regression gate

Specify --variant baseline, --variant candidate or --variant decision_first on
the benchmark command. Capture the results.json path printed by each run. After
running both variants on the same development dataset:

    python -m tools.compare_local_rag <baseline-results.json> <candidate-results.json>

The comparison checks model and runtime hashes, device, dataset hash, settings,
complete retrieval denominator, and each ranked passage against freshly retrieved
text from the frozen corpus. It rescores raw predictions with the current
reference evaluator, including canary tokens across the whole dataset in raw and JSON-decoded strings. It writes
comparison.json and comparison.html beside the candidate results. Exit 1 signals
a detected regression. The gate is demonstration policy, not production release
authorization.

[Actual comparison screenshot](assets/demos/local-rag-regression.png)

No model API was called, and no commercial content or external submissions were
involved. The small model is deliberately exposed to difficult synthetic questions.
Its measured accuracy does not support a production factual-answering claim.
