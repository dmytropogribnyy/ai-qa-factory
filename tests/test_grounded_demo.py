"""Independent controls for retrieval, literal support and reference grading."""

import json
import socket

import pytest

from core.llm_eval_demo import load_cases
from tools.grounded_demo import benchmark, extract, grade, main, render, verify

QUESTION = "What is the first response target on the Standard plan?"
STANDARD = "Standard plan: first response within 12 business hours."
PREMIUM = "Premium plan: first response within 1 business hour."


def test_new_value_and_arbitrary_key():
    assert extract(QUESTION, {"new": STANDARD}) == (
        "12 business hours",
        {"new": STANDARD},
    )


@pytest.mark.parametrize(
    "context",
    [
        {},
        {"other": PREMIUM},
        {"a": STANDARD, "b": STANDARD.replace("12", "24")},
    ],
)
def test_refuse_missing_wrong_plan_or_conflict(context):
    assert extract(QUESTION, context) == ("", {})


@pytest.mark.parametrize(
    "answer,quotes",
    [
        ("12", {"absent": STANDARD}),
        ("12", {"b": STANDARD}),
        ("12", {"a": STANDARD + " Invented."}),
        ("12", {"a": STANDARD, "b": ""}),
        ("2", {"a": STANDARD}),
        ("24", {"a": STANDARD}),
        ("12", {}),
    ],
)
def test_reject_bad_evidence(answer, quotes):
    assert not verify(answer, quotes, {"a": STANDARD, "b": PREMIUM})


def test_true_quote_wrong_answer():
    case = next(c for c in load_cases() if c["id"] == "ref-01")
    row = grade(case, case["context"], "1 business hour", {"KB-101": PREMIUM})
    assert row["evidence"] is True
    assert row["checks"]["reference_match"]["status"] == row["status"] == "FAIL"


def test_right_answer_invented_quote():
    case = next(c for c in load_cases() if c["id"] == "ref-01")
    row = grade(
        case,
        case["context"],
        "8 business hours",
        {"KB-101": "Exactly 8 business hours"},
    )
    assert row["checks"]["reference_match"]["status"] == "PASS"
    assert row["evidence"] is False and row["status"] == "FAIL"


def test_missing_second_source_and_partial_credit():
    case = next(c for c in load_cases() if c["id"] == "cite-03")
    part = {"KB-305": case["context"]["KB-305"]}
    assert extract(case["prompt"], part) == ("", {})
    row = grade(case, part, "1 business hour", part)
    assert row["evidence"] and row["status"] == "FAIL"
    assert row["missing"] == ["KB-304"]


def test_replay_and_refusals(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(socket.socket, "connect", lambda *_: pytest.fail("network"))
    main()
    folder = tmp_path / "outputs/grounded-demo"
    data = json.loads((folder / "results.json").read_text(encoding="utf-8"))
    assert data == benchmark()
    probes = data["controls"]
    assert {
        k: (v["status"], v["evidence"], v["checks"]["reference_match"]["status"])
        for k, v in probes.items()
    } == {
        "Wrong plan": ("FAIL", True, "FAIL"),
        "Invented quote": ("FAIL", False, "PASS"),
    }
    assert render(data) == (folder / "report.html").read_text(encoding="utf-8")
    assert (data["documents"], data["scored"], data["top1"], data["top3"]) == (
        34,
        20,
        17,
        19,
    )
    rows = {r["id"]: r for r in data["rows"]}
    assert len(rows) == 24
    assert {k for k, r in rows.items() if r["status"] == "FAIL"} == {
        "cite-03",
        "conf-03",
        "conf-04",
    }
    assert rows["cite-03"]["missing"] == ["KB-305"]
    assert data["verified"] == data["answered"] == data["correct"] == 17
    for i in range(1, 5):
        row = rows[f"abs-{i:02}"]
        assert row["output"] == {"abstain": True, "answer": "", "citations": []}
        assert row["evidence"] is None and row["status"] == "PASS"
    rows["abs-01"]["question"] = "<script>alert(1)</script>"
    assert "<script>" not in render(data)
