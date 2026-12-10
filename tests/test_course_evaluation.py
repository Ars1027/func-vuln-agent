import json

import pytest
from app.evaluation import CourseExporter
from app.evaluation.__main__ import grade
from app.schemas.models import Report
from app.schemas.ports import IntegrationError


def test_export_restores_input_order():
    reports = [Report(idx=i, prediction=i, reason="fixture") for i in (0, 1)]
    output = CourseExporter().export([1, 0], reports)
    assert [json.loads(line) for line in output.splitlines()] == [
        {"idx": 1, "prediction": 1},
        {"idx": 0, "prediction": 0},
    ]


@pytest.mark.parametrize("ids", [[], [1], [0, 0], ["0"]])
def test_invalid_export(ids):
    with pytest.raises(IntegrationError):
        CourseExporter().export(ids, [Report(idx=0, prediction=0, reason="fixture")])


@pytest.mark.parametrize(
    "correct,reversed_pairs,expected",
    [(30, 15, "A"), (30, 16, "B"), (25, 0, "B"), (20, 0, "C"), (19, 100, "D")],
)
def test_grade(correct, reversed_pairs, expected):
    assert grade(correct, reversed_pairs) == expected


def test_export_preserves_string_and_integer_ids():
    reports = [Report(idx=idx, prediction=0, reason="fixture") for idx in (1, "1")]
    output = CourseExporter().export(["1", 1], reports)
    assert [json.loads(line)["idx"] for line in output.splitlines()] == ["1", 1]


async def test_retry_keeps_failed_attempt_usage(tmp_path, monkeypatch):
    from app.evaluation import function_only
    from app.schemas.models import Measurement
    from app.schemas.ports import AnalysisError

    source = tmp_path / "input.jsonl"
    source.write_text(json.dumps({"idx": 1, "func": "int f() {return 0;}"}) + "\n")
    out = tmp_path / "results"
    attempts = []

    async def scripted(self, sample, mode, emit):
        attempts.append(sample.idx)
        first = len(attempts) == 1
        m = Measurement(
            idx=sample.idx,
            config=self.config,
            mode=mode,
            model_calls=2 if first else 1,
            status="failed" if first else "completed",
        )
        if first:
            raise AnalysisError("fixture", "unavailable", m)
        return Report(idx=sample.idx, prediction=0, reason="fixture"), m

    monkeypatch.setattr(function_only.AgentRunner, "run", scripted)
    with pytest.raises(RuntimeError, match="retry"):
        await function_only.run(source, out, 1)
    await function_only.run(source, out, 1)
    await function_only.run(source, out, 1)
    summary = json.loads((out / "measurement_totals.json").read_text())
    assert summary["failed_attempts"] == 1
    assert summary["successful"]["model_calls"] == 1
    assert summary["all_attempts"]["model_calls"] == 3
    assert summary["all_attempts"]["input_tokens"] is None
