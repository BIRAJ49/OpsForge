from datetime import datetime

from pydantic import BaseModel

from app.schemas.request_input import Address, RequestInput, Secret, ShortText


class IntegrationConnect(RequestInput):
    token: Secret | None = None
    server: Address | None = None
    username: ShortText | None = None
    password: Secret | None = None
    kubeconfig_path: Address | None = None


class IntegrationOut(BaseModel):
    id: int
    provider: str
    scope: str
    owner_id: int | None
    status: str
    config: dict | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
