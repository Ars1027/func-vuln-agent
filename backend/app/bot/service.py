"""Signed GitHub webhook for PR reports bound to a reviewed commit."""

import asyncio
import hashlib
import hmac
import json
import os
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from app.api.discussion import Question, answer
from app.bot.github import installation_client
from app.bot.presentation import render_report, report_link
from app.bot.review import automatic_review
from app.schemas.models import Report
from fastapi import FastAPI, HTTPException, Request


def command(body: str, slug: str) -> str | None:
    mention, _, text = body.strip().partition(" ")
    if mention.lower() not in {"@" + slug.lower(), "@" + slug.lower() + "[bot]"}:
        return None
    return text.strip() or "review"


def authorized(payload: dict, event: str, repo: str, installation: int) -> bool:
    return (
        payload.get("action") == "created"
        and payload.get("installation", {}).get("id") == installation
        and payload.get("repository", {}).get("full_name", "").casefold() == repo.casefold()
        and payload.get("comment", {}).get("user", {}).get("type") == "User"
        and payload["comment"].get("author_association") in {"OWNER", "MEMBER", "COLLABORATOR"}
        and (
            event == "issue_comment"
            and "pull_request" in payload.get("issue", {})
            or event == "pull_request_review_comment"
            and "pull_request" in payload
        )
    )


