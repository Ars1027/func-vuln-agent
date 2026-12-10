"""Shared evidence validation for model proposals and reviewed annotations."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class EvidenceCondition(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    statement: str = Field(min_length=1, max_length=2000)
    field: Literal["func", "cve_desc", "commit_message"]
    excerpt: str = Field(min_length=1, max_length=12000)

    @field_validator("statement", "excerpt")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("blank condition")
        return value


def validate_annotations(material, trigger_conditions, safety_conditions):
    groups, seen = [], set()
    for name, values in (
        ("trigger_conditions", trigger_conditions),
        ("safety_conditions", safety_conditions),
    ):
        if not isinstance(values, list) or len(values) > 6:
            raise ValueError("每类条件须为最多 6 条的列表")
        conditions = []
        for value in values:
            condition = EvidenceCondition.model_validate(value)
            if name == "safety_conditions" and condition.field == "cve_desc":
                raise ValueError("安全条件只能引用函数或修复说明")
            original = material.get(condition.field)
            if not isinstance(original, str) or condition.excerpt not in original:
                raise ValueError("条件引用必须逐字存在于指定原始字段")
            identity = condition.model_dump_json()
            if identity in seen:
                raise ValueError("duplicate condition")
            seen.add(identity)
            conditions.append(condition)
        groups.append(conditions)
    return groups
