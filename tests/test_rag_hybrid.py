"""Deterministic retrieval tests; no model downloads or network calls."""

import asyncio
import json

import numpy as np
import pytest
from app.rag.embedding import QUERY_PREFIX, model_digest, split_text
from app.rag.hybrid import HybridRetriever
from app.rag.store import CaseStore, build_index
from app.rag.vector import build_vectors, file_digest, fingerprint
from app.schemas.ports import IntegrationError


class FakeEncoder:
    dimension = 2
    identity = {"model_sha256": "fake", "dimension": 2, "chunk_tokens": 400, "overlap": 32}

    def __init__(self):
        self.calls = []

    def chunks(self, text, *, query=False):
        parts = text.split("|")
        return [("query:" + p if query else p, i, i + 1) for i, p in enumerate(parts)]

    def encode(self, texts, *, progress=False):
        self.calls.append(texts)
        vectors = []
        for text in texts:
            if text.startswith("query:"):
                vectors.append([1, 0])
            elif "first" in text:
                vectors.append([1, 0])
            elif "second" in text:
                vectors.append([0.8, 0.6])
            else:
                vectors.append([-1, 0])
        return np.array(vectors, dtype=np.float32)


def prepare(tmp_path, contents=None):
    contents = contents if contents is not None else ["first|first tail", "second needle", "third"]
    rows = [
        dict(case_id=str(i), source=f"synthetic:{i}", content=text)
        for i, text in enumerate(contents)
    ]
    source, index, bundle = tmp_path / "cases.jsonl", tmp_path / "index.json", tmp_path / "vectors"
    source.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    build_index(source, index, dataset_kind="synthetic", data_version="v1")
    encoder = FakeEncoder()
    build_vectors(CaseStore(index, allow_synthetic=True), bundle, encoder)
    return index, bundle, encoder


def reader(index, bundle, encoder, **kwargs):
    return HybridRetriever(index, bundle, "unused", encoder=encoder, allow_synthetic=True, **kwargs)


async def test_recall_then_rerank_and_restart_without_document_encoding(tmp_path):
    index, bundle, _ = prepare(tmp_path)
    encoder = FakeEncoder()
    retriever = reader(index, bundle, encoder, recall_k=2)
    result = retriever.inspect("needle", 2)
    assert [r["case"]["case_id"] for r in result["candidates"]] == ["0", "1"]
    assert [r["case"]["case_id"] for r in result["results"]] == ["1", "0"]
    assert all(all(text.startswith("query:") for text in call) for call in encoder.calls)
    cases = await retriever.search_cases("needle", 2)
    cases[0].content = "mutated"
    assert (await retriever.search_cases("needle", 1))[0].content == "second needle"
    assert result["candidates"][0]["bm25"] == 0  # Semantic-only candidates remain eligible.


def test_bm25_cannot_add_cases_outside_vector_candidates(tmp_path):
    index, bundle, encoder = prepare(tmp_path)
    result = reader(index, bundle, encoder, recall_k=1).inspect("needle", 1)
    assert result["results"][0]["case"]["case_id"] == "0"


def test_threshold_empty_query_and_empty_corpus(tmp_path):
    index, bundle, encoder = prepare(tmp_path)
    retriever = reader(index, bundle, encoder, min_similarity=1)
    assert retriever.inspect("needle")["results"] == []
    assert retriever.inspect(" ")["results"] == []
    empty = tmp_path / "empty"
    empty.mkdir()
    index, bundle, encoder = prepare(empty, [])
    assert reader(index, bundle, encoder).inspect("needle")["results"] == []


@pytest.mark.parametrize("limit", [True, 0, 101, 1.5])
def test_invalid_limit(tmp_path, limit):
    index, bundle, encoder = prepare(tmp_path)
    with pytest.raises(IntegrationError) as error:
        reader(index, bundle, encoder).inspect("needle", limit)
    assert error.value.code == "rag_invalid_query"


@pytest.mark.parametrize("change", ["model", "data", "settings"])
def test_version_changes_fail(tmp_path, change):
    index, bundle, encoder = prepare(tmp_path)
    old_version = reader(index, bundle, encoder).describe()["index_version"]
    kwargs = {}
    if change == "model":
        encoder.identity = {**encoder.identity, "model_sha256": "new"}
    elif change == "data":
        source = tmp_path / "new.jsonl"
        source.write_text(json.dumps(dict(case_id="0", source="synthetic:0", content="new")))
        index = tmp_path / "index-v2.json"
        build_index(source, index, dataset_kind="synthetic", data_version="v2")
    else:
        kwargs = {"recall_k": 5, "index_version": old_version}
    with pytest.raises(IntegrationError) as error:
        reader(index, bundle, encoder, **kwargs).describe()
    assert error.value.code == "rag_version_mismatch"


