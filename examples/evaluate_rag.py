"""Check BGE recall and BM25 reranking on training-derived queries; not detection evaluation.

Run from the repository root with PYTHONPATH=backend in the BGE environment.
Query JSONL: id, group, query, expected_cve (null for unscored controls).
"""

import argparse
import json
import re
from pathlib import Path
from time import perf_counter

from app.rag.hybrid import HybridRetriever
from app.rag.store import CaseStore


def cve_of(case):
    match = re.search(r"^cve: (.+)$", case.content, re.MULTILINE)
    return match.group(1).strip() if match else None


def summarize(cases, expected):
    ranks = [i for i, case in enumerate(cases, 1) if cve_of(case) == expected] if expected else []
    return {
        "first_expected_rank": ranks[0] if ranks else None,
        "returned": len(cases),
        "distinct_cves": len({cve_of(case) for case in cases if cve_of(case)}),
        "cases": [{"case_id": c.case_id, "source": c.source, "cve": cve_of(c)} for c in cases],
    }


def aggregate(rows, method):
    scored = [r for r in rows if r["expected_cve"]]
    ranks = [r[method]["first_expected_rank"] for r in scored]
    return {
        "queries": len(scored),
        "hit_at_1": sum(rank == 1 for rank in ranks),
        "hit_at_5": sum(rank is not None for rank in ranks),
        "mrr_at_5": sum(1 / rank for rank in ranks if rank) / len(scored) if scored else None,
        "mean_query_ms": sum(r[method]["milliseconds"] for r in scored) / len(scored)
        if scored
        else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", required=True)
    parser.add_argument("--vectors", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--queries", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--recall-k", type=int, default=20)
    args = parser.parse_args()
    output = Path(args.output)
    if output.exists():
        parser.error("output exists; choose a new report path")
    queries = [
        json.loads(line)
        for line in Path(args.queries).read_text("utf-8-sig").splitlines()
        if line.strip()
    ]
    seen = set()
    for row in queries:
        if (
            set(row) != {"id", "group", "query", "expected_cve"}
            or not all(isinstance(row[k], str) for k in ("id", "group", "query"))
            or (row["expected_cve"] is not None and not isinstance(row["expected_cve"], str))
            or row["id"] in seen
        ):
            parser.error("invalid or duplicate query definition")
        seen.add(row["id"])
    index = CaseStore(args.index)._load()
    known = {cve_of(c) for c in index.cases}
    if any(r["expected_cve"] and r["expected_cve"] not in known for r in queries):
        parser.error("an expected CVE is absent from the prepared historical corpus")
    start = perf_counter()
    hybrid = HybridRetriever(args.index, args.vectors, args.model, recall_k=args.recall_k)
    description = hybrid.describe()
    # Measure warm query latency separately from model loading and corpus statistics.
    hybrid.store._ranking_data(index)
    setup_seconds = perf_counter() - start
    results = []
    for number, row in enumerate(queries, 1):
        start = perf_counter()
        detail = hybrid.inspect(row["query"], 5)
        elapsed = (perf_counter() - start) * 1000
        positions = {case.case_id: case for case in index.cases}
        ranked = [positions[item["case"]["case_id"]] for item in detail["results"]]
        candidates = [positions[item["case"]["case_id"]] for item in detail["candidates"]]
        mixed = summarize(ranked, row["expected_cve"])
        mixed["milliseconds"] = elapsed
        mixed["candidate_expected_rank"] = summarize(candidates, row["expected_cve"])[
            "first_expected_rank"
        ]
        results.append({**row, "hybrid": mixed})
        print(
            f"{number}/{len(queries)} {row['id']}: "
            f"result rank={mixed['first_expected_rank']}; "
            f"candidate rank={mixed['candidate_expected_rank']}",
            flush=True,
        )
    summary = {
        group: aggregate(rows, "hybrid")
        for group, rows in {
            "all_scored": results,
            **{
                g: [r for r in results if r["group"] == g]
                for g in sorted({r["group"] for r in results})
            },
        }.items()
    }
    report = {
        "purpose": "Training-derived retrieval smoke check; not held-out evaluation",
        "limitations": [
            "Queries and expected CVEs were selected from indexed training descriptions.",
            "A matching CVE is a proxy for retrieval, not a human relevance judgment.",
            "Other returned CVEs may also be relevant; hits are not detection accuracy.",
            "No threshold, recall count or reranking parameter was tuned on these results.",
            "Latency is a single warm-cache measurement per query on this machine.",
        ],
        "configuration": description,
        "setup_seconds": setup_seconds,
        "summary": summary,
        "queries": results,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"Report: {output.resolve()}")


if __name__ == "__main__":
    main()
