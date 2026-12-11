import hashlib
import hmac
import json
import sqlite3
import time

import httpx
from app.bot import presentation, service
from app.bot.review import automatic_review, changed_functions
from app.schemas.models import Report
from fastapi.testclient import TestClient


def test_signed_review_and_thread_reply(tmp_path, monkeypatch):
    for key, value in {
        "FVA_BOT_REPO": "owner/repo",
        "GITHUB_APP_SLUG": "course",
        "GITHUB_WEBHOOK_SECRET": "fixture",
        "GITHUB_INSTALLATION_ID": "42",
        "FVA_BOT_DIR": str(tmp_path),
        "FVA_WEB_URL": "http://127.0.0.1:5173",
    }.items():
        monkeypatch.setenv(key, value)
    sha = "a" * 40
    entry = {"task": "task", "idx": 5, "line": 10, "path": "fixture.cpp"}
    (tmp_path / f"14-{sha}.json").write_text(json.dumps(entry))
    published = []
    async_client = httpx.AsyncClient

    def fake(req):
        path = req.url.path
        if path.endswith("/reports"):
            return httpx.Response(
                200, json={"reports": [{"idx": 5, "prediction": 0, "reason": "fixture"}]}
            )
        if req.method == "POST":
            record = {
                **json.loads(req.content),
                "id": len(published) + 100,
                "user": {"login": "course[bot]"},
            }
            published.append((path, record))
            return httpx.Response(201, json=record)
        if path.endswith("/comments"):
            return httpx.Response(200, json=[r for _, r in published])
        assert path.endswith("/pulls/14")
        return httpx.Response(200, json={"head": {"sha": sha}})

    def client(**kwargs):
        return async_client(**kwargs, transport=httpx.MockTransport(fake))

    async def installed():
        return client(base_url="https://example.test/repos/owner/repo/")

    async def answer(report, question):
        assert report.idx == 5
        return "fixture reply"

    async def explain(report, question):
        assert report.reason == "fixture"
        assert "简体中文" in question.question and report.trace == []
        return "检查资源使用\n代码证据显示，所有返回路径均已处理资源。"

    monkeypatch.setattr(service, "installation_client", installed)
    monkeypatch.setattr(service.httpx, "AsyncClient", client)
    monkeypatch.setattr(service, "answer", answer)
    monkeypatch.setattr(presentation, "answer", explain)
    with TestClient(service.build_app()) as web:

        def send(delivery, event, extra, comment):
            data = json.dumps(
                {
                    "action": "created",
                    "installation": {"id": 42},
                    "repository": {"full_name": "owner/repo"},
                    **extra,
                    "comment": {"user": {"type": "User"}, "author_association": "OWNER", **comment},
                }
            ).encode()
            headers = {
                "x-github-event": event,
                "x-github-delivery": delivery,
                "x-hub-signature-256": "sha256="
                + hmac.new(b"fixture", data, hashlib.sha256).hexdigest(),
            }
            assert web.post("/github", content=data, headers=headers).status_code == 202
            for _ in range(120):
                with sqlite3.connect(tmp_path / "events.sqlite3") as db:
                    status = db.execute(
                        "select status from jobs where id=?", (delivery,)
                    ).fetchone()
                if status and status[0] != "queued":
                    assert status[0] == "done"
                    return
                time.sleep(0.01)
            raise AssertionError("delivery did not finish")

        assert web.post("/github", content=b"{}").status_code == 403
        trigger = {"id": 1, "body": "@course review"}
        for delivery in ["one", "one", "again"]:
            send(delivery, "issue_comment", {"issue": {"number": 14, "pull_request": {}}}, trigger)
        assert len(published) == 1 and published[0][1]["commit_id"] == sha
        body = published[0][1]["body"]
        assert body.startswith("**当前证据未发现明确问题**")
        details = body.split("<summary>审查依据</summary>")[1]
        assert "所有返回路径均已处理资源" in details and "fixture" not in details
        assert "查看完整报告" not in body and "127.0.0.1:5173" not in body
        send(
            "two",
            "pull_request_review_comment",
            {"pull_request": {"number": 14}},
            {"id": 2, "body": "@course explain", "in_reply_to_id": 100},
        )
        assert published[-1][0].endswith("/pulls/14/comments/100/replies")
        assert "fixture reply" in published[-1][1]["body"]
        assert "查看完整报告" not in published[-1][1]["body"]


async def test_render_report_uses_chinese_fallback_when_explanation_fails(monkeypatch):
    async def unavailable(report, question):
        raise TimeoutError

    monkeypatch.setattr(presentation, "answer", unavailable)
    report = Report(idx="example", prediction=1, reason="Original report text")
    comment = await presentation.render_report(report, "owner/repo", "a" * 40)
    assert "发现潜在问题" in comment and "中文说明暂未生成" in comment
    assert report.reason not in comment


