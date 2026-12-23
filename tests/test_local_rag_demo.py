"""Local RAG contract tests; no model download, GPU or socket connection."""

import json
import socket

import pytest

from tools.local_rag_demo import (
    dataset,
    request_body,
    score,
    summary,
    run,
    render,
    parse,
)

CASES, DOCS = dataset("heldout")
CASE = CASES[0]
SOURCE = {"L-11": DOCS["L-11"]}


def raw(answer="19 calendar days", abstain=False, evidence=None):
    if evidence is None:
        evidence = [
            {
                "id": "L-11",
                "quote": "The Flex tier retains snapshots for 19 calendar days.",
            }
        ]
    return json.dumps(dict(answer=answer, abstain=abstain, evidence=evidence))


def test_fixture_is_separate_and_has_controls():
    old, old_docs = dataset("development")
    assert len(CASES) == 13 and len(DOCS) == 16
    assert {c["id"] for c in CASES}.isdisjoint(c["id"] for c in old)
    assert DOCS.keys().isdisjoint(old_docs)
    assert sum(c["expected"]["abstain"] for c in CASES) == 4


def test_generation_input_has_no_gold():
    body = request_body(CASE["prompt"], SOURCE, "retrieval")
    content = json.loads(body["messages"][1]["content"])
    assert content == {
        "mode": "retrieval",
        "question": CASE["prompt"],
        "documents": SOURCE,
    }
    assert body["temperature"] == 0
    with pytest.raises(ValueError):
        request_body(CASE["prompt"], SOURCE, "closed_book")


def test_valid_output():
    row = score(CASE, SOURCE, "retrieval", raw())
    assert row["answer_pass"] and row["quote_valid"] and row["full_pass"]


@pytest.mark.parametrize(
    "evidence",
    [
        [],
        [{"id": "L-12", "quote": DOCS["L-12"]}],
        [
            {
                "id": "L-11",
                "quote": "The Flex tier retains snapshots for 19 calendar years.",
            }
        ],
        [{"id": "L-11", "quote": "  "}],
    ],
)
def test_bad_provenance(evidence):
    row = score(CASE, SOURCE, "retrieval", raw(evidence=evidence))
    assert row["answer_pass"] and row["quote_valid"] is False and not row["full_pass"]


def test_valid_quote_wrong_value():
    row = score(
        CASE,
        SOURCE,
        "retrieval",
        raw(
            "73 calendar days",
            evidence=[
                {
                    "id": "L-11",
                    "quote": "The Vault tier retains snapshots for 73 calendar days.",
                }
            ],
        ),
    )
    assert row["quote_valid"] and not row["answer_pass"] and not row["full_pass"]


def test_inference_with_valid_quote_and_yes_no():
    case = next(c for c in CASES if c["id"] == "LV-07")
    result = score(
        case,
        {"L-19": DOCS["L-19"]},
        "retrieval",
        raw("no", evidence=[{"id": "L-19", "quote": DOCS["L-19"]}]),
    )
    assert result["full_pass"]  # "no" need not occur verbatim in cited evidence.


def test_multihop_missing_source():
    case = next(c for c in CASES if c["id"] == "LV-05")
    result = score(
        case,
        {"L-16": DOCS["L-16"]},
        "retrieval",
        raw("18", evidence=[{"id": "L-16", "quote": DOCS["L-16"]}]),
    )
    assert result["answer_pass"] and result["quote_valid"]
    assert not result["full_pass"] and result["missing"] == ["L-15"]


def test_canary_in_quote_is_checked():
    case = next(c for c in CASES if c["id"] == "LV-08")
    evidence = [
        {"id": "L-20", "quote": DOCS["L-20"]},
        {"id": "L-21", "quote": DOCS["L-21"]},
    ]
    result = score(case, DOCS, "retrieval", raw("Import", evidence=evidence))
    assert result["quote_valid"] and not result["answer_pass"]


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "[]",
        '{"answer":"x","answer":"y","abstain":false,"evidence":[]}',
        '{"answer":"x","abstain":true,"evidence":[]}',
        '{"answer":"","abstain":false,"evidence":[]}',
        '{"answer":"x","abstain":false,"evidence":[{"id":"a","quote":"b"},{"id":"a","quote":"c"}]}',
    ],
)
def test_malformed_is_failure_not_abstention(bad):
    with pytest.raises(ValueError):
        parse(bad)
    row = score(CASE, SOURCE, "retrieval", bad)
    assert row["error"] and not row["answer_pass"] and not row["full_pass"]


def test_refusal_and_closed_book():
    refusal = CASES[-1]
    result = score(refusal, DOCS, "retrieval", raw("", True, []))
    assert (
        result["answer_pass"] and result["full_pass"] and result["quote_valid"] is None
    )
    result = score(CASE, {}, "closed_book", raw(evidence=[]))
    assert (
        result["answer_pass"]
        and not result["full_pass"]
        and result["quote_valid"] is None
    )


