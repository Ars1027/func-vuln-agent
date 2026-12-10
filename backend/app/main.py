"""本地单用户服务的组件装配入口。"""

import os
from pathlib import Path

from app.agent import AgentRunner, openai_model_factory
from app.api.service import create_app
from app.evaluation import CourseExporter
from app.integrations import UnavailableAdapters
from app.rag.config import configured_retriever
from app.rag.retriever import HistoricalRetriever
from app.repository import RepositoryAdapters
from app.repository.urls import DEFAULT_ALLOWED_HOSTS, parse_commit_url
from app.schemas.models import RunConfig
from app.schemas.ports import IntegrationError, Services


def load_config() -> RunConfig:
    return RunConfig(
        model=os.getenv("FVA_MODEL") or "unconfigured",
        temperature=float(os.getenv("FVA_TEMPERATURE", "0")),
        max_output_tokens=int(os.getenv("FVA_MAX_OUTPUT_TOKENS", "2048")),
        max_model_calls=int(os.getenv("FVA_MAX_MODEL_CALLS", "28")),
        max_tool_calls=int(os.getenv("FVA_MAX_TOOL_CALLS", "32")),
        timeout_seconds=float(os.getenv("FVA_TIMEOUT_SECONDS", "300")),
        data_version=os.getenv("FVA_DATA_VERSION"),
        index_version=os.getenv("FVA_INDEX_VERSION"),
        prompt_version=os.getenv("FVA_PROMPT_VERSION", "conditions-v3"),
    )


def configured_model(config: RunConfig):
    deepseek = config.model.startswith("deepseek-") and os.getenv("DEEPSEEK_API_KEY")
    if config.model == "unconfigured" or not (deepseek or os.getenv("OPENAI_API_KEY")):
        raise IntegrationError("model_unconfigured", "请设置 FVA_MODEL 和对应服务的 API 密钥。")
    return openai_model_factory(config)


def load_allowed_hosts() -> tuple[str, ...]:
    value = os.getenv("FVA_REPOSITORY_HOSTS")
    if not value:
        return DEFAULT_ALLOWED_HOSTS
    hosts = tuple(host.strip().lower() for host in value.split(",") if host.strip())
    return hosts or DEFAULT_ALLOWED_HOSTS


def build_app():
    config = load_config()
    backend = os.getenv("FVA_RAG_BACKEND", "fts5")
    hosts = load_allowed_hosts()
    canonical_source = None
    review_runner = None
    if backend == "bge":
        retriever, config = configured_retriever(config)
    elif backend == "fts5":
        # Direct requests without a prepared sample cannot safely exclude its fix.
        retriever = UnavailableAdapters()
        index = Path(os.getenv("FVA_HISTORY_INDEX", "storage/history.sqlite3"))

        def canonical_source(commit_url: str) -> str:
            target = parse_commit_url(commit_url, hosts)
            return f"https://{target.host}/{target.owner}/{target.repo}/commit/{target.commit}"

        def review_runner(commit_url: str):
            revision = parse_commit_url(commit_url, hosts).commit
            return AgentRunner(
                repository,
                HistoricalRetriever(index, exclude_commit=revision),
                configured_model,
                config,
            )
    else:
        raise IntegrationError("rag_invalid_config", "FVA_RAG_BACKEND must be fts5 or bge.")

    repository = RepositoryAdapters(
        os.getenv("FVA_STORAGE_DIR", "storage"),
        allowed_hosts=hosts,
    )
    services = Services(
        runner=AgentRunner(
            repository=repository,
            retriever=retriever,
            model_factory=configured_model,
            config=config,
        ),
        preparation=repository,
        exporter=CourseExporter(),
        review_runner=review_runner,
        canonical_source=canonical_source,
        config=config,
    )
    return create_app(
        services,
        Path(os.getenv("FVA_DB_PATH", "artifacts/tasks.sqlite3")),
        concurrency=int(os.getenv("FVA_CONCURRENCY", "2")),
    )
