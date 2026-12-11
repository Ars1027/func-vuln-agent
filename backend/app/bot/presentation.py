"""Render completed detection reports for GitHub readers."""

import asyncio
import logging
import os
import re
from html import escape
from urllib.parse import quote, urlsplit

from app.api.discussion import Question, answer
from app.diagnostics import log_failure
from app.schemas.models import CodeEvidence, Report
from openai import OpenAIError

logger = logging.getLogger(__name__)

CONDITION_LABELS = {
    "supported": "有证据支持",
    "refuted": "有证据反驳",
    "unknown": "待确认",
}


def report_link(task: str) -> str | None:
    web = os.getenv("FVA_WEB_URL", "http://127.0.0.1:5173").rstrip("/")
    if urlsplit(web).hostname in {"127.0.0.1", "localhost", "::1"}:
        return None
    return f"[查看完整报告]({web}/?task={quote(task, safe='')})"


def code_link(evidence: CodeEvidence, repo: str, head: str) -> str:
    lines = str(evidence.start_line)
    anchor = f"L{evidence.start_line}"
    if evidence.start_line != evidence.end_line:
        lines += f"–{evidence.end_line}"
        anchor += f"-L{evidence.end_line}"
    url = f"https://github.com/{repo}/blob/{head}/{quote(evidence.path)}#{anchor}"
    return f"[{evidence.id} · `{evidence.path}:{lines}`]({url})"


async def chinese_explanation(report: Report) -> tuple[str, str]:
    question = Question(
        idx=report.idx,
        question=(
            "把这份已完成的报告改写成面向 GitHub 用户的简体中文审查依据。"
            "第一行用不超过 24 个中文字概括主要问题或检查要点，代码标识符放在正文。"
            "第二行用两三句简洁的中文说明最关键的代码行为和影响，"
            "只保留原报告中实际影响结论的证据缺口。"
            "沿用已有判定，可引用证据 ID（如 e1）。"
            "省略假设编号、条件编号、内部字段、英文状态词以及无关的排查项目。"
            "仅输出两行纯文本。"
        ),
    )
    try:
        explanation = await asyncio.wait_for(
            answer(report.model_copy(update={"trace": []}), question), timeout=25
        )
    except (OpenAIError, TimeoutError, ValueError, RuntimeError) as exc:
        log_failure(logger, "review_explanation", exc, idx=report.idx)
        return "", ""

    lines = [line.strip() for line in explanation.splitlines() if line.strip()]
    title = lines[0] if len(lines) > 1 and len(lines[0]) <= 30 else ""
    reason = " ".join(lines[1:] if title else lines)
    if not re.search(r"[\u4e00-\u9fff]", reason):
        return "", ""
    return (
        escape(title, quote=False) if re.search(r"[\u4e00-\u9fff]", title) else "",
        escape(reason, quote=False).replace("[", r"\[").replace("]", r"\]"),
    )


async def render_report(report: Report, repo: str, head: str) -> str:
    topic, reason = await chinese_explanation(report)
    if report.prediction:
        title = f"潜在问题 · {topic}" if topic else "发现潜在问题"
    else:
        title = "当前证据未发现明确问题"
    body = [f"**{title}**"]
    counts = {
        status: sum(condition.status == status for condition in report.conditions)
        for status in CONDITION_LABELS
    }
    unknown = counts["unknown"]
    if not report.prediction and counts["refuted"]:
        body.append(f"代码证据反驳了 {counts['refuted']} 个漏洞成立条件。")
    if unknown:
        body.append(f"报告中有 {unknown} 个条件待确认。")

    code = {
        evidence.id: code_link(evidence, repo, head)
        for evidence in report.evidence
        if isinstance(evidence, CodeEvidence)
    }
    details = [reason or "中文说明暂未生成。"]
    if report.conditions:
        details.append(
            " · ".join(
                f"{CONDITION_LABELS[status]} {count} 项"
                for status, count in counts.items()
                if count
            )
        )
    if code:
        details.append("代码证据 · " + "、".join(list(code.values())[:4]))
    body.append(
        "<details>\n<summary>审查依据</summary>\n\n" + "\n\n".join(details) + "\n\n</details>"
    )
    return "\n\n".join(body)
