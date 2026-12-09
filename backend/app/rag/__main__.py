"""Run with PYTHONPATH=backend python -m app.rag."""

import argparse
import asyncio
import json

from app.rag import CaseStore, build_index
from app.rag.conditions_cli import CONDITION_COMMANDS, add_condition_commands, run_condition_command
from app.rag.prepare import prepare_history
from app.schemas.ports import IntegrationError


def main() -> None:
    parser = argparse.ArgumentParser(description="历史案例索引与检索（仅本地材料）")
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare", help="将课程历史训练集转换并构建索引")
    prepare.add_argument("source")
    prepare.add_argument("destination", help="尚不存在的输出目录")
    prepare.add_argument("--course-history", action="store_true", required=True)
    prepare.add_argument("--exclude", help="仅用于排除重叠记录的测试集 JSONL")
    prepare.add_argument("--annotations", help="有原文依据的条件标注 JSONL")
    prepare.add_argument("--limit", type=int, help="小规模演示的最大记录数")
    build = commands.add_parser("build")
    build.add_argument("source")
    build.add_argument("destination", help="尚不存在的新版本索引路径")
    build.add_argument("--dataset-kind", choices=["course_history", "synthetic"], required=True)
    build.add_argument("--data-version", required=True)
    vectors = commands.add_parser("build-vectors", help="使用本地 BGE 建立持久化向量索引")
    vectors.add_argument("index")
    vectors.add_argument("destination", help="尚不存在的输出目录")
    vectors.add_argument("--model", required=True, help="本地 BGE Small 英文模型目录")
    vectors.add_argument("--allow-synthetic", action="store_true")
    hybrid = commands.add_parser("search", help="BGE 向量召回，再以 BM25 排序")
    hybrid.add_argument("index")
    hybrid.add_argument("vectors")
    hybrid.add_argument("query")
    hybrid.add_argument("--model", required=True)
    hybrid.add_argument("--limit", type=int, default=5)
    hybrid.add_argument("--recall-k", type=int, default=20)
    hybrid.add_argument("--min-similarity", type=float, default=0.0)
    hybrid.add_argument("--allow-synthetic", action="store_true")
    hybrid.add_argument("--explain", action="store_true", help="额外输出候选顺序、分数和版本")
    add_condition_commands(commands)
    args = parser.parse_args()
    try:
        if args.command in CONDITION_COMMANDS:
            output = run_condition_command(args)
        elif args.command == "prepare":
            report = prepare_history(
                args.source,
                args.destination,
                course_history=args.course_history,
                exclude=args.exclude,
                annotations=args.annotations,
                limit=args.limit,
            )
            output = {key: value for key, value in report.items() if key != "provenance"}
        elif args.command == "build":
            output = build_index(
                args.source,
                args.destination,
                dataset_kind=args.dataset_kind,
                data_version=args.data_version,
            )
        elif args.command == "build-vectors":
            from app.rag.embedding import BGEEncoder
            from app.rag.vector import build_vectors

            manifest = build_vectors(
                CaseStore(args.index, allow_synthetic=args.allow_synthetic),
                args.destination,
                BGEEncoder(args.model),
            )
            output = {
                "cases": len(manifest.case_ids),
                "chunks": len(manifest.chunks),
                "dimension": manifest.dimension,
                "data_version": manifest.data_version,
                "vector_index_version": manifest.index_version,
                "destination": args.destination,
            }
        elif args.command == "search":
            from app.rag.hybrid import HybridRetriever

            retriever = HybridRetriever(
                args.index,
                args.vectors,
                args.model,
                recall_k=args.recall_k,
                min_similarity=args.min_similarity,
                allow_synthetic=args.allow_synthetic,
            )
            if args.explain:
                output = {**retriever.describe(), **retriever.inspect(args.query, args.limit)}
            else:
                cases = asyncio.run(retriever.search_cases(args.query, args.limit))
                output = [case.model_dump() for case in cases]
        # The build command returns a plain digest; other commands return JSON.
        print(
            output if isinstance(output, str) else json.dumps(output, ensure_ascii=False, indent=2)
        )
        if args.command == "extract-conditions":
            if output.get("in_progress", 0):
                parser.exit(
                    1, "rag_condition_interrupted: 存在结果未知的调用，请先核对再显式重试。\n"
                )
            if output.get("failed", 0):
                parser.exit(1, "rag_condition_partial_failure: 部分案例失败，详情见任务目录。\n")
    except IntegrationError as exc:
        parser.exit(1, f"{exc.code}: {exc.message}\n")
    except ImportError:
        parser.exit(1, "rag_embedding_unavailable: 请在当前环境安装 requirements-rag.txt。\n")


if __name__ == "__main__":
    main()
