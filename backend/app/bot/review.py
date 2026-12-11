"""Select changed C/C++ definitions and publish the result of a head-pinned review."""

import asyncio
import base64
import json
import os
import re
from pathlib import PurePosixPath

import httpx
import tree_sitter_c
import tree_sitter_cpp
from app.bot.presentation import render_report, report_link
from app.schemas.models import Report
from tree_sitter import Language, Parser

EXTENSIONS = {".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".hh", ".hxx"}


def changed_functions(path, patch, source):
    language = tree_sitter_c if path.endswith(".c") else tree_sitter_cpp
    tree = Parser(Language(language.language())).parse(source)
    added = set()
    removed_at = set()
    line = 0
    for item in patch.splitlines():
        if item.startswith("@@"):
            line = int(re.match(r"@@ -\d+(?:,\d+)? \+(\d+)", item)[1])
        elif item.startswith("-"):
            removed_at.add(line)
        elif item.startswith(("+", " ")):
            if item.startswith("+"):
                added.add(line)
            line += 1
    stack = [tree.root_node]
    while stack:
        node = stack.pop()
        if node.type != "function_definition":
            stack.extend(reversed(node.named_children))
            continue
        start, end = node.start_point.row + 1, node.end_point.row + 1
        anchors = sorted(n for n in added if start <= n <= end)
        if not anchors and not any(start <= n <= end for n in removed_at):
            continue
        yield {
            "idx": f"{path}:{start}",
            "path": path,
            "line": anchors[0] if anchors else None,
            "func": source[node.start_byte : node.end_byte].decode("utf8"),
        }


async def automatic_review(github, db, pr, repo, head, comment_id, slug):
    issue_path = f"issues/{pr}/comments"
    marker = f"<!-- course-auto:{comment_id} -->"

    async def pages(route):
        page = 1
        while True:
            rows = await github("GET", route, params={"per_page": 100, "page": page})
            for row in rows:
                yield row
            if len(rows) < 100:
                return
            page += 1

    prior = next(
        (
            c
            for c in [c async for c in pages(issue_path)]
            if c["user"]["login"] == slug + "[bot]" and marker in c["body"]
        ),
        None,
    )

    async def announce(message):
        nonlocal prior
        body = {"body": message + "\n\n" + marker}
        if prior:
            await github("PATCH", f"issues/comments/{prior['id']}", json=body)
        else:
            prior = await github("POST", issue_path, json=body)

    try:
        await announce(f"正在审查提交 `{head[:12]}` 的 C/C++ 函数。")
        row = db.execute(
            "SELECT task, entries FROM reviews WHERE comment=? AND sha=?", (comment_id, head)
        ).fetchone()
        async with httpx.AsyncClient(
            base_url=os.getenv("FVA_API_URL", "http://127.0.0.1:8000"), timeout=30
        ) as api:
            if row:
                task, entries = row["task"], json.loads(row["entries"])
            else:
                entries = []
                skipped = []
                async for f in pages(f"pulls/{pr}/files"):
                    path = f["filename"]
                    if (
                        f["status"] == "removed"
                        or PurePosixPath(path).suffix.lower() not in EXTENSIONS
                    ):
                        continue
                    if not f.get("patch"):
                        skipped.append(path)
                        continue
                    blob = await github("GET", f"git/blobs/{f['sha']}")
                    entries.extend(
                        changed_functions(path, f["patch"], base64.b64decode(blob["content"]))
                    )
                if (await github("GET", f"pulls/{pr}"))["head"]["sha"] != head:
                    await announce("审查期间 PR 提交已更新，请对新版本重新发起 review。")
                    return
                if skipped:
                    await announce(
                        "GitHub 未提供以下文件的变更范围，本次审查未完成：" + "、".join(skipped)
                    )
                    return
                if not entries:
                    await announce(f"提交 `{head[:12]}` 中未匹配到改动的 C/C++ 函数定义。")
                    return
                commit_url = f"https://github.com/{repo}/commit/{head}"
                response = await api.post(
                    "/api/reviews",
                    json=[
                        {
                            "idx": e["idx"],
                            "func": e.pop("func"),
                            "revision": "commit",
                            "commit_url": commit_url,
                        }
                        for e in entries
                    ],
                )
                response.raise_for_status()
                task = response.json()["task_id"]
                with db:
                    db.execute(
                        "INSERT OR REPLACE INTO reviews VALUES(?,?,?,?)",
                        (comment_id, head, task, json.dumps(entries)),
                    )
            await announce(f"提交 `{head[:12]}` 已创建审查任务 `{task}`（{len(entries)} 个函数）。")
            while True:
                response = await api.get(f"/api/tasks/{task}")
                response.raise_for_status()
                if response.json()["status"] in {"completed", "failed"}:
                    break
                await asyncio.sleep(1)
            response = await api.get(f"/api/tasks/{task}/reports")
            response.raise_for_status()
            snapshot = response.json()
        reports = {r["idx"]: Report.model_validate(r) for r in snapshot["reports"]}
        failures = {f["idx"]: f for f in snapshot["failures"]}
        route = f"pulls/{pr}/comments"
        existing = [c async for c in pages(route) if c["user"]["login"] == slug + "[bot]"]
        findings = []
        unanchored = []
        incomplete = []
        flagged = 0
        uncertain = 0
        for i, e in enumerate(entries):
            idx = e["idx"]
            report = reports.get(idx)
            if report is None:
                err = failures.get(idx, {})
                incomplete.append(
                    f"- `{idx}` · {err.get('message', '未收到检测报告')}"
                    f"（`{err.get('code', 'missing_report')}`）"
                )
                continue
            flagged += report.prediction
            uncertain += any(condition.status == "unknown" for condition in report.conditions)
            if not e["line"]:
                body = await render_report(report, repo, head)
                unanchored.append(f"`{idx}`\n\n{body}")
                continue
            tag = f"<!-- course-auto-line:{comment_id}:{i} -->"
            result = next((c for c in existing if tag in c["body"]), None)
            if not result:
                body = await render_report(report, repo, head)
                try:
                    result = await github(
                        "POST",
                        route,
                        json={
                            "body": body + "\n" + tag,
                            "commit_id": head,
                            "path": e["path"],
                            "line": e["line"],
                            "side": "RIGHT",
                        },
                    )
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code != 422:
                        raise
                    unanchored.append(f"`{idx}`\n\n{body}")
                    continue
            with db:
                db.execute(
                    "INSERT OR REPLACE INTO threads VALUES(?,?,?,?,?)",
                    (result["id"], pr, head, task, json.dumps(idx)),
                )
            if report.prediction:
                url = f"https://github.com/{repo}/pull/{pr}#discussion_r{result['id']}"
                findings.append(f"- [`{idx}`]({url})")

        completed = len(entries) - len(incomplete)
        overview = f"已完成 **{completed}/{len(entries)}** 个 C/C++ 函数的审查。"
        if flagged:
            overview += f" **{flagged}** 个函数有潜在问题。"
        elif completed:
            overview += " 当前证据未发现明确问题。"
        if uncertain:
            overview += f" **{uncertain}** 个函数仍有条件待确认。"
        if incomplete:
            overview += f" **{len(incomplete)}** 个函数的检测未完成。"
        summary = ["### 函数安全审查", overview]
        if findings:
            summary.append("**行内发现**\n\n" + "\n".join(findings))
        if unanchored:
            summary.append("**其他审查结果**")
            summary.extend(unanchored)
        if incomplete:
            summary.append("**检测未完成**\n\n" + "\n".join(incomplete))
        commit = f"提交 `{head[:12]}`"
        if link := report_link(task):
            commit += f" · {link}"
        summary.append(commit)
        await announce("\n\n".join(summary))
    except Exception as exc:
        await announce(
            f"提交 `{head[:12]}` 的审查执行失败（`{type(exc).__name__}`）。"
            "请检查 Bot 与检测 API 的连接及任务记录。"
        )
        raise
