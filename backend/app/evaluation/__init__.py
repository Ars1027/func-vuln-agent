"""Course result export."""

import json
from collections.abc import Sequence

from app.schemas.models import Idx, Report
from app.schemas.ports import IntegrationError


class CourseExporter:
    def export(self, input_ids: Sequence[Idx], reports: Sequence[Report]) -> str:
        if any(type(idx) not in (int, str) for idx in input_ids):
            raise IntegrationError("invalid_course_id", "Expected string or integer IDs.")
        by_id = {report.idx: report.prediction for report in reports}
        if len(by_id) != len(reports) or len(set(input_ids)) != len(input_ids):
            raise IntegrationError("duplicate_id", "Course result contains duplicate IDs.")
        if not input_ids or by_id.keys() != set(input_ids):
            raise IntegrationError("incomplete_result", "Report IDs must match all input IDs.")
        return "".join(
            json.dumps({"idx": idx, "prediction": by_id[idx]}) + "\n" for idx in input_ids
        )