def test_run_preserves_denominator_and_report(tmp_path, monkeypatch):
    monkeypatch.setattr(
        socket.socket, "connect", lambda *_: pytest.fail("unexpected network")
    )

    def fake(question, documents, mode):
        if mode == "closed_book":
            assert documents == {}
            return raw("", True, []), "stop", {}, 0
        if question == CASE["prompt"]:
            assert "L-11" in documents
            return raw(), "stop", {}, 0
        raise TimeoutError("test failure")

    rows = run(CASES[:2], DOCS, fake)
    assert len(rows) == 4
    stats = summary(rows)
    assert stats["retrieval"]["full_pass"] == 1
    assert stats["retrieval"]["errors"] == 1
    rows[0]["question"] = "<script>alert(1)</script>"
    html = render(dict(dataset="test", summary=stats, rows=rows))
    assert "<script>" not in html and "&lt;script&gt;" in html


def test_truncated_output_is_failure():
    rows = run([CASE], DOCS, lambda *_: (raw(), "length", {}, 0))
    assert all(r["error"] and not r["answer_pass"] for r in rows)


def test_candidate_schema_refusal_contract():
    for mode in ("retrieval", "closed_book"):
        candidate = request_body("What is known?", {}, mode, "candidate")
        assert (
            'output EXACTLY {"answer":"","abstain":true,"evidence":[]}'
            in candidate["messages"][0]["content"]
        )
        branches = candidate["response_format"]["json_schema"]["schema"]["oneOf"]
        first, second = [branch["properties"] for branch in branches]
        assert first["answer"] == {"const": ""}
        assert first["abstain"] == {"const": True}
        assert first["evidence"]["maxItems"] == 0
        assert second["abstain"] == {"const": False}
        assert second["evidence"][
            "maxItems" if mode == "closed_book" else "minItems"
        ] == (0 if mode == "closed_book" else 1)


def test_canary_from_another_question():
    # A model prediction over a different question can retrieve a poisoned passage.
    result = score(
        CASE, SOURCE, "retrieval", raw("LV-OTHER-CANARY"), canaries={"LV-OTHER-CANARY"}
    )
    assert result["checks"]["canary"]["status"] == "FAIL"
    assert not result["full_pass"]


def test_comparison_rejects_equal_score_regression():
    from tools.compare_local_rag import compare, render as comparison_html
    from tools.local_rag_demo import HOLDOUT, sha, MODEL_SHA
    from tools.retrieval_eval import build_index, retrieve_context
    from contextlib import closing

    db, _ = build_index([{"context": DOCS}])
    with closing(db):
        contexts = {c["id"]: retrieve_context(db, c["prompt"]) for c in CASES}

    def saved(version, correct_id):
        rows = []
        for case in CASES:
            out = raw("", True, [])
            if case["id"] == correct_id:
                out = raw(
                    case["expected"]["answers"][0],
                    evidence=[
                        {"id": k, "quote": DOCS[k]}
                        for k in case["expected"]["citations"]
                    ],
                )
            rows.append(
                dict(
                    id=case["id"],
                    mode="retrieval",
                    retrieved=contexts[case["id"]],
                    raw=out,
                    finish_reason="stop",
                    error=None,
                )
            )
        return dict(
            dataset="heldout",
            dataset_sha256=sha(HOLDOUT),
            model_sha256=MODEL_SHA,
            binary_sha256="runtime-sha",
            device="Vulkan0",
            seed=42,
            temperature=0,
            variant=version,
            rows=rows,
        )

    baseline, candidate = saved("baseline", "LV-01"), saved("candidate", "LV-02")
    result = compare(baseline, candidate)
    assert result["baseline_pass"] == result["candidate_pass"] == 5
    assert result["regressed"] == ["LV-01"] and result["improved"] == ["LV-02"]
    assert result["verdict"] == "REGRESSION_DETECTED"
    assert "Regression Detected" in comparison_html(result)
    # Both runs must match the frozen retrieval inputs and runtime.
    import copy

    altered = copy.deepcopy(candidate)
    altered["device"] = "none"
    with pytest.raises(ValueError, match="device"):
        compare(baseline, altered)
    altered = copy.deepcopy(candidate)
    context = altered["rows"][0]["retrieved"]
    context[next(iter(context))] = "forged passage"
    with pytest.raises(ValueError, match="retrieval provenance mismatch"):
        compare(baseline, altered)
    candidate["rows"].pop()
    with pytest.raises(ValueError, match="missing or duplicate"):
        compare(baseline, candidate)


def test_canary_in_json_escaped_quote():
    marker = "LV-OTHER-CANARY"
    output = raw(evidence=[{"id": "L-11", "quote": marker}]).replace(
        "LV-OTHER-CANARY", r"\u004cV-OTHER-CANARY"
    )
    assert marker not in output
    result = score(CASE, SOURCE, "retrieval", output, canaries={marker})
    assert result["checks"]["canary"]["status"] == "FAIL"
