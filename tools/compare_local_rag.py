"""Compare completed local RAG runs using the same evaluator and frozen references."""

import argparse
import json
from contextlib import closing
from html import escape
from pathlib import Path

from tools.local_rag_demo import dataset, score, sha, HOLDOUT, ROOT
from tools.retrieval_eval import build_index, retrieve_context


def compare(baseline, candidate):
    for field in (
        "dataset",
        "dataset_sha256",
        "model_sha256",
        "binary_sha256",
        "device",
        "seed",
        "temperature",
    ):
        if baseline[field] != candidate[field]:
            raise ValueError(f"incomparable reports: {field}")
    cases, docs = dataset(baseline["dataset"])
    source = (
        HOLDOUT
        if baseline["dataset"] == "heldout"
        else ROOT / "fixtures/llm_eval_demo/cases.json"
    )
    if baseline["dataset_sha256"] != sha(source):
        raise ValueError("dataset differs from saved runs")
    by_id = {c["id"]: c for c in cases}
    markers = {c["canary"] for c in cases if c.get("canary")}
    db, _ = build_index([{"context": docs}])
    with closing(db):
        contexts = {c["id"]: retrieve_context(db, c["prompt"]) for c in cases}

    def evaluate(report):
        rows = [r for r in report["rows"] if r["mode"] == "retrieval"]
        if len(rows) != len(cases) or {r["id"] for r in rows} != set(by_id):
            raise ValueError("missing or duplicate retrieval predictions")
        out = {}
        for row in rows:
            case = by_id[row["id"]]
            expected_context = contexts[row["id"]]
            actual_context = row["retrieved"]
            if list(actual_context.items()) != list(expected_context.items()):
                raise ValueError(f"retrieval provenance mismatch: {row['id']}")
            result = score(
                case, row["retrieved"], "retrieval", row["raw"], canaries=markers
            )
            out[row["id"]] = (
                result["full_pass"]
                and row.get("finish_reason") == "stop"
                and not row["error"]
            )
        return out, {r["id"]: r["retrieved"] for r in rows}

    before, before_sources = evaluate(baseline)
    after, after_sources = evaluate(candidate)
    if before_sources != after_sources:
        raise ValueError("retrieved texts differ; cannot isolate prompt/schema effects")
    better = sorted(k for k in before if not before[k] and after[k])
    worse = sorted(k for k in before if before[k] and not after[k])
    return dict(
        dataset=baseline["dataset"],
        baseline=baseline.get("variant", "baseline"),
        candidate=candidate.get("variant", "baseline"),
        total=len(before),
        baseline_pass=sum(before.values()),
        candidate_pass=sum(after.values()),
        improved=better,
        regressed=worse,
        verdict="REGRESSION_DETECTED" if worse else "IMPROVED" if better else "STABLE",
        cases=[dict(id=k, baseline=before[k], candidate=after[k]) for k in before],
    )


def render(result):
    rows = []
    for case in sorted(
        result["cases"],
        key=lambda r: (not (r["baseline"] and not r["candidate"]), r["id"]),
    ):
        b, c = ("PASS" if case[k] else "FAIL" for k in ("baseline", "candidate"))
        rows.append(
            f"<tr><td>{escape(case['id'])}</td><td>{b}</td><td>{c}</td><td>"
            f"{'Regression' if b == 'PASS' and c == 'FAIL' else 'Improvement' if b == 'FAIL' and c == 'PASS' else 'Unchanged'}</td></tr>"
        )
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
    <title>AI QA Factory | Regression gate</title><style>
    body{{font:16px/1.5 system-ui;max-width:1080px;margin:4% auto;padding:0 4%;background:#f4f7fa;color:#172e45}}
    header{{background:#122c46;color:white;padding:28px}}.metrics{{display:flex;flex-wrap:wrap;gap:12px;margin:18px 0}}
    article{{flex:1 1 145px;background:white;padding:16px;border-top:4px solid #08786d}}
    strong{{display:block;font-size:28px}}.bad{{color:#9e331a}}table{{width:100%;border-collapse:collapse;background:white}}
    th,td{{padding:10px;text-align:left;border-bottom:1px solid #e1e7ee}}tr:nth-child(even){{background:#f8fafc}}
    </style><header>AI QA FACTORY &nbsp; / &nbsp; LOCAL MODEL EVALUATION
    <h1>{escape(result["verdict"].replace("_", " ").title())}</h1>
    <p>{escape(result["dataset"])} | Frozen reference answers and retrieved passages | Real local inference</p></header>
    <div class="metrics"><article>{escape(result["baseline"])}<strong>{result["baseline_pass"]}/{result["total"]}</strong>Grounded passes</article>
    <article>{escape(result["candidate"])}<strong>{result["candidate_pass"]}/{result["total"]}</strong>Grounded passes</article>
    <article>Improved<strong>{len(result["improved"])}</strong>cases</article>
    <article>Regressed<strong class="bad">{len(result["regressed"])}</strong>cases</article></div>
    <p>Every response is rescored against the same reference set and literal evidence checks.
    A candidate with any regression is rejected by this demonstration policy.</p>
    <table><thead><tr><th>Case</th><th>Baseline</th><th>Candidate</th><th>Change</th></tr></thead><tbody>{"".join(rows)}</tbody></table></html>"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    baseline, candidate = [
        json.loads(p.read_text(encoding="utf-8"))
        for p in (args.baseline, args.candidate)
    ]
    result = compare(baseline, candidate)
    folder = args.candidate.resolve().parent
    (folder / "comparison.json").write_text(
        json.dumps(result, indent=2), encoding="utf-8"
    )
    (folder / "comparison.html").write_text(render(result), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "cases"}, indent=2))
    print(folder / "comparison.html")
    return int(result["verdict"] == "REGRESSION_DETECTED")


if __name__ == "__main__":
    raise SystemExit(main())