async def test_automatic_review_summarizes_partial_results_and_reuses_threads(monkeypatch):
    sha = "a" * 40
    entries = [
        {"idx": f"fixture.cpp:{line}", "path": "fixture.cpp", "line": line}
        for line in (1, 5, 9, 13)
    ]
    finding = {
        "idx": "fixture.cpp:1",
        "prediction": 1,
        "reason": "The error path skips cleanup.",
        "hypotheses": [{"id": "h1", "statement": "Release the handle on the error path"}],
        "conditions": [
            {
                "id": "c1",
                "hypothesis_id": "h1",
                "statement": "The early return leaves the handle open.",
                "status": "supported",
                "reason": "The cleanup is below the return.",
                "evidence_ids": ["e1"],
            },
        ],
        "evidence": [
            {
                "id": "e1",
                "kind": "code",
                "content": "return error;",
                "snapshot_ref": "review",
                "path": "src/fixture (copy).cpp",
                "start_line": 2,
                "end_line": 3,
            },
        ],
    }
    snapshot = {
        "reports": [
            finding,
            {"idx": "fixture.cpp:5", "prediction": 0, "reason": "Completed checks."},
            {**finding, "idx": "fixture.cpp:9"},
        ],
        "failures": [{"idx": "fixture.cpp:13", "code": "timeout", "message": "检测超时"}],
    }
    async_client = httpx.AsyncClient

    def fake_api(request):
        if request.url.path.endswith("/reports"):
            return httpx.Response(200, json=snapshot)
        assert request.url.path == "/api/tasks/job"
        return httpx.Response(200, json={"status": "failed"})

    def client(**kwargs):
        return async_client(**kwargs, transport=httpx.MockTransport(fake_api))

    async def explain(report, question):
        if report.prediction:
            return "错误路径遗漏资源释放\n提前返回时跳过资源清理，代码证据见 e1。"
        return "检查返回路径\n代码证据支持当前判定。"

    monkeypatch.setattr(httpx, "AsyncClient", client)
    monkeypatch.setattr(presentation, "answer", explain)
    monkeypatch.setenv("FVA_WEB_URL", "https://reports.example.test/")
    issue_comments = []
    inline_comments = []

    async def github(method, route, **kwargs):
        comments = issue_comments if route.startswith("issues/") else inline_comments
        if method == "GET":
            return comments
        data = kwargs["json"]
        if method == "PATCH":
            comments[0].update(data)
            return comments[0]
        if data.get("line") == 9:
            response = httpx.Response(422, request=httpx.Request("POST", "https://example.test"))
            response.raise_for_status()
        comment = {"id": 100 + len(comments), "user": {"login": "course[bot]"}, **data}
        comments.append(comment)
        return comment

    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE reviews(comment PRIMARY KEY, sha, task, entries);
        CREATE TABLE threads(root PRIMARY KEY, pr, sha, task, idx_json);
    """)
    db.execute("INSERT INTO reviews VALUES(?,?,?,?)", (7, sha, "job", json.dumps(entries)))
    try:
        for _ in range(2):
            await automatic_review(github, db, 15, "owner/repo", sha, 7, "course")
        assert [row["sha"] for row in db.execute("SELECT * FROM threads")] == [sha, sha]
    finally:
        db.close()

    assert len(issue_comments) == 1 and len(inline_comments) == 2
    summary = issue_comments[0]["body"]
    assert "**3/4**" in summary and "**2** 个函数有潜在问题" in summary
    assert "**1** 个函数的检测未完成" in summary and "检测超时" in summary
    assert "#discussion_r100" in summary and "`fixture.cpp:9`" in summary
    assert "(https://reports.example.test/?task=job)" in summary
    body = inline_comments[0]["body"]
    assert body.startswith("**潜在问题 · 错误路径遗漏资源释放**")
    assert "提前返回时跳过资源清理" in body.split("<summary>审查依据</summary>")[1]
    assert "The error path skips cleanup." not in body
    assert f"/blob/{sha}/src/fixture%20%28copy%29.cpp#L2-L3" in body
    assert inline_comments[1]["body"].startswith("**当前证据未发现明确问题**")


def test_changed_functions_selects_only_changed_definition():

    code = b"int unchanged() { return 0; }\nint example() {\n  return 2;\n}\n"
    patch = (
        "@@ -1,4 +1,4 @@\n int unchanged() { return 0; }\n"
        " int example() {\n-  return 1;\n+  return 2;\n }"
    )
    chosen = list(changed_functions("fixture.cpp", patch, code))
    assert chosen == [
        {
            "idx": "fixture.cpp:2",
            "path": "fixture.cpp",
            "line": 3,
            "func": "int example() {\n  return 2;\n}",
        }
    ]
