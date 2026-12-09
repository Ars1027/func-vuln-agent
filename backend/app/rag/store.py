"""Versioned historical cases and corpus statistics for candidate reranking."""

import hashlib
import json
import math
import os
import re
import tempfile
from collections import Counter
from pathlib import Path
from threading import Lock
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from app.schemas.models import HistoricalCase
from app.schemas.ports import IntegrationError


class Index(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1] = 1
    dataset_kind: Literal["course_history", "synthetic"]
    data_version: str
    index_version: str
    cases: list[HistoricalCase]


def validate_cases(cases: list[HistoricalCase]) -> None:
    seen = set()
    for case in cases:
        if case.case_id in seen:
            raise IntegrationError("historical_case_conflict", "历史案例 ID 重复，请检查数据。")
        seen.add(case.case_id)
        for condition in case.trigger_conditions + case.safety_conditions:
            if (
                not condition.statement.strip()
                or not condition.excerpt.strip()
                or condition.source != case.source
                or condition.excerpt not in case.content
            ):
                raise IntegrationError(
                    "rag_invalid_condition", "条件来源须与案例一致，原文片段须存在于案例正文。"
                )


def tokens(value: str) -> list[str]:
    # C/C++ identifiers remain whole; Chinese uses characters and adjacent bigrams.
    result = re.findall(r"[a-z_][a-z_0-9]*|[0-9]+", value.lower())
    for run in re.findall(r"[\u4e00-\u9fff]+", value):
        result.extend(run)
        result.extend(run[i : i + 2] for i in range(len(run) - 1))
    return result


def build_index(
    source: str | Path,
    destination: str | Path,
    *,
    dataset_kind: Literal["course_history", "synthetic"],
    data_version: str,
) -> str:
    """Import reviewed HistoricalCase JSONL, never raw evaluation rows.

    Conditions are evidence-backed annotations, not inferred from API names.
    Dataset provenance must be confirmed by the caller before import.
    """
    if dataset_kind not in {"course_history", "synthetic"} or not data_version.strip():
        raise IntegrationError("rag_invalid_dataset", "请选择历史/合成材料并提供数据版本。")
    try:
        rows = Path(source).read_text(encoding="utf-8-sig").splitlines()
        cases = [HistoricalCase.model_validate_json(row) for row in rows if row.strip()]
        validate_cases(cases)
        canonical = json.dumps(
            [case.model_dump() for case in cases], ensure_ascii=False, sort_keys=True
        )
        digest = hashlib.sha256(
            (dataset_kind + "\n" + data_version + "\n" + canonical).encode()
        ).hexdigest()
        index = Index(
            dataset_kind=dataset_kind,
            data_version=data_version,
            index_version=digest,
            cases=cases,
        )
        output = Path(destination)
        if output.exists():
            raise IntegrationError("rag_index_exists", "案例索引已存在，请使用新版本路径。")
        output.parent.mkdir(parents=True, exist_ok=True)
        # Publish without replacing an existing index, including concurrent builds.
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=output.parent, delete=False
            ) as handle:
                temporary = Path(handle.name)
                handle.write(index.model_dump_json(indent=2))
            os.link(temporary, output)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return digest
    except (OSError, UnicodeError, ValueError, ValidationError) as exc:
        raise IntegrationError(
            "rag_index_build_failed", "历史索引构建失败，请检查文件和格式。"
        ) from exc


class CaseStore:
    """Load once per service lifetime; rebuild/restart explicitly to change versions."""

    def __init__(
        self,
        path: str | Path,
        *,
        allow_synthetic: bool = False,
        data_version: str | None = None,
        index_version: str | None = None,
    ):
        self.path = Path(path)
        self.allow_synthetic = allow_synthetic
        self.data_version = data_version
        self.index_version = index_version
        self._index: Index | None = None
        self._load_lock = Lock()
        self._ranking = None
        self._ranking_lock = Lock()

    def _ranking_data(self, index: Index):
        # Corpus statistics are immutable for this retriever's loaded version.
        with self._ranking_lock:
            if self._ranking is None:
                documents = [Counter(tokens(case.content)) for case in index.cases]
                frequencies = Counter(token for document in documents for token in document)
                lengths = [sum(document.values()) for document in documents]
                average = (sum(lengths) / len(documents) or 1) if documents else 1
                self._ranking = documents, frequencies, lengths, average
            return self._ranking

    def _load(self) -> Index:
        with self._load_lock:
            return self._load_once()

    def _load_once(self) -> Index:
        if self._index is not None:
            return self._index
        try:
            index = Index.model_validate_json(self.path.read_text(encoding="utf-8"))
            validate_cases(index.cases)
            canonical = json.dumps(
                [case.model_dump() for case in index.cases], ensure_ascii=False, sort_keys=True
            )
            digest = hashlib.sha256(
                (index.dataset_kind + "\n" + index.data_version + "\n" + canonical).encode()
            ).hexdigest()
            if digest != index.index_version:
                raise ValueError("index digest mismatch")
            if index.dataset_kind == "synthetic" and not self.allow_synthetic:
                raise IntegrationError("rag_synthetic_forbidden", "正式检索不能使用合成索引。")
            if (self.data_version and self.data_version != index.data_version) or (
                self.index_version and self.index_version != index.index_version
            ):
                raise IntegrationError("rag_version_mismatch", "索引与实验配置的版本不一致。")
            self._index = index
            return index
        except (OSError, UnicodeError, ValueError, ValidationError) as exc:
            raise IntegrationError("rag_index_unavailable", "历史索引无法读取或校验失败。") from exc

    def _bm25_scores(self, query_tokens: set[str], index: Index) -> list[float]:
        """Score cases with corpus-wide BM25 statistics for vector-candidate reranking."""
        documents, frequencies, lengths, average = self._ranking_data(index)
        scores = []
        for document, length in zip(documents, lengths, strict=True):
            score = 0.0
            for token in sorted(query_tokens & document.keys()):
                frequency = frequencies[token]
                idf = math.log(1 + (len(documents) - frequency + 0.5) / (frequency + 0.5))
                count = document[token]
                score += idf * count * 2.2 / (count + 1.2 * (0.25 + 0.75 * length / average))
            scores.append(score)
        return scores