@pytest.mark.parametrize("change", ["manifest", "bytes", "shape", "nan", "norm", "owner"])
def test_corrupt_bundle_fails(tmp_path, change):
    index, bundle, encoder = prepare(tmp_path)
    manifest_path = bundle / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    if change == "manifest":
        manifest["dimension"] = 999
    elif change == "bytes":
        (bundle / "vectors.npy").write_bytes(b"broken")
    else:
        values = np.load(bundle / "vectors.npy", allow_pickle=False)
        if change == "shape":
            values = values[:-1]
        elif change == "nan":
            values[0, 0] = np.nan
        elif change == "norm":
            values[0] = 0
        elif change == "owner":
            manifest["chunks"][0]["case_id"] = "missing"
        np.save(bundle / "vectors.npy", values, allow_pickle=False)
        manifest["vectors_sha256"] = file_digest(bundle / "vectors.npy")
        manifest["index_version"] = fingerprint(
            {k: v for k, v in manifest.items() if k != "index_version"}
        )
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(IntegrationError) as error:
        reader(index, bundle, encoder).describe()
    assert error.value.code == "rag_vector_unavailable"


def test_failed_build_and_existing_directory_are_preserved(tmp_path):
    index, bundle, encoder = prepare(tmp_path)
    old = (bundle / "manifest.json").read_bytes()
    with pytest.raises(IntegrationError):
        build_vectors(CaseStore(index, allow_synthetic=True), bundle, encoder)
    assert (bundle / "manifest.json").read_bytes() == old
    encoder.encode = lambda *args, **kwargs: np.array([[np.nan, 0]], dtype=np.float32)
    output = tmp_path / "failed"
    with pytest.raises(IntegrationError):
        build_vectors(CaseStore(index, allow_synthetic=True), output, encoder)
    assert not output.exists()


def test_synthetic_missing_files_and_encoder_failure(tmp_path):
    index, bundle, encoder = prepare(tmp_path)
    with pytest.raises(IntegrationError) as error:
        HybridRetriever(index, bundle, "unused", encoder=encoder).describe()
    assert error.value.code == "rag_synthetic_forbidden"
    with pytest.raises(IntegrationError) as error:
        reader(index, tmp_path / "missing", encoder).describe()
    assert error.value.code == "rag_vector_unavailable"
    encoder.encode = lambda *args, **kwargs: np.array([[np.nan, 0]], dtype=np.float32)
    with pytest.raises(IntegrationError) as error:
        reader(index, bundle, encoder).inspect("needle")
    assert error.value.code == "rag_embedding_failed"


class CharacterTokenizer:
    def encode(self, text, *, add_special_tokens=True, **kwargs):
        ids = list(text)
        return ["<", *ids, ">"] if add_special_tokens else ids

    def decode(self, ids, **kwargs):
        return "".join(ids)


def test_chunk_coverage_overlap_query_prefix_and_length():
    tokenizer = CharacterTokenizer()
    text = "abcdefghijklmnopqrstuvwxyz" * 40
    parts = list(split_text(tokenizer, text, size=400, overlap=32, maximum=512))
    assert parts[0][1] == 0 and parts[-1][2] == len(text)
    for (body, start, end), following in zip(parts, parts[1:]):
        assert body == text[start:end]
        assert following[1] == end - 32
    queries = list(
        split_text(
            tokenizer,
            text,
            size=500,
            overlap=32,
            maximum=512,
            prefix=QUERY_PREFIX,
        )
    )
    assert queries[-1][2] == len(text)
    assert all(len(tokenizer.encode(body)) <= 512 for body, _, _ in queries)
    assert all(body.startswith(QUERY_PREFIX) for body, _, _ in queries)


def test_model_digest_changes_with_weights_but_not_directory(tmp_path):
    import shutil

    model = tmp_path / "model"
    model.mkdir()
    (model / "modules.json").write_text("[]")
    (model / "model.safetensors").write_bytes(b"weights")
    first = model_digest(model)
    shutil.copytree(model, tmp_path / "copy")
    assert model_digest(tmp_path / "copy") == first
    (model / "model.safetensors").write_bytes(b"new")
    assert model_digest(model) != first


