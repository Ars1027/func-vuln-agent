"""Convert explicitly designated course history; never infer conditions from labels."""

import hashlib
import json
import os
import re
import shutil
import tempfile
from collections import Counter
from pathlib import Path

from app.rag.store import build_index, validate_cases
from app.schemas.models import HistoricalCase, HistoricalCondition
from app.schemas.ports import IntegrationError


def fingerprint(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def read_rows(path: Path) -> list[tuple[int, dict]]:
    rows = []
    for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip():
            continue
        value = json.loads(line)
        if not isinstance(value, dict):
            raise ValueError(f"第 {number} 行须为 JSON 对象")
        rows.append((number, value))
    return rows


def present(value: object) -> bool:
    return value not in (None, "", "None", [])


def exclusion_keys(row: dict) -> set[str]:
    """Only identity metadata is used; evaluation descriptions never enter cases."""
    keys = set()
    if isinstance(row.get("func"), str) and row["func"].strip():
        keys.add("func:" + fingerprint("".join(row["func"].split())))
    commit = row.get("commit_id")
    if not present(commit):
        # Test files may provide only the fix URL. Match exact URL in that case.
        commit = None
    if commit:
        keys.add("commit:" + str(commit).lower())
    if present(row.get("commit_url")):
        url = str(row["commit_url"])
        keys.add("url:" + url.rstrip("/"))
        # Course URLs include both GitHub /commit/<sha> and gitweb h=<sha>.
        for sha in re.findall(r"(?<![a-fA-F0-9])[a-fA-F0-9]{40}(?![a-fA-F0-9])", url):
            keys.add("commit:" + sha.lower())
    return keys


def convert_row(row: dict, source: str) -> HistoricalCase:
    if type(row.get("target")) is not int or row["target"] not in (0, 1):
        raise ValueError("target 须为整数 0 或 1")
    if not isinstance(row.get("func"), str) or not row["func"].strip():
        raise ValueError("func 须为非空原始函数")
    for key in ("project", "commit_id", "commit_url", "cve", "cve_desc", "commit_message"):
        if present(row.get(key)) and not isinstance(row[key], str):
            raise ValueError(f"{key} 须为文本或空值")
    cwe = row.get("cwe")
    if present(cwe) and (
        not isinstance(cwe, list) or not all(isinstance(item, str) for item in cwe)
    ):
        raise ValueError("cwe 须为文本列表")
    # idx is not unique in the supplied corpus. Hash the complete original record.
    case_id = "course-" + fingerprint(row)
    parts = ["Course historical record"]
    for key in ("project", "cve", "cwe", "commit_id", "commit_url", "file_name"):
        if present(row.get(key)):
            parts.append(f"{key}: {row[key]}")
    parts.append("Historical version: " + ("vulnerable" if row["target"] else "fixed"))
    for key in ("cve_desc", "commit_message", "func"):
        if present(row.get(key)):
            parts.append(f"[{key}]\n{row[key]}")
    return HistoricalCase(case_id=case_id, source=source, content="\n\n".join(parts))


def add_annotations(case: HistoricalCase, row: dict, annotation: dict) -> None:
    if set(annotation) - {"case_id", "trigger_conditions", "safety_conditions"}:
        raise ValueError("标注包含未知字段")
    for name in ("trigger_conditions", "safety_conditions"):
        conditions = annotation.get(name, [])
        if not isinstance(conditions, list):
            raise ValueError("条件须为列表")
        for condition in conditions:
            if not isinstance(condition, dict) or set(condition) != {
                "statement",
                "field",
                "excerpt",
            }:
                raise ValueError("标注须包含 statement、field、excerpt")
            field = condition["field"]
            excerpt = condition["excerpt"]
            if field not in {"func", "cve_desc", "commit_message"}:
                raise ValueError("条件只能引用函数、漏洞描述或修复说明")
            if (
                not isinstance(excerpt, str)
                or not excerpt.strip()
                or not isinstance(row.get(field), str)
                or excerpt not in row[field]
            ):
                raise ValueError("条件引用必须逐字存在于指定原始字段")
            getattr(case, name).append(
                HistoricalCondition(
                    statement=condition["statement"], source=case.source, excerpt=excerpt
                )
            )


def prepare_history(
    source: str | Path,
    destination: str | Path,
    *,
    course_history: bool = False,
    exclude: str | Path | None = None,
    annotations: str | Path | None = None,
    limit: int | None = None,
) -> dict:
    """Publish cases/index/audit as one new directory after all validation succeeds.

    Each input record stays independent: adjacency or a shared commit is not proof
    of a function pair. Empty condition lists mean unannotated, never safe.
    """
    if not course_history:
        raise IntegrationError("rag_invalid_dataset", "须明确确认输入为课程历史训练集。")
    output = Path(destination)
    temporary = None
    try:
        if output.exists():
            raise ValueError("输出目录已存在，请指定新目录以保留旧版本")
        if limit is not None and (type(limit) is not int or limit < 1):
            raise ValueError("limit 须为正整数")
        path = Path(source)
        raw = path.read_bytes()
        data_version = hashlib.sha256(raw).hexdigest()
        blocked = set()
        if exclude:
            for _, row in read_rows(Path(exclude)):
                keys = exclusion_keys(row)
                if not keys:
                    raise ValueError("排除集记录缺少可用的函数或提交标识")
                blocked.update(keys)
        annotation_map = {}
        if annotations:
            for _, annotation in read_rows(Path(annotations)):
                key = annotation.get("case_id")
                if not isinstance(key, str) or key in annotation_map:
                    raise ValueError("标注 case_id 缺失或重复")
                annotation_map[key] = annotation
        counts = Counter()
        missing = Counter()
        seen = set()
        idxs = set()
        used_annotations = set()
        cases = []
        provenance = []
        for number, row in read_rows(path):
            counts["input_records"] += 1
            case = convert_row(row, f"course_history:{path.name}:sha256:{data_version}:L{number}")
            idx = fingerprint(row.get("idx"))
            if idx in idxs:
                counts["duplicate_idx"] += 1
            idxs.add(idx)
            for field in ("commit_message", "commit_url", "file_name"):
                if not present(row.get(field)):
                    missing[field] += 1
            if case.case_id in seen:
                counts["exact_duplicates"] += 1
                continue
            seen.add(case.case_id)
            if exclusion_keys(row) & blocked:
                counts["excluded_overlap"] += 1
                continue
            if limit is not None and len(cases) >= limit:
                counts["outside_limit"] += 1
                continue
            if case.case_id in annotation_map:
                add_annotations(case, row, annotation_map[case.case_id])
                used_annotations.add(case.case_id)
            cases.append(case)
            counts["vulnerable_records" if row["target"] else "fixed_records"] += 1
            if case.trigger_conditions or case.safety_conditions:
                counts["annotated_records"] += 1
            provenance.append({"case_id": case.case_id, "line": number, "idx": row.get("idx")})
        if set(annotation_map) - used_annotations:
            raise ValueError("存在未匹配标注，请检查数据版本、排除集与 limit")
        if not cases:
            raise ValueError("没有可入库的历史案例")
        validate_cases(cases)
        counts["output_records"] = len(cases)
        counts["unannotated_records"] = len(cases) - counts["annotated_records"]
        report = {
            "data_version": data_version,
            "source_file": path.name,
            "counts": dict(counts),
            "missing_fields": dict(missing),
            "exclusion_checked": exclude is not None,
            "exclusion_sha256": hashlib.sha256(Path(exclude).read_bytes()).hexdigest()
            if exclude
            else None,
            "pairing": "Independent records; no automatic pairing",
            "condition_policy": "Supplied annotations only; semantics require member review",
            "provenance": provenance,
        }
        output.parent.mkdir(parents=True, exist_ok=True)
        temporary = Path(tempfile.mkdtemp(prefix="rag-prepare-", dir=output.parent))
        prepared = temporary / "cases.jsonl"
        prepared.write_text(
            "\n".join(case.model_dump_json() for case in cases) + "\n", encoding="utf-8"
        )
        report["index_version"] = build_index(
            prepared,
            temporary / "index.json",
            dataset_kind="course_history",
            data_version=data_version,
        )
        (temporary / "audit.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        os.rename(temporary, output)
        temporary = None
        return report
    except (OSError, ValueError, TypeError, UnicodeError) as exc:
        raise IntegrationError("rag_prepare_failed", f"历史数据准备失败：{exc}") from exc
    finally:
        if temporary is not None:
            shutil.rmtree(temporary)
