from datetime import datetime
from typing import Any, Dict
from pydantic import BaseModel, Field


class SystemConfigRequest(BaseModel):
    config_key: str = Field(..., min_length=2, max_length=64, pattern=r"^[a-z0-9_]+$")
    config_value: Any


class SystemConfigResponse(BaseModel):
    config_key: str
    config_value: Any
    updated_at: datetime


class AllConfigsResponse(BaseModel):
    configs: Dict[str, Any]
