"""Offline extractive QA benchmark. Run with python -m tools.grounded_demo."""

import json
import re
from contextlib import closing
from html import escape
from pathlib import Path

from core.llm_eval_demo import evaluate_output, load_cases
from tools.retrieval_eval import build_index, retrieve_context

# English span types. Ignore unsupported questions rather than copying the top hit.
RULES = (
    (
        r"how long|how many days|response target|valid",
        r"\b\d+ (?:business )?(?:hours?|days?|minutes?)\b",
    ),
    (r"\bport\b", r"\bport (\d+)\b"),
    (r"weekday", r"\b(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day\b"),
    (r"priority code", r"\b[A-Z]\d+\b"),
    (r"rate limit", r"\b\d+ requests per \w+"),
    (r"how many", r"\b(?:up to|maximum of) (\d+)\b"),
    (r"date format", r"\bISO \d+\b"),
    (r"file format", r"delivered as ([^.]+)"),
    (r"which role", r"approved by ([^.]+)"),
    (r"phone number", r"\+\d+(?:-\d+)+"),
    (r"menu action", r"choose ([^.]+)"),
    (r"which browsers", r"supports ([^.]+)"),
)
STOP = set(
    "how what in a an the of are is on do by for does to with which long and can".split()
)


def terms(text):
    return {
        w.removesuffix("s")
        for w in re.findall("[a-z0-9]+", text.lower())
        if w not in STOP
    }


def extract(question, context):
    """Return one verbatim span and its sentence, or an empty pair."""
    query = question.lower().split("according to the documents,")[-1]
    if re.search(r"\bthat includes\b|cite every|yes or no", query):
        return "", {}
    pattern = next((p for hint, p in RULES if re.search(hint, query)), None)
    if not pattern:
        return "", {}
    plan = re.search(r"\b(\w+) plan\b", query)
    candidates = []
    for key, body in context.items():
        for sentence in re.split(r"(?<=[.!?])\s+", body):
            if plan and plan[1] not in {"a", "the"} and plan[0] not in sentence.lower():
                continue
            overlap = len(terms(query) & terms(sentence))
            if overlap < 2:
                continue
            matches = list(re.finditer(pattern, sentence))
            if len(matches) == 1:
                match = matches[0]
                candidates.append(
                    (overlap, match.group(match.lastindex or 0), key, sentence)
                )
    if not candidates:
        return "", {}
    score, answer, source, quote = max(candidates, key=lambda x: x[0])
    if any(n == score and value != answer for n, value, _, _ in candidates):
        return "", {}
    return answer, {source: quote}


def verify(answer, quotes, context):
    """Check literal provenance independently of reference grading."""
    if not answer.strip() or not quotes:
        return False
    return all(
        key in context and quote.strip() and quote in context[key]
        for key, quote in quotes.items()
    ) and any(
        re.search(r"(?<!\w)" + re.escape(answer) + r"(?!\w)", q)
        for q in quotes.values()
    )


def grade(case, context, answer, quotes):
    out = dict(answer=answer, abstain=not answer, citations=list(quotes))
    result = evaluate_output(case, json.dumps(out))
    evidence = verify(answer, quotes, context) if answer or quotes else None
    gold = case["expected"]["citations"]
    return dict(
        id=case["id"],
        question=case["prompt"],
        retrieved=list(context),
        required=gold,
        missing=sorted(set(gold) - context.keys()),
        accepted=case["expected"]["answers"],
        output=out,
        quotes=quotes,
        evidence=evidence,
        checks=result["checks"],
        status="FAIL" if evidence is False else result["status"],
    )


def controls(cases, db):
    """Deliberately corrupt one prediction after retrieval. Excluded from scores."""
    case = next(c for c in cases if c["id"] == "ref-01")
    context = retrieve_context(db, case["prompt"])
    return {
        "Wrong plan": grade(
            case,
            context,
            "1 business hour",
            {"KB-101": "Premium plan: first response within 1 business hour."},
        ),
        "Invented quote": grade(
            case,
            context,
            "8 business hours",
            {"KB-101": "Exactly 8 business hours guaranteed."},
        ),
    }


def benchmark():
    cases = load_cases()
    db, count = build_index(cases)
    rows = []
    with closing(db):
        probes = controls(cases, db)
        for case in cases:
            context = retrieve_context(db, case["prompt"])
            rows.append(grade(case, context, *extract(case["prompt"], context)))
    scored = [r for r in rows if r["required"]]
    return dict(
        controls=probes,
        documents=count,
        cases=len(rows),
        scored=len(scored),
        top1=sum(set(r["required"]).issubset(r["retrieved"][:1]) for r in scored),
        top3=sum(not r["missing"] for r in scored),
        answered=sum(not r["output"]["abstain"] for r in rows),
        verified=sum(r["evidence"] is True for r in rows),
        correct=sum(r["status"] == "PASS" for r in scored),
        correct_refusals=sum(not r["required"] and r["status"] == "PASS" for r in rows),
        passed=sum(r["status"] == "PASS" for r in rows),
        rows=rows,
    )


