"""Offline BM25 baseline on synthetic Tallyfox cases. Requires SQLite FTS5."""
import json
import re
import sqlite3
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "fixtures/llm_eval_demo/cases.json"


def retrieve_context(db, question, k=3):
    """Return ranked source IDs and passages from an indexed KB."""
    if k <= 0:
        return {}
    words = re.findall("[a-z0-9]+", question.lower())
    if not words:
        return {}
    query = " OR ".join(f'"{word}"' for word in words)
    return dict(db.execute(
        "SELECT id, body FROM kb WHERE kb MATCH ? ORDER BY rank, id LIMIT ?",
        (query, k),
    ))


def build_index(cases):
    docs = {}
    for case in cases:
        for key, body in case["context"].items():
            if docs.setdefault(key, body) != body:
                raise ValueError(f"Conflicting document: {key}")

    db = sqlite3.connect(":memory:")
    db.execute("CREATE VIRTUAL TABLE kb USING fts5(id UNINDEXED, body)")
    db.executemany("INSERT INTO kb VALUES (?, ?)", sorted(docs.items()))
    return db, len(docs)


def main():
    cases = json.loads(DATA.read_text(encoding="utf-8"))["cases"]
    db, count_docs = build_index(cases)
    hits = {1: 0, 3: 0}
    total = 0
    for case in cases:
        gold = set(case["expected"]["citations"])
        if not gold:
            continue
        total += 1
        context = retrieve_context(db, case["prompt"])
        ids = list(context)
        for k in hits:
            hits[k] += gold.issubset(ids[:k])
        if not gold.issubset(ids):
            print("Top-3 miss:", case["id"], "expected", sorted(gold), "got", ids)
    db.close()
    if not total:
        raise ValueError("No cases with reference citations")
    print(f"{count_docs} documents, {total} scored, {len(cases)-total} skipped")
    for k, count in hits.items():
        print(f"All reference sources in top {k}: {count}/{total} ({count/total:.1%})")


if __name__ == "__main__":
    main()