async def test_concurrent_calls_are_consistent(tmp_path):
    index, bundle, encoder = prepare(tmp_path)
    retriever = reader(index, bundle, encoder)
    results = await asyncio.gather(*(retriever.search_cases("needle", 2) for _ in range(4)))
    assert all([c.case_id for c in result] == ["1", "0"] for result in results)


def test_backend_uses_vector_recall_and_records_version(tmp_path, monkeypatch):
    from app.rag.config import configured_retriever
    from app.schemas.models import RunConfig

    index, bundle, encoder = prepare(tmp_path)
    # Backend requires course data; build the same deterministic fixture as course history.
    index = tmp_path / "course-index.json"
    build_index(tmp_path / "cases.jsonl", index, dataset_kind="course_history", data_version="v1")
    bundle = tmp_path / "course-vectors"
    build_vectors(CaseStore(index), bundle, encoder)
    monkeypatch.setattr("app.rag.hybrid.BGEEncoder", lambda path: encoder)
    for key in (
        "FVA_DATA_VERSION",
        "FVA_INDEX_VERSION",
        "FVA_RAG_RECALL_K",
        "FVA_RAG_MIN_SIMILARITY",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("FVA_RAG_INDEX", str(index))
    monkeypatch.setenv("FVA_RAG_VECTORS", str(bundle))
    retriever, config = configured_retriever(RunConfig())
    assert config.index_version == retriever.describe()["index_version"]
    assert config.data_version == "v1"
    assert isinstance(retriever, HybridRetriever)
    monkeypatch.setenv("FVA_RAG_VECTORS", str(tmp_path / "missing-vectors"))
    with pytest.raises(IntegrationError):
        configured_retriever(RunConfig())


def test_real_factory_requires_valid_rag_assets(tmp_path, monkeypatch):
    monkeypatch.setenv("FVA_RAG_BACKEND", "bge")
    from app.main import build_app

    monkeypatch.setenv("FVA_RAG_INDEX", str(tmp_path / "missing-index.json"))
    with pytest.raises(IntegrationError) as error:
        build_app()
    assert error.value.code == "rag_index_unavailable"


def test_search_cli_uses_vector_candidates(tmp_path, monkeypatch, capsys):
    import sys

    from app.rag.__main__ import main

    index, bundle, encoder = prepare(tmp_path)
    monkeypatch.setattr("app.rag.hybrid.BGEEncoder", lambda path: encoder)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "rag",
            "search",
            str(index),
            str(bundle),
            "needle",
            "--model",
            "unused",
            "--allow-synthetic",
            "--recall-k",
            "1",
            "--limit",
            "1",
            "--explain",
        ],
    )
    main()
    output = json.loads(capsys.readouterr().out)
    # The lexical match is outside the vector candidate set and cannot be added by BM25.
    assert [row["case"]["case_id"] for row in output["results"]] == ["0"]


def test_real_factory_loads_vector_retriever(tmp_path, monkeypatch):
    monkeypatch.setenv("FVA_RAG_BACKEND", "bge")
    from app.main import build_app
    from fastapi.testclient import TestClient

    index, _, encoder = prepare(tmp_path)
    index = tmp_path / "course-index.json"
    build_index(tmp_path / "cases.jsonl", index, dataset_kind="course_history", data_version="v1")
    bundle = tmp_path / "course-vectors"
    build_vectors(CaseStore(index), bundle, encoder)
    monkeypatch.setattr("app.rag.hybrid.BGEEncoder", lambda path: encoder)
    for key in (
        "FVA_INDEX_VERSION",
        "FVA_DATA_VERSION",
        "FVA_RAG_RECALL_K",
        "FVA_RAG_MIN_SIMILARITY",
    ):
        monkeypatch.delenv(key, raising=False)
    for key, value in {
        "FVA_RAG_INDEX": index,
        "FVA_RAG_VECTORS": bundle,
        "FVA_DB_PATH": tmp_path / "tasks.sqlite3",
        "FVA_STORAGE_DIR": tmp_path / "storage",
    }.items():
        monkeypatch.setenv(key, str(value))
    from app import main
    from test_agent import FakeRepository, ScriptModel, call, sample

    model = ScriptModel(
        [
            call("search_cases", {"query": "needle", "limit": 1}),
            call("finish", {"prediction": 0, "reason": "Fixture checks retrieval wiring only"}),
        ]
    )
    monkeypatch.setattr(main, "configured_model", lambda config: model)
    monkeypatch.setattr(main, "RepositoryAdapters", lambda *a, **kw: FakeRepository())
    real_create_app = main.create_app
    captured = []

    def capture(services, *args, **kwargs):
        captured.append(services)
        return real_create_app(services, *args, **kwargs)

    monkeypatch.setattr(main, "create_app", capture)
    events = []

    async def emit(kind, payload):
        events.append((kind, payload))

    with TestClient(build_app()) as client:
        assert client.get("/docs").status_code == 200
        report, _ = client.portal.call(captured[0].runner.run, sample(), "rag_context", emit)
    historical = [e for e in report.evidence if e.kind == "historical"]
    assert len(historical) == 1
    assert historical[0].case_id == "1"
    assert historical[0].content == "second needle"
    assert historical[0].source == "synthetic:1"
    assert any(kind == "retrieval" for kind, _ in events)
    assert "second needle" in str(model.seen[-1])


