from datetime import datetime

from pydantic import BaseModel

from app.schemas.request_input import FilePaths, RequestInput


class GeneratedFileOut(BaseModel):
    id: int
    project_id: int
    file_name: str
    file_path: str
    file_type: str
    content: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class GenerateFilesRequest(RequestInput):
    selected_file_paths: FilePaths | None = None


class GeneratedFileOptionOut(BaseModel):
    file_name: str
    file_path: str
    file_type: str
