import json

import pytest
from app.rag import CaseStore
from app.rag.prepare import fingerprint, prepare_history
from app.schemas.ports import IntegrationError


def write_rows(path, rows):
    path.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
    return path


def historical(idx=1, func="void copy() { memcpy(dst, src, len); }", **changes):
    return {
        "idx": idx,
        "project": "synthetic-test-fixture",
        "commit_id": "a" * 40,
        "commit_url": "https://example.invalid/commit/" + "a" * 40,
        "target": 1,
        "func": func,
        "cve_desc": "Copy can exceed capacity.",
        "commit_message": "None",
        "cwe": ["CWE-119"],
        **changes,
    }


def test_prepare_duplicates_missing_and_provenance(tmp_path):
    row = historical()
    other = historical(target=0, func="void copy() { if (len > capacity) return; }")
    source = write_rows(tmp_path / "history.jsonl", [row, row, other])
    output = tmp_path / "prepared"
    report = prepare_history(source, output, course_history=True)
    assert report["counts"]["input_records"] == 3
    assert report["counts"]["duplicate_idx"] == 2
    assert report["counts"]["exact_duplicates"] == 1
    assert report["counts"]["unannotated_records"] == 2
    cases = [json.loads(line) for line in (output / "cases.jsonl").read_text().splitlines()]
    assert len({case["case_id"] for case in cases}) == 2
    assert cases[0]["source"].endswith(":L1") and cases[1]["source"].endswith(":L3")
    assert "[commit_message]" not in cases[0]["content"]
    assert row["func"] in cases[0]["content"]
    assert "target" not in cases[0]
    index = CaseStore(output / "index.json")._load()
    assert [c.model_dump() for c in index.cases] == cases


def test_excludes_commit_and_function_without_importing_test_description(tmp_path):
    rows = [
        historical(),
        historical(
            2,
            "int other() { return 0; }",
            commit_id="b" * 40,
            commit_url="https://example.invalid/b",
        ),
        historical(
            3,
            "int keep() { return 1; }",
            commit_id="c" * 40,
            commit_url="https://example.invalid/c",
        ),
    ]
    test_rows = [
        {"commit_url": rows[0]["commit_url"], "func": "different body"},
        {"func": "int other() {\nreturn 0;\n}", "cve_desc": "SECRET_TEST_TEXT"},
    ]
    source = write_rows(tmp_path / "history.jsonl", rows)
    exclude = write_rows(tmp_path / "test.jsonl", test_rows)
    output = tmp_path / "prepared"
    report = prepare_history(source, output, course_history=True, exclude=exclude)
    assert report["counts"]["excluded_overlap"] == 2
    assert report["counts"]["output_records"] == 1
    assert "SECRET_TEST_TEXT" not in (output / "index.json").read_text()


def test_annotation_binds_to_record_and_original_field(tmp_path):
    row = historical()
    source = write_rows(tmp_path / "history.jsonl", [row])
    annotation = {
        "case_id": "course-" + fingerprint(row),
        "trigger_conditions": [
            {"statement": "复制长度可能超过容量", "field": "cve_desc", "excerpt": row["cve_desc"]}
        ],
    }
    annotations = write_rows(tmp_path / "annotations.jsonl", [annotation])
    output = tmp_path / "prepared"
    report = prepare_history(source, output, course_history=True, annotations=annotations)
    assert report["counts"]["annotated_records"] == 1
    result = CaseStore(output / "index.json")._load().cases[0]
    assert result.trigger_conditions[0].source == result.source
    assert result.safety_conditions == []
    annotation["trigger_conditions"][0]["field"] = "func"
    write_rows(annotations, [annotation])
    with pytest.raises(IntegrationError, match="逐字"):
        prepare_history(source, tmp_path / "invalid", course_history=True, annotations=annotations)
    assert not (tmp_path / "invalid").exists()


@pytest.mark.parametrize("bad", [{"target": True}, {"func": ""}, {"cwe": "CWE-119"}])
def test_invalid_row_publishes_nothing(tmp_path, bad):
    source = write_rows(tmp_path / "history.jsonl", [historical(), historical(2, **bad)])
    with pytest.raises(IntegrationError):
        prepare_history(source, tmp_path / "prepared", course_history=True)
    assert not (tmp_path / "prepared").exists()


