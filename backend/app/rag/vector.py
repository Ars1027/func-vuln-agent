"""Immutable vector bundles, bound to the validated historical index and encoder."""

import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from app.rag.store import CaseStore
from app.schemas.ports import IntegrationError


class Chunk(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    case_id: str
    start: int = Field(ge=0)
    end: int = Field(gt=0)


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    schema_version: Literal[1] = 1
    source_index_version: str
    data_version: str
    encoder: dict
    case_ids: list[str]
    chunks: list[Chunk]
    dimension: int = Field(gt=0)
    vectors_sha256: str
    index_version: str


def fingerprint(value) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()


def file_digest(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def validate_vectors(values, rows: int, dimension: int):
    if values.shape != (rows, dimension) or values.dtype != np.dtype("float32"):
        raise ValueError("vector shape or dtype mismatch")
    if not np.isfinite(values).all():
        raise ValueError("non-finite vectors")
    if rows and not np.allclose(np.linalg.norm(values, axis=1), 1.0, atol=1e-4):
        raise ValueError("vectors must have unit length")


def build_vectors(retriever: CaseStore, destination: str | Path, encoder) -> Manifest:
    """Publish a new directory only after all files have been written and validated."""
    output = Path(destination)
    temporary = None
    try:
        if output.exists():
            raise ValueError("destination already exists")
        index = retriever._load()
        chunks, texts = [], []
        for case in index.cases:
            for text, start, end in encoder.chunks(case.content):
                chunks.append(Chunk(case_id=case.case_id, start=start, end=end))
                texts.append(text)
        vectors = (
            np.asarray(encoder.encode(texts, progress=True), dtype=np.float32)
            if texts
            else np.empty((0, encoder.dimension), dtype=np.float32)
        )
        validate_vectors(vectors, len(chunks), encoder.dimension)
        output.parent.mkdir(parents=True, exist_ok=True)
        temporary = Path(tempfile.mkdtemp(prefix=".vectors-", dir=output.parent))
        np.save(temporary / "vectors.npy", vectors, allow_pickle=False)
        payload = dict(
            schema_version=1,
            source_index_version=index.index_version,
            data_version=index.data_version,
            encoder=encoder.identity,
            case_ids=[case.case_id for case in index.cases],
            chunks=[chunk.model_dump() for chunk in chunks],
            dimension=encoder.dimension,
            vectors_sha256=file_digest(temporary / "vectors.npy"),
        )
        manifest = Manifest(**payload, index_version=fingerprint(payload))
        (temporary / "manifest.json").write_text(
            manifest.model_dump_json(indent=2),
            encoding="utf-8",
        )
        os.rename(temporary, output)
        temporary = None
        return manifest
    except (OSError, ValueError) as exc:
        raise IntegrationError(
            "rag_vector_build_failed", "向量索引构建失败，请检查输入并使用新的输出目录。"
        ) from exc
    finally:
        if temporary is not None:
            shutil.rmtree(temporary)


def load_vectors(path: str | Path, index, encoder):
    try:
        path = Path(path)
        manifest = Manifest.model_validate_json((path / "manifest.json").read_text("utf-8"))
        payload = manifest.model_dump(exclude={"index_version"})
        if fingerprint(payload) != manifest.index_version:
            raise ValueError("manifest changed")
        if (
            manifest.source_index_version != index.index_version
            or manifest.data_version != index.data_version
            or manifest.case_ids != [case.case_id for case in index.cases]
            or manifest.encoder != encoder.identity
            or manifest.dimension != encoder.dimension
        ):
            raise IntegrationError(
                "rag_version_mismatch", "数据、模型或分块配置已变化，请重建向量索引。"
            )
        if file_digest(path / "vectors.npy") != manifest.vectors_sha256:
            raise ValueError("vectors changed")
        values = np.load(path / "vectors.npy", allow_pickle=False)
        validate_vectors(values, len(manifest.chunks), manifest.dimension)
        positions = {case_id: i for i, case_id in enumerate(manifest.case_ids)}
        if any(c.case_id not in positions or c.end <= c.start for c in manifest.chunks):
            raise ValueError("invalid chunk reference")
        owners = np.array([positions[c.case_id] for c in manifest.chunks], dtype=np.int64)
        values.flags.writeable = False
        return manifest, values, owners
    except (OSError, ValueError, EOFError) as exc:
        raise IntegrationError(
            "rag_vector_unavailable", "向量索引无法读取或校验失败，请重新构建。"
        ) from exc
