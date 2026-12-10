"""Build and query a local catalog of the course historical records."""

import argparse
import hashlib
import json
import os
import re
import sqlite3
import tempfile
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path


def build(source: Path, destination: Path) -> dict:
    if source.resolve() == destination.resolve():
        raise ValueError("Source and index must have different paths")
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, filename = tempfile.mkstemp(dir=destination.parent, suffix=".sqlite3")
    os.close(fd)
    staging = Path(filename)
    digest = hashlib.sha256()
    ids = Counter()
    candidates = defaultdict(list)
    try:
        with closing(sqlite3.connect(staging)) as db, db, source.open("rb") as stream:
            db.execute("CREATE TABLE records(line INTEGER PRIMARY KEY, raw TEXT, revision TEXT)")
            db.execute("CREATE VIRTUAL TABLE descriptions USING fts5(project, cve, cwe, text)")
            for line, data in enumerate(stream, 1):
                digest.update(data)
                if not data.strip():
                    continue
                record = json.loads(data)
                for key in (
                    "idx",
                    "target",
                    "func",
                    "project",
                    "commit_id",
                    "commit_url",
                    "commit_message",
                    "cwe",
                    "cve",
                    "cve_desc",
                ):
                    if key not in record:
                        raise ValueError(f"Line {line}: missing historical field {key}")
                ids[record["idx"]] += 1
                # Use an exact normalized declaration; ambiguous and changed signatures
                # remain single records. Two adjacent lines alone do not establish a pair.
                declaration, brace, _ = record["func"].partition("{")
                signature = " ".join(declaration.split())
                if brace and "(" in signature and record["commit_id"] and record["cve"]:
                    key = (
                        record["project"],
                        record["commit_id"],
                        record.get("file_name"),
                        record["cve"],
                        signature,
                    )
                    candidates[key].append((line, record["target"]))
                db.execute(
                    "INSERT INTO records VALUES (?, ?, ?)",
                    (line, data.decode("utf-8-sig").strip(), record["commit_id"]),
                )
                db.execute(
                    "INSERT INTO descriptions(rowid,project,cve,cwe,text) VALUES (?,?,?,?,?)",
                    (
                        line,
                        record["project"],
                        record["cve"],
                        json.dumps(record["cwe"]),
                        " ".join(filter(None, [record["cve_desc"], record["commit_message"]])),
                    ),
                )
            if not ids:
                raise ValueError("Empty historical dataset")
            stats = {"sha256": digest.hexdigest(), "records": ids.total(), "unique_idx": len(ids)}
            db.execute("CREATE TABLE pairs(line INTEGER PRIMARY KEY, partner INTEGER NOT NULL)")
            for group in candidates.values():
                if len(group) == 2 and {target for _, target in group} == {0, 1}:
                    (a, _), (b, _) = group
                    db.executemany("INSERT INTO pairs VALUES (?,?)", [(a, b), (b, a)])
            stats["confirmed_pairs"] = db.execute("SELECT COUNT(*) FROM pairs").fetchone()[0] // 2
            db.execute("CREATE TABLE metadata(value TEXT)")
            db.execute("INSERT INTO metadata VALUES (?)", (json.dumps(stats),))
        os.replace(staging, destination)
        return stats
    finally:
        staging.unlink(missing_ok=True)


def search(index: Path, query: str, limit: int, exclude_commit: str | None = None) -> list:
    terms = list(dict.fromkeys(re.findall(r"\w+", query)))[:32]
    if not terms or limit <= 0:
        return []
    expression = " OR ".join(f'"{term}"' for term in terms)
    with closing(sqlite3.connect(index.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute(
            """SELECT line, raw FROM descriptions JOIN records ON line=descriptions.rowid
               WHERE descriptions MATCH ?
                 AND (? IS NULL OR substr(lower(revision), 1, length(?)) != ?)
               ORDER BY rank, line LIMIT ?""",
            (expression, exclude_commit, exclude_commit, exclude_commit, limit),
        )
        return [{"line": line, "record": json.loads(raw)} for line, raw in rows]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    builder = commands.add_parser("build")
    builder.add_argument("source", type=Path)
    builder.add_argument("index", type=Path)
    lookup = commands.add_parser("search")
    lookup.add_argument("index", type=Path)
    lookup.add_argument("query")
    lookup.add_argument("--exclude-commit")
    lookup.add_argument("--limit", type=int, default=5)
    args = parser.parse_args()
    if args.command == "build":
        output = build(args.source, args.index)
    else:
        output = search(args.index, args.query, args.limit, args.exclude_commit)
    print(json.dumps(output, ensure_ascii=False))


if __name__ == "__main__":
    main()
