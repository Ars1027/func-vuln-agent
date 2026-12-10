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
