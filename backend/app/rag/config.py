"""Configure BGE recall and BM25 reranking through the shared Retriever protocol."""

import os

from app.schemas.ports import IntegrationError


def configured_retriever(config):
    path = os.getenv("FVA_RAG_INDEX", "storage/rag/index.json")
    try:
        from app.rag.hybrid import HybridRetriever

        retriever = HybridRetriever(
            path,
            os.getenv("FVA_RAG_VECTORS", "storage/rag/history-bge-v1"),
            os.getenv("FVA_RAG_MODEL", "storage/models/bge-small-en-v1.5"),
            recall_k=int(os.getenv("FVA_RAG_RECALL_K", "20")),
            min_similarity=float(os.getenv("FVA_RAG_MIN_SIMILARITY", "0")),
            data_version=config.data_version,
            index_version=config.index_version,
        )
        # Record the full retrieval configuration, including vector and model versions.
        details = retriever.describe()
        config = config.model_copy(
            update={
                "data_version": details["data_version"],
                "index_version": details["index_version"],
            }
        )
        return retriever, config
    except ImportError as exc:
        raise IntegrationError(
            "rag_embedding_unavailable", "请在服务环境安装 requirements-rag.txt。"
        ) from exc
    except ValueError as exc:
        raise IntegrationError("rag_invalid_config", "请检查 RAG 环境变量的数值。") from exc
