"""Command-line entry points for offline historical-condition processing."""

from app.rag.conditions import (
    ConfiguredConditionModel,
    condition_status,
    export_conditions,
    import_condition_responses,
    prepare_conditions,
    run_conditions,
)
from app.schemas.ports import IntegrationError

CONDITION_COMMANDS = {
    "prepare-conditions",
    "extract-conditions",
    "condition-status",
    "import-conditions",
    "export-conditions",
}


def add_condition_commands(commands):
    prepare = commands.add_parser("prepare-conditions", help="从已隔离测试集的历史索引准备提取任务")
    prepare.add_argument("source")
    prepare.add_argument("index")
    prepare.add_argument("destination")
    prepare.add_argument("--limit", type=int, default=20)
    extract = commands.add_parser("extract-conditions", help="调用已配置模型生成待复核候选")
    extract.add_argument("directory")
    extract.add_argument("--retry-failed", action="store_true")
    extract.add_argument(
        "--retry-interrupted",
        action="store_true",
        help="确认可能重复计费后，重新发送结果未知的请求",
    )
    extract.add_argument("--attempts", type=int, default=2)
    extract.add_argument("--max-chars", type=int, default=60000)
    status = commands.add_parser("condition-status", help="统计进度并生成可阅读的复核材料")
    status.add_argument("directory")
    imported = commands.add_parser(
        "import-conditions", help="校验并导入外部整理的候选（不自动批准）"
    )
    imported.add_argument("directory")
    imported.add_argument("source")
    imported.add_argument("--producer", required=True)
    exported = commands.add_parser("export-conditions", help="按复核决定导出 prepare 可用的标注")
    exported.add_argument("directory")
    exported.add_argument("reviews")
    exported.add_argument("destination")


def run_condition_command(args):
    try:
        if args.command == "prepare-conditions":
            return prepare_conditions(args.source, args.index, args.destination, limit=args.limit)
        if args.command == "extract-conditions":
            client = ConfiguredConditionModel()
            return run_conditions(
                args.directory,
                client,
                client.config,
                retry_failed=args.retry_failed,
                retry_interrupted=args.retry_interrupted,
                max_attempts=args.attempts,
                max_chars=args.max_chars,
            )
        if args.command == "condition-status":
            return condition_status(args.directory)
        if args.command == "import-conditions":
            return import_condition_responses(args.directory, args.source, producer=args.producer)
        return export_conditions(args.directory, args.reviews, args.destination)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise IntegrationError("rag_condition_input", "条件处理文件无法读取或格式不合法。") from exc
