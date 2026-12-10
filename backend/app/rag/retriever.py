"""Retrieve source-backed historical review material from a fixed course catalog."""

import asyncio
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from app.rag.catalog import search
from app.schemas.models import HistoricalCase, HistoricalCondition
from app.schemas.ports import IntegrationError


def excerpt(text: str, pattern: str, source: str) -> list[HistoricalCondition]:
    # Quote a complete short sentence or commit subject; omit uncertain fragments.
    for sentence in re.split(r"(?<=[.!?])\s+|\n\s*\n", text or ""):
        sentence = sentence.strip()
        if 12 <= len(sentence) <= 500 and re.search(pattern, sentence, re.I):
            return [HistoricalCondition(statement=sentence, excerpt=sentence, source=source)]
    return []


class HistoricalRetriever:
    def __init__(self, index: Path, *, exclude_commit: str):
        if not re.fullmatch(r"[0-9a-fA-F]{7,40}", exclude_commit):
            raise ValueError("A valid course revision is required.")
        self.index = index
        self.exclude_commit = exclude_commit.lower()

    def _lookup(self, query: str, limit: int):
        # Many rows share a commit description. Retrieve each verified pair once.
        found = search(self.index, query, 2 * limit, self.exclude_commit)
        cases = []
        seen = set()
        with closing(sqlite3.connect(self.index.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            for match in found:
                record, line = match["record"], match["line"]
                partner = db.execute("SELECT partner FROM pairs WHERE line=?", (line,)).fetchone()
                first = min(line, partner[0]) if partner else line
                if first in seen:
                    continue
                seen.add(first)
                source = f"knowledge.jsonl#{line}"
                desc, fix = record["cve_desc"] or "", record["commit_message"] or ""
                cases.append(
                    HistoricalCase(
                        case_id=f"history-{line}",
                        source=source,
                        content="\n".join(
                            filter(None, [record["project"], record["cve"], desc, fix])
                        ),
                        trigger_conditions=excerpt(
                            desc, r"\b(?:if|when|without|before)\b", source + ":cve_desc"
                        )
                        if partner
                        else [],
                        safety_conditions=excerpt(
                            fix,
                            r"\b(?:check|validate|reject|prevent|ensure|limit|bounds)\b",
                            source + ":commit_message",
                        )
                        if partner
                        else [],
                    )
                )
                if len(cases) == limit:
                    break
        return cases

    async def search_cases(self, query: str, limit: int = 5) -> list[HistoricalCase]:
        if not 1 <= limit <= 10:
            raise ValueError("limit must be between 1 and 10")
        try:
            return await asyncio.to_thread(self._lookup, query, limit)
        except sqlite3.Error as exc:
            raise IntegrationError(
                "history_read_failed", "Unable to read the historical index."
            ) from exc
