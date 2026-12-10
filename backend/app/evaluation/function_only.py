"""Run the function-only control on a fixed course file, with resumable per-row reports."""

import argparse
import asyncio
import hashlib
import json
from pathlib import Path

from app.agent import AgentRunner
from app.evaluation import CourseExporter
from app.integrations import UnavailableAdapters
from app.main import configured_model, load_config
from app.schemas.models import DetectionInput, Measurement, Report

FIELDS = ("model_calls", "tool_calls", "input_tokens", "output_tokens", "elapsed_seconds")


def totals(measurements):
    result = {}
    for field in FIELDS:
        values = [entry.get(field) if entry is not None else None for entry in measurements]
        result[field] = sum(values) if all(value is not None for value in values) else None
    return result


async def run(source: Path, output: Path, concurrency: int):
    data = source.read_bytes()
    config = load_config().model_copy(update={"data_version": hashlib.sha256(data).hexdigest()})
    output.mkdir(parents=True, exist_ok=True)
    manifest = {"mode": "function_only", "config": config.model_dump()}
    metadata = output / "configuration.json"
    if metadata.exists() and json.loads(metadata.read_text(encoding="utf8")) != manifest:
        raise ValueError("Configuration changed; use a new output directory.")
    metadata.write_text(json.dumps(manifest, indent=2), encoding="utf8")
    rows = [json.loads(line) for line in data.split(b"\n") if line.strip()]
    ids = [r["idx"] for r in rows]
    if any(type(idx) is not int for idx in ids) or len(ids) != len(set(ids)):
        raise ValueError("Expected a unique integer idx for every sample.")
    runner = AgentRunner(UnavailableAdapters(), None, configured_model, config)
    semaphore = asyncio.Semaphore(concurrency)

    async def emit(event, payload):
        pass

    async def process(row):
        idx = row["idx"]
        path = output / f"{idx}.json"
        if path.exists():
            return
        async with semaphore:
            sample = DetectionInput(idx=idx, func=row["func"], snapshot_ref="text-only")
            try:
                report, measurement = await runner.run(sample, "function_only", emit)
            except Exception as exc:
                measurement = getattr(exc, "measurement", None)
                attempt = {
                    "idx": idx,
                    "error": getattr(exc, "code", type(exc).__name__),
                    "measurement": measurement.model_dump() if measurement else None,
                }
                with (output / "failed_attempts.jsonl").open("a", encoding="utf8") as stream:
                    stream.write(json.dumps(attempt) + "\n")
                raise
            record = {"report": report.model_dump(), "measurement": measurement.model_dump()}
            temporary = path.with_suffix(".tmp")
            temporary.write_text(json.dumps(record, ensure_ascii=False), encoding="utf8")
            temporary.replace(path)

    outcomes = await asyncio.gather(*(process(row) for row in rows), return_exceptions=True)
    failures = [
        {"idx": idx, "error": getattr(outcome, "code", type(outcome).__name__)}
        for idx, outcome in zip(ids, outcomes, strict=True)
        if isinstance(outcome, Exception)
    ]
    (output / "failures.json").write_text(json.dumps(failures), encoding="utf8")
    if failures:
        raise RuntimeError(f"{len(failures)} incomplete samples; rerun to retry")
    reports = []
    measurements = []
    for idx in ids:
        entry = json.loads((output / f"{idx}.json").read_text(encoding="utf8"))
        report = Report.model_validate(entry["report"])
        measurement = Measurement.model_validate(entry["measurement"])
        if report.idx != idx or measurement.idx != idx or measurement.config != config:
            raise ValueError(f"Checkpoint mismatch for sample {idx}")
        if measurement.mode != "function_only" or measurement.status != "completed":
            raise ValueError(f"Invalid checkpoint status for sample {idx}")
        reports.append(report)
        measurements.append(measurement)
    history = output / "failed_attempts.jsonl"
    failed = (
        [
            json.loads(line)["measurement"]
            for line in history.read_text(encoding="utf8").splitlines()
        ]
        if history.exists()
        else []
    )
    successful = [m.model_dump() for m in measurements]
    summary = {
        "successful": totals(successful),
        "failed": totals(failed),
        "all_attempts": totals(successful + failed),
        "failed_attempts": len(failed),
    }
    (output / "measurement_totals.json").write_text(json.dumps(summary, indent=2), encoding="utf8")
    result = output / "result.jsonl"
    temporary = result.with_suffix(".tmp")
    temporary.write_text(CourseExporter().export(ids, reports), encoding="utf8")
    temporary.replace(result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--concurrency", type=int, choices=range(1, 33), default=4)
    args = parser.parse_args()
    asyncio.run(run(args.source, args.output, args.concurrency))
