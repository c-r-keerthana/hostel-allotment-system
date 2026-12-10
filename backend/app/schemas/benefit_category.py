from typing import Optional
from pydantic import BaseModel, Field


class BenefitCategoryCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=80)
    code: str = Field(..., min_length=1, max_length=20)
    is_active: bool = True
    requires_doc: bool = True


class BenefitCategoryUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=80)
    is_active: Optional[bool] = None
    requires_doc: Optional[bool] = None


class BenefitCategoryUpsert(BaseModel):
    id: Optional[int] = Field(default=None, gt=0)
    name: str = Field(..., min_length=2, max_length=80)
    code: Optional[str] = Field(default=None, max_length=20)
    is_active: bool = True
    requires_doc: bool = True
