import json

import pytest
from app.rag import CaseStore, build_index
from app.schemas.ports import IntegrationError


def record(case_id="history-1"):
    return {
        "case_id": case_id,
        "source": "synthetic:1",
        "content": "Before: memcpy(dst, src, len); After: if (len > capacity) return;",
        "trigger_conditions": [
            {
                "statement": "复制路径需要检查长度与容量的关系",
                "source": "synthetic:1",
                "excerpt": "memcpy(dst, src, len)",
            }
        ],
        "safety_conditions": [
            {
                "statement": "超过容量时在复制前返回",
                "source": "synthetic:1",
                "excerpt": "if (len > capacity) return;",
            }
        ],
    }


def prepare(tmp_path, rows=None):
    source = tmp_path / "history.jsonl"
    source.write_text("\n".join(json.dumps(row) for row in (rows or [record()])), encoding="utf-8")
    index = tmp_path / "index.json"
    version = build_index(source, index, dataset_kind="synthetic", data_version="demo-v1")
    return source, index, version


def test_index_preserves_conditions_and_versions(tmp_path):
    _, index, version = prepare(tmp_path)
    stored = CaseStore(index, allow_synthetic=True, index_version=version)._load()
    assert stored.cases[0].model_dump() == record()
    assert stored.index_version == version
    assert stored.data_version == "demo-v1"


@pytest.mark.parametrize(
    "change,code",
    [
        ("duplicate", "historical_case_conflict"),
        ("excerpt", "rag_invalid_condition"),
        ("source", "rag_invalid_condition"),
        ("target", "rag_index_build_failed"),
    ],
)
def test_invalid_import_does_not_replace_index(tmp_path, change, code):
    source, index, _ = prepare(tmp_path)
    original = index.read_bytes()
    row = record()
    rows = [row]
    if change == "duplicate":
        rows.append(record())
    elif change == "target":
        row["target"] = 1
    else:
        row["trigger_conditions"][0][change] = "invented"
    source.write_text("\n".join(json.dumps(item) for item in rows), encoding="utf-8")
    with pytest.raises(IntegrationError) as caught:
        build_index(source, index, dataset_kind="synthetic", data_version="demo-v1")
    assert caught.value.code == code
    assert index.read_bytes() == original


def test_missing_corrupt_and_synthetic_errors(tmp_path):
    _, index, _ = prepare(tmp_path)
    for path, code in [
        (tmp_path / "missing", "rag_index_unavailable"),
        (index, "rag_synthetic_forbidden"),
    ]:
        with pytest.raises(IntegrationError) as caught:
            CaseStore(path)._load()
        assert caught.value.code == code
    index.write_text("{}", encoding="utf-8")
    with pytest.raises(IntegrationError, match="校验失败"):
        CaseStore(index)._load()


def test_versions_and_tampering(tmp_path):
    _, index, _ = prepare(tmp_path)
    with pytest.raises(IntegrationError) as caught:
        CaseStore(index, allow_synthetic=True, data_version="other")._load()
    assert caught.value.code == "rag_version_mismatch"
    retriever = CaseStore(index, allow_synthetic=True)
    data = json.loads(index.read_text(encoding="utf-8"))
    data["cases"][0]["content"] += " altered"
    index.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(IntegrationError) as caught:
        retriever._load()
    assert caught.value.code == "rag_index_unavailable"


def test_empty_conditions_and_bm25_scores(tmp_path):
    one, two = record("b"), record("a")
    one["trigger_conditions"] = one["safety_conditions"] = []
    two["trigger_conditions"] = two["safety_conditions"] = []
    _, index, _ = prepare(tmp_path, [one, two])
    store = CaseStore(index, allow_synthetic=True)
    loaded = store._load()
    assert all(c.trigger_conditions == [] for c in loaded.cases)
    scores = store._bm25_scores({"memcpy"}, loaded)
    assert scores[0] == scores[1] and scores[0] > 0
    assert store._bm25_scores({"unrelated_symbol"}, loaded) == [0, 0]


def test_valid_build_cannot_replace_existing_index(tmp_path):
    source, index, _ = prepare(tmp_path)
    original = index.read_bytes()
    with pytest.raises(IntegrationError) as caught:
        build_index(source, index, dataset_kind="synthetic", data_version="v2")
    assert caught.value.code == "rag_index_exists"
    assert index.read_bytes() == original


@pytest.mark.parametrize("field", ["statement", "excerpt"])
def test_blank_condition_rejected_by_case_import(tmp_path, field):
    row = record()
    row["trigger_conditions"][0][field] = " "
    with pytest.raises(IntegrationError) as caught:
        prepare(tmp_path, [row])
    assert caught.value.code == "rag_invalid_condition"