@pytest.mark.parametrize("query", ["переполнение", "تجاوز", "中文查询"])
def test_vector_recall_does_not_require_bm25_tokens(tmp_path, query):
    index, bundle, encoder = prepare(tmp_path)
    encoder.calls.clear()
    result = reader(index, bundle, encoder).inspect(query, 2)
    assert [row["case"]["case_id"] for row in result["results"]] == ["0", "1"]
    assert encoder.calls and all(row["bm25"] == 0 for row in result["results"])


async def test_cancelled_search_keeps_capacity_and_drops_waiting_work(tmp_path, monkeypatch):
    from threading import Event

    index, bundle, encoder = prepare(tmp_path)
    retriever = reader(index, bundle, encoder)
    started, release, finished = Event(), Event(), Event()
    encode = encoder.encode
    calls = []

    def blocking_encode(texts, **kwargs):
        calls.append(texts)
        started.set()
        if not release.wait(5):
            raise RuntimeError("test worker was not released")
        return encode(texts, **kwargs)

    monkeypatch.setattr(encoder, "encode", blocking_encode)
    real_inspect = retriever.inspect

    def track(*args, **kwargs):
        try:
            return real_inspect(*args, **kwargs)
        finally:
            finished.set()

    monkeypatch.setattr(retriever, "inspect", track)
    tasks = [asyncio.create_task(retriever.search_cases("needle", 2))]
    try:
        async with asyncio.timeout(3):
            while not started.is_set():
                await asyncio.sleep(0.01)
        tasks[0].cancel()
        with pytest.raises(asyncio.CancelledError):
            await tasks[0]
        assert retriever._search_slot.locked()
        tasks.extend(asyncio.create_task(retriever.search_cases("needle", 2)) for _ in range(4))
        await asyncio.sleep(0.05)
        with pytest.raises(IntegrationError) as error:
            await retriever.search_cases("needle", 2)
        assert error.value.code == "rag_search_busy"
        assert len(calls) == 1
        for task in tasks[1:]:
            task.cancel()
        await asyncio.gather(*tasks[1:], return_exceptions=True)
        release.set()
        async with asyncio.timeout(3):
            while not finished.is_set():
                await asyncio.sleep(0.01)
        assert len(calls) == 1
        assert [case.case_id for case in await retriever.search_cases("needle", 2)] == ["1", "0"]
    finally:
        release.set()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


def test_failed_new_vector_build_keeps_active_bundle_usable(tmp_path):
    index, bundle, encoder = prepare(tmp_path)
    previous = reader(index, bundle, encoder).describe()
    staged = tmp_path / "new-version"
    staged.mkdir()
    source = staged / "cases.jsonl"
    source.write_text(json.dumps(dict(case_id="new", source="synthetic:new", content="new")))
    new_index = staged / "index.json"
    build_index(source, new_index, dataset_kind="synthetic", data_version="v2")
    broken_encoder = FakeEncoder()
    broken_encoder.encode = lambda *a, **k: np.array([[np.nan, 0]], dtype=np.float32)
    with pytest.raises(IntegrationError):
        build_vectors(
            CaseStore(new_index, allow_synthetic=True), staged / "vectors", broken_encoder
        )
    active = reader(index, bundle, FakeEncoder())
    assert active.describe() == previous
    assert active.inspect("needle")["results"][0]["case"]["case_id"] == "1"