def render(report):
    """Standalone, escaped review surface. Failures appear first."""
    rows = []
    for r in sorted(report["rows"], key=lambda row: row["status"] == "PASS"):
        evidence = "<br>".join(
            f"<b>{escape(k)}</b> {escape(v)}" for k, v in r["quotes"].items()
        )
        issues = [
            name for name, check in r["checks"].items() if check["status"] == "FAIL"
        ]
        if r["evidence"] is False:
            issues.append("invalid quote")
        if r["missing"]:
            issues.append("missing " + ", ".join(r["missing"]))
        answer = r["output"]["answer"] or "Abstained"
        expected = " / ".join(r["accepted"]) or "Abstention"
        rows.append(f"""<tr><td class="{r["status"]}">{r["status"]}<small>{escape(r["id"])}</small>
        {escape(", ".join(issues))}</td><td>{escape(r["question"])}
        <small>Reference &middot; {escape(expected)}</small>
        <small>Required &middot; {escape(", ".join(r["required"]) or "none")}</small></td>
        <td><strong>{escape(answer)}</strong><small>{evidence}</small>
        <small>Retrieved &middot; {escape(", ".join(r["retrieved"]))}</small></td></tr>""")
    probes = []
    for name, probe in report["controls"].items():
        outcome = "Rejected" if probe["status"] == "FAIL" else "Missed"
        literal = "PASS" if probe["evidence"] else "FAIL"
        reference = probe["checks"]["reference_match"]["status"]
        quote = next(iter(probe["quotes"].values()))
        probes.append(f"""<li><b>{escape(name)} &middot; {outcome}</b>
        <br>KB-101 &ldquo;{escape(quote)}&rdquo;
        <small>Quote {literal} &middot; Answer {reference}</small></li>""")
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>AI QA Factory | Evidence review</title>
    <style>body{{margin:4% auto;padding:0 4%;max-width:1120px;background:#f4f7fa;color:#142d46;
    font:16px/1.5 system-ui}}h1{{line-height:1.15}}table{{border-collapse:collapse;background:white;
    width:100%}}td,th{{text-align:left;padding:16px;border-bottom:1px solid #dae2eb;
    vertical-align:top;overflow-wrap:anywhere}}th,header{{background:#122c46;color:white}}
    header{{padding:24px}}small{{display:block;margin-top:8px;color:#496079}}
    .FAIL{{color:#a53618;background:#fff2eb}}.PASS,strong{{color:#006556}}
    ul{{display:flex;flex-wrap:wrap;list-style:none;padding:0;gap:12px}}\n    li{{flex:1 1 270px;background:white;padding:16px;border-top:3px solid #08786d}}\n    @media(max-width:680px){{td,tr{{display:block}}thead{{display:none}}}}</style>
    <header>AI QA FACTORY &nbsp; / &nbsp; OFFLINE BENCHMARK
    <h1>{report["passed"]} of {report["cases"]} cases passed</h1>
    All sources in top 3 &nbsp; {report["top3"]}/{report["scored"]} &nbsp; &middot; &nbsp;
    Correct answers &nbsp; {report["correct"]}/{report["scored"]} &nbsp; &middot; &nbsp;
    Verified spans &nbsp; {report["verified"]}/{report["answered"]} &nbsp; &middot; &nbsp;
    Correct refusals &nbsp; {report["correct_refusals"]}/{report["cases"] - report["scored"]}</header>
    <p>Failures first. A verified span occurs in the cited text. The reference check separately
    measures answer and source agreement. Synthetic development set, no holdout or model calls.</p>
    <section><h2>Can a real quote give the wrong answer?</h2>
    <p>Standard plan response target &middot; Two deliberately altered outputs, excluded from scores.</p>
    <ul>{"".join(probes)}</ul></section>
    <table><thead><tr><th>Verdict</th><th>Question and target</th><th>Answer and evidence</th>
    </tr></thead><tbody>{"".join(rows)}</tbody></table></html>"""


def main():
    report = benchmark()
    folder = Path("outputs/grounded-demo")
    folder.mkdir(exist_ok=True, parents=True)
    (folder / "results.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    (folder / "report.html").write_text(render(report), encoding="utf-8")
    print(folder / "report.html")
    print({k: v for k, v in report.items() if k not in {"rows", "controls"}})
    for row in report["rows"]:
        print(
            row["id"],
            row["status"],
            row["output"]["answer"] or "ABSTAIN",
            list(row["quotes"]),
            "missing",
            row["missing"],
        )


if __name__ == "__main__":
    main()