def test_confirmation_existing_output_and_unknown_annotations(tmp_path):
    source = write_rows(tmp_path / "history.jsonl", [historical()])
    with pytest.raises(IntegrationError, match="确认"):
        prepare_history(source, tmp_path / "prepared")
    output = tmp_path / "prepared"
    output.mkdir()
    (output / "keep.txt").write_text("old")
    with pytest.raises(IntegrationError, match="已存在"):
        prepare_history(source, output, course_history=True)
    assert (output / "keep.txt").read_text() == "old"
    annotations = write_rows(tmp_path / "annotations.jsonl", [{"case_id": "unknown"}])
    with pytest.raises(IntegrationError, match="未匹配"):
        prepare_history(source, tmp_path / "other", course_history=True, annotations=annotations)


def test_limit_and_reproducible_index(tmp_path):
    source = write_rows(tmp_path / "history.jsonl", [historical(), historical(2)])
    first = prepare_history(source, tmp_path / "one", course_history=True, limit=1)
    second = prepare_history(source, tmp_path / "two", course_history=True, limit=1)
    assert first["index_version"] == second["index_version"]
    assert first["counts"]["outside_limit"] == 1
    assert first["counts"]["output_records"] == 1


def test_commit_sha_exclusion_across_url_formats(tmp_path):
    source = write_rows(
        tmp_path / "history.jsonl",
        [
            historical(),
            historical(2, commit_id="b" * 40, commit_url="https://example.invalid/" + "b" * 40),
        ],
    )
    exclude = write_rows(
        tmp_path / "test.jsonl",
        [{"commit_url": "https://example.invalid/gitweb/?p=p.git;h=" + "a" * 40}],
    )
    report = prepare_history(source, tmp_path / "prepared", course_history=True, exclude=exclude)
    assert report["counts"]["excluded_overlap"] == 1


def test_reranking_reuses_corpus_statistics(tmp_path, monkeypatch):
    from app.rag import store

    source = write_rows(tmp_path / "history.jsonl", [historical()])
    prepare_history(source, tmp_path / "prepared", course_history=True)
    retriever = CaseStore(tmp_path / "prepared" / "index.json")
    index = retriever._load()
    first = retriever._bm25_scores({"memcpy"}, index)
    real_tokens = store.tokens
    calls = []

    def tracked(value):
        calls.append(value)
        return real_tokens(value)

    monkeypatch.setattr(store, "tokens", tracked)
    second = retriever._bm25_scores({"memcpy"}, index)
    assert first == second
    assert calls == []


@pytest.mark.parametrize("change", ["safety_description", "blank", "long", "duplicate", "count"])
def test_annotation_import_enforces_proposal_evidence_rules(tmp_path, change):
    from app.rag.prepare import fingerprint

    row = historical()
    row["cve_desc"] = "Overflow in copy."
    condition = {"statement": "Bound is missing", "field": "cve_desc", "excerpt": "Overflow"}
    annotation = {"case_id": "course-" + fingerprint(row), "trigger_conditions": [condition]}
    if change == "safety_description":
        annotation = {"case_id": annotation["case_id"], "safety_conditions": [condition]}
    elif change == "blank":
        condition["statement"] = " \t"
    elif change == "long":
        condition["statement"] = "x" * 2001
    elif change == "duplicate":
        annotation["trigger_conditions"].append(dict(condition))
    else:
        annotation["trigger_conditions"] = [dict(condition, statement=str(i)) for i in range(7)]
    source = write_rows(tmp_path / "raw.jsonl", [row])
    annotations = write_rows(tmp_path / "annotations.jsonl", [annotation])
    output = tmp_path / "out"
    with pytest.raises(IntegrationError):
        prepare_history(source, output, course_history=True, annotations=annotations)
    assert not output.exists()


def test_history_versions_and_exclusions_use_one_byte_snapshot(tmp_path, monkeypatch):
    import hashlib
    from pathlib import Path

    excluded_row = historical(2, func="void other() { return; }")
    source = write_rows(tmp_path / "raw.jsonl", [historical(), excluded_row])
    exclude = write_rows(tmp_path / "exclude.jsonl", [{"func": excluded_row["func"]}])
    original = {source: source.read_bytes(), exclude: exclude.read_bytes()}
    calls = {source: 0, exclude: 0}
    read = Path.read_bytes

    def changing_read(path):
        content = read(path)
        if path in original:
            calls[path] += 1
            path.write_text("{}", encoding="utf-8")
        return content

    monkeypatch.setattr(Path, "read_bytes", changing_read)
    result = prepare_history(source, tmp_path / "out", course_history=True, exclude=exclude)
    assert calls == {source: 1, exclude: 1}
    assert result["data_version"] == hashlib.sha256(original[source]).hexdigest()
    assert result["exclusion_sha256"] == hashlib.sha256(original[exclude]).hexdigest()
    assert result["counts"]["output_records"] == 1
    assert result["counts"]["excluded_overlap"] == 1