def build_app():
    repo = os.environ["FVA_BOT_REPO"]
    slug = os.environ["GITHUB_APP_SLUG"]
    secret = os.environ["GITHUB_WEBHOOK_SECRET"].encode()
    installation = int(os.environ["GITHUB_INSTALLATION_ID"])
    directory = Path(os.getenv("FVA_BOT_DIR", "artifacts/bot"))
    directory.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(directory / "events.sqlite3", check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS jobs(
            id TEXT PRIMARY KEY, event TEXT, payload TEXT, status TEXT, error TEXT
        );
        CREATE TABLE IF NOT EXISTS reviews(
            comment INTEGER PRIMARY KEY, sha TEXT, task TEXT, entries TEXT
        );
        CREATE TABLE IF NOT EXISTS threads(
            root INTEGER PRIMARY KEY, pr INTEGER, sha TEXT, task TEXT, idx_json TEXT
        );
        CREATE TABLE IF NOT EXISTS turns(
            comment_id INTEGER PRIMARY KEY, root INTEGER, question TEXT, answer TEXT
        );
    """)
    wake = asyncio.Event()

    async def deliver(job):
        payload = json.loads(job["payload"])
        review_event = job["event"] == "pull_request_review_comment"
        pr = payload["pull_request" if review_event else "issue"]["number"]
        comment = payload["comment"]
        text = command(comment["body"], slug)
        root = comment.get("in_reply_to_id", comment["id"])
        async with await installation_client() as client:

            async def github(method, path, **kwargs):
                res = await client.request(method, path, **kwargs)
                res.raise_for_status()
                return res.json()

            head = (await github("GET", f"pulls/{pr}"))["head"]["sha"]
            if review_event:
                thread = db.execute(
                    "SELECT * FROM threads WHERE root=? AND pr=?", (root, pr)
                ).fetchone()
                if not thread:
                    return
                task, idx = thread["task"], json.loads(thread["idx_json"])
            else:
                binding = directory / f"{pr}-{head}.json"
                if not binding.exists():
                    if text.casefold() == "review":
                        await automatic_review(github, db, pr, repo, head, comment["id"], slug)
                        return
                    await github(
                        "POST",
                        f"issues/{pr}/comments",
                        json={
                            "body": f"提交 `{head[:12]}` 尚无绑定的检测报告，请先完成该版本的检测。"
                        },
                    )
                    return
                entry = json.loads(binding.read_text(encoding="utf8"))
                task, idx = entry["task"], entry["idx"]

            async with httpx.AsyncClient(
                base_url=os.getenv("FVA_API_URL", "http://127.0.0.1:8000"), timeout=20
            ) as api:
                res = await api.get(f"/api/tasks/{task}/reports")
                res.raise_for_status()
                report = next(
                    Report.model_validate(r) for r in res.json()["reports"] if r["idx"] == idx
                )
            marker = f"<!-- course-review:{comment['id']} -->"
            # Reconcile an interrupted delivery with a comment already accepted by GitHub.
            route = f"pulls/{pr}/comments"
            summary = not review_event and not entry.get("line")
            list_route = f"issues/{pr}/comments" if summary else route
            page = 1
            existing = None
            while True:
                group = await github("GET", list_route, params={"per_page": 100, "page": page})
                existing = next(
                    (
                        c
                        for c in group
                        if c["user"]["login"] == slug + "[bot]" and marker in c["body"]
                    ),
                    None,
                )
                if existing or len(group) < 100:
                    break
                page += 1
            if existing:
                result = existing
            else:
                if text.casefold() == "review":
                    reviewed_sha = thread["sha"] if review_event else head
                    body = await render_report(report, repo, reviewed_sha)
                    if summary:
                        body = f"函数 `{idx}`\n\n{body}"
                else:
                    previous = (
                        db.execute(
                            "SELECT question,answer FROM turns WHERE root=? "
                            "ORDER BY comment_id DESC LIMIT 6",
                            (root,),
                        ).fetchall()
                        if review_event
                        else []
                    )
                    history = []
                    for turn in reversed(previous):
                        history.extend(
                            [
                                {"role": "user", "content": turn["question"][:8000]},
                                {"role": "assistant", "content": turn["answer"][:8000]},
                            ]
                        )
                    body = await answer(
                        report, Question(idx=idx, question=text[:8000], history=history)
                    )
                if link := report_link(task):
                    body += f"\n\n{link}"
                body += f"\n\n{marker}"
                if review_event:
                    result = await github("POST", f"{route}/{root}/replies", json={"body": body})
                elif summary:
                    result = await github("POST", list_route, json={"body": body})
                else:
                    result = await github(
                        "POST",
                        route,
                        json={
                            "body": body,
                            "commit_id": head,
                            "path": entry["path"],
                            "line": entry["line"],
                            "side": "RIGHT",
                        },
                    )
            if review_event:
                with db:
                    db.execute(
                        "INSERT OR REPLACE INTO turns VALUES(?,?,?,?)",
                        (
                            comment["id"],
                            root,
                            text,
                            result["body"]
                            .split("\n\n[查看完整报告]", 1)[0]
                            .removesuffix(marker)
                            .rstrip(),
                        ),
                    )
            if not review_event and not summary:
                with db:
                    db.execute(
                        "INSERT OR REPLACE INTO threads VALUES(?,?,?,?,?)",
                        (result["id"], pr, head, task, json.dumps(idx)),
                    )

    async def worker():
        while True:
            row = db.execute(
                "SELECT * FROM jobs WHERE status='queued' ORDER BY rowid LIMIT 1"
            ).fetchone()
            if row is None:
                wake.clear()
                await wake.wait()
                continue
            try:
                await deliver(row)
            except Exception as exc:
                state, error = "failed", type(exc).__name__
            else:
                state, error = "done", None
            with db:
                db.execute(
                    "UPDATE jobs SET status=?, error=? WHERE id=?", (state, error, row["id"])
                )

    @asynccontextmanager
    async def lifespan(app):
        task = asyncio.create_task(worker())
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            db.close()

    app = FastAPI(lifespan=lifespan)

    @app.post("/github", status_code=202)
    async def webhook(request: Request):
        raw = await request.body()
        signature = "sha256=" + hmac.new(secret, raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(request.headers.get("x-hub-signature-256", ""), signature):
            raise HTTPException(403, "Invalid signature")
        event = request.headers.get("x-github-event", "")
        if event == "ping":
            return {"status": "pong"}
        payload = json.loads(raw)
        if (
            not authorized(payload, event, repo, installation)
            or command(payload["comment"]["body"], slug) is None
        ):
            return {"status": "ignored"}
        delivery = request.headers.get("x-github-delivery")
        if not delivery:
            raise HTTPException(400, "Missing delivery ID")
        with db:
            db.execute(
                """INSERT INTO jobs VALUES(?,?,?,'queued',NULL) ON CONFLICT(id)
                          DO UPDATE SET status='queued' WHERE jobs.status='failed'""",
                (delivery, event, raw.decode()),
            )
        wake.set()
        return {"delivery": delivery}

    return app
