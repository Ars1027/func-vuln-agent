import json

import pytest
from app.rag.catalog import build, search


def test_history_index_preserves_duplicate_ids_and_survives_failed_rebuild(tmp_path):
    source = tmp_path / "knowledge.jsonl"
    index = tmp_path / "history.sqlite3"
    record = dict(
        idx=1,
        target=0,
        func="fixture",
        project="example",
        commit_id="one",
        commit_url="fixture",
        commit_message="bounds check",
        cwe=[],
        cve="",
        cve_desc="",
    )
    rows = [record, dict(record, commit_id="two")]
    source.write_text("\n".join(map(json.dumps, rows)), encoding="utf8")
    stats = build(source, index)
    assert stats["records"] == 2 and stats["unique_idx"] == 1
    assert search(index, "bounds", 1, "one") == [{"line": 2, "record": rows[1]}]
    source.write_text('{"idx":1,"target":0,"func":"fixture"}', encoding="utf8")
    with pytest.raises(ValueError, match="missing historical field"):
        build(source, index)
    assert search(index, "missing", 2) == []
    assert len(search(index, "bounds", 2)) == 2


@pytest.mark.asyncio
async def test_retriever_returns_sourced_conditions_only_for_verified_pairs(tmp_path):
    from app.rag.retriever import HistoricalRetriever

    source, index = tmp_path / "knowledge.jsonl", tmp_path / "db"
    item = {
        "idx": 5,
        "target": 0,
        "commit_id": "a" * 40,
        "commit_url": "fixture",
        "cwe": [],
        "cve": "course-record",
        "project": "fixture",
        "cve_desc": "The operation fails when the value is absent.",
        "commit_message": "Check the value before use.",
        "func": "int valid(int a) {return a;}",
    }
    rows = [item, dict(item, idx=5, target=1, func="int valid(int a) {return 1;}")]
    source.write_text("\n".join(map(json.dumps, rows)), encoding="utf8")
    assert build(source, index)["confirmed_pairs"] == 1
    cases = await HistoricalRetriever(index, exclude_commit="bbbbbbb").search_cases("value")
    assert len(cases) == 1
    assert cases[0].trigger_conditions[0].excerpt == item["cve_desc"]
    assert cases[0].safety_conditions[0].excerpt == item["commit_message"]
    assert await HistoricalRetriever(index, exclude_commit="aaaaaaa").search_cases("value") == []
