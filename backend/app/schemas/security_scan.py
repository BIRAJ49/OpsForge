from datetime import datetime

from pydantic import BaseModel, field_validator

from app.utils.scan_report import public_scan_report


class SecurityScanOut(BaseModel):
    id: int
    project_id: int
    scan_type: str
    status: str
    critical_count: int
    high_count: int
    medium_count: int
    low_count: int
    result_json: dict | None
    created_at: datetime

    @field_validator("result_json")
    @classmethod
    def public_result(cls, value: dict | None) -> dict | None:
        if value is None:
            return None
        return public_scan_report(value)

    model_config = {"from_attributes": True}


class SecurityScanSummary(SecurityScanOut):
    """A list item: findings are left out, because an image can have thousands."""

    @field_validator("result_json")
    @classmethod
    def public_result(cls, value: dict | None) -> dict | None:
        return value and public_scan_report({**value, "Results": []})
