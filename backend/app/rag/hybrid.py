"""BGE candidate recall followed by corpus-statistics BM25 reranking."""

import asyncio
import math
from pathlib import Path
from threading import Lock

import numpy as np

from app.rag.embedding import BGEEncoder
from app.rag.store import CaseStore, tokens
from app.rag.vector import fingerprint, load_vectors, validate_vectors
from app.schemas.models import HistoricalCase
from app.schemas.ports import IntegrationError


class HybridRetriever:
    def __init__(
        self,
        path: str | Path,
        vector_path: str | Path,
        model_path: str | Path,
        *,
        recall_k: int = 20,
        min_similarity: float = 0.0,
        allow_synthetic: bool = False,
        data_version: str | None = None,
        index_version: str | None = None,
        encoder=None,
    ):
        if (
            type(recall_k) is not int
            or not 1 <= recall_k <= 10000
            or isinstance(min_similarity, bool)
            or not isinstance(min_similarity, (int, float))
            or not math.isfinite(min_similarity)
            or not -1 <= min_similarity <= 1
        ):
            raise IntegrationError("rag_invalid_config", "请检查候选数量和相似度阈值。")
        self.store = CaseStore(path, allow_synthetic=allow_synthetic, data_version=data_version)
        self.vector_path, self.model_path = Path(vector_path), Path(model_path)
        self.recall_k, self.min_similarity = recall_k, float(min_similarity)
        self.expected_version = index_version
        self.encoder = encoder
        self._loaded = None
        self._lock = Lock()

    def _load(self):
        with self._lock:
            if self._loaded is None:
                index = self.store._load()
                encoder = self.encoder or BGEEncoder(self.model_path)
                manifest, values, owners = load_vectors(self.vector_path, index, encoder)
                retrieval_version = fingerprint(
                    {
                        "bundle": manifest.index_version,
                        "recall_k": self.recall_k,
                        "min_similarity": self.min_similarity,
                        "algorithm": "case-max-cosine-bm25-v1-k1=1.2-b=0.75",
                    }
                )
                if self.expected_version and retrieval_version != self.expected_version:
                    raise IntegrationError("rag_version_mismatch", "检索配置与实验版本不一致。")
                self.encoder = encoder
                self._loaded = index, manifest, values, owners, retrieval_version
            return self._loaded

    def describe(self):
        index, manifest, _, _, retrieval_version = self._load()
        return {
            "data_version": index.data_version,
            "index_version": retrieval_version,
            "source_index_version": index.index_version,
            "vector_index_version": manifest.index_version,
            "cases": len(index.cases),
            "chunks": len(manifest.chunks),
            "recall_k": self.recall_k,
            "min_similarity": self.min_similarity,
        }

    def inspect(self, query: str, limit: int = 5):
        """Debug scores are kept outside the shared HistoricalCase contract."""
        if not isinstance(query, str) or type(limit) is not int or not 1 <= limit <= 100:
            raise IntegrationError("rag_invalid_query", "查询须为文本，limit 须为 1–100 的整数。")
        index, _, values, owners, _ = self._load()
        query_tokens = set(tokens(query))
        if not query_tokens or not len(owners):
            return {"candidates": [], "results": []}
        chunks = self.encoder.chunks(query, query=True)
        if not chunks:
            return {"candidates": [], "results": []}
        query_vectors = np.asarray(self.encoder.encode([c[0] for c in chunks]), dtype=np.float32)
        try:
            validate_vectors(query_vectors, len(chunks), self.encoder.dimension)
        except ValueError as exc:
            raise IntegrationError("rag_embedding_failed", "查询向量无效。") from exc
        scores = np.full(len(index.cases), -np.inf, dtype=np.float32)
        # Each case appears once; its best matching document/query chunk supplies its score.
        for vector in query_vectors:
            np.maximum.at(scores, owners, np.clip(values @ vector, -1.0, 1.0))
        candidates = sorted(
            (i for i, score in enumerate(scores) if score > self.min_similarity),
            key=lambda i: (-float(scores[i]), index.cases[i].case_id),
        )[: max(self.recall_k, limit)]
        bm25 = self.store._bm25_scores(query_tokens, index)
        ranked = sorted(
            candidates,
            key=lambda i: (-bm25[i], -float(scores[i]), index.cases[i].case_id),
        )[:limit]

        def row(i):
            return {
                "cosine": float(scores[i]),
                "bm25": bm25[i],
                "case": index.cases[i].model_dump(),
            }

        return {"candidates": [row(i) for i in candidates], "results": [row(i) for i in ranked]}

    async def search_cases(self, query: str, limit: int) -> list[HistoricalCase]:
        result = await asyncio.to_thread(self.inspect, query, limit)
        return [HistoricalCase.model_validate(row["case"]) for row in result["results"]]
