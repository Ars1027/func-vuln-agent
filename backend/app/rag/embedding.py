"""Local BGE encoding. Documents and queries are split before model inference."""

import hashlib
from importlib.metadata import version
from pathlib import Path
from threading import Lock

from app.schemas.ports import IntegrationError

QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


def model_digest(path: Path) -> str:
    """Bind the tokenizer, weights and model configuration, independently of location."""
    digest = hashlib.sha256()
    files = sorted(
        p
        for p in path.rglob("*")
        if p.is_file() and p.suffix in {".json", ".safetensors", ".bin", ".txt", ".model"}
    )
    if not files or not (path / "modules.json").is_file():
        raise ValueError("not a local SentenceTransformer model")
    for file in files:
        digest.update(file.relative_to(path).as_posix().encode() + b"\0")
        with file.open("rb") as handle:
            digest.update(hashlib.file_digest(handle, "sha256").digest())
    return digest.hexdigest()


def split_text(tokenizer, text: str, *, size: int, overlap: int, maximum: int, prefix: str = ""):
    """Return (model input, start token, end token), without dropping a long tail.

    Full-text tokenization is allowed to exceed the model limit: only the checked
    chunks enter the model. Decode/encode can change length, so check each chunk.
    """
    if type(size) is not int or type(overlap) is not int or not 0 <= overlap < size:
        raise ValueError("invalid chunk size or overlap")
    ids = tokenizer.encode(text, add_special_tokens=False, truncation=False, verbose=False)
    start = 0
    while start < len(ids):
        end = min(start + size, len(ids))
        while end > start:
            body = tokenizer.decode(ids[start:end], skip_special_tokens=True)
            value = prefix + body
            count = len(tokenizer.encode(value, truncation=False, verbose=False))
            if count <= maximum:
                break
            end -= max(1, count - maximum)
        if end <= start:
            raise ValueError("model token budget cannot fit a chunk")
        if body.strip():
            yield value, start, end
        if end == len(ids):
            break
        start = end - min(overlap, end - start - 1)


class BGEEncoder:
    """Load only local model files; never download or send course text to a service."""

    def __init__(self, path: str | Path, *, chunk_tokens: int = 400, overlap: int = 32):
        try:
            from sentence_transformers import SentenceTransformer

            self.path = Path(path)
            digest = model_digest(self.path)
            self.model = SentenceTransformer(
                str(self.path.resolve()),
                device="cpu",
                local_files_only=True,
                trust_remote_code=False,
            )
            self.maximum = min(int(self.model.max_seq_length), 512)
            self.model.max_seq_length = self.maximum
            if not 0 <= overlap < chunk_tokens <= self.maximum - 32:
                raise ValueError("invalid chunk configuration")
            self.chunk_tokens, self.overlap = chunk_tokens, overlap
            get_dimension = getattr(self.model, "get_embedding_dimension", None)
            self.dimension = int((get_dimension or self.model.get_sentence_embedding_dimension)())
            self.identity = {
                "model_sha256": digest,
                "dimension": self.dimension,
                "max_tokens": self.maximum,
                "chunk_tokens": chunk_tokens,
                "overlap": overlap,
                "query_prefix": QUERY_PREFIX,
                "implementation": "bge-chunks-v1",
                "sentence_transformers": version("sentence-transformers"),
                "transformers": version("transformers"),
                "torch": version("torch"),
                "numpy": version("numpy"),
            }
            self._lock = Lock()
        except ImportError as exc:
            raise IntegrationError(
                "rag_embedding_unavailable", "请在当前 Python 环境安装 requirements-rag.txt。"
            ) from exc
        except (OSError, ValueError, RuntimeError) as exc:
            raise IntegrationError(
                "rag_embedding_unavailable", "本地 BGE 模型无法加载，请检查模型路径和文件。"
            ) from exc

    def chunks(self, text: str, *, query: bool = False):
        try:
            # Tokenizer state is also shared with model.encode.
            with self._lock:
                return list(
                    split_text(
                        self.model.tokenizer,
                        text,
                        size=self.chunk_tokens,
                        overlap=self.overlap,
                        maximum=self.maximum,
                        prefix=QUERY_PREFIX if query else "",
                    )
                )
        except (ValueError, RuntimeError) as exc:
            raise IntegrationError(
                "rag_embedding_failed", "文本分块失败，请检查模型配置。"
            ) from exc

    def encode(self, texts: list[str], *, progress: bool = False):
        try:
            # SentenceTransformer inference is serialized for concurrent Agent calls.
            with self._lock:
                return self.model.encode(
                    texts,
                    batch_size=16,
                    normalize_embeddings=True,
                    convert_to_numpy=True,
                    show_progress_bar=progress,
                    prompt="",
                )
        except (OSError, ValueError, RuntimeError) as exc:
            raise IntegrationError("rag_embedding_failed", "本地向量计算失败。") from exc
