from typing import Optional
from pydantic import BaseModel, Field, field_validator


class DocumentRef(BaseModel):
    path: str = Field(..., min_length=3, max_length=500)
    docType: str = Field(..., min_length=2, max_length=64)

    @field_validator("path")
    @classmethod
    def reject_traversal(cls, v: str) -> str:
        cleaned = v.strip()
        if ".." in cleaned or cleaned.startswith("/") or "\\" in cleaned:
            raise ValueError("Invalid document storage path")
        return cleaned


class ApplicationSubmitRequest(BaseModel):
    academic_year: str = Field(..., min_length=4, max_length=20)
    family_annual_income: float = Field(..., ge=0.0, le=100000000.0)
    distance_from_college: float = Field(..., ge=0.0, le=10000.0)
    bpl_status: bool = False
    pwd_status: bool = False
    sc_st_status: bool = False
    home_address: str = Field(..., min_length=5, max_length=500)
    guardian_name: str = Field(..., min_length=2, max_length=120)
    guardian_contact: str = Field(..., pattern=r"^\d{10}$")
    selected_category_ids: list[int] = Field(default_factory=list)
    documents: Optional[list[DocumentRef]] = None


class ApplicationResubmitRequest(BaseModel):
    academic_year: str = Field(..., min_length=4, max_length=20)
    family_annual_income: float = Field(..., ge=0.0, le=100000000.0)
    distance_from_college: float = Field(..., ge=0.0, le=10000.0)
    bpl_status: Optional[bool] = None
    pwd_status: Optional[bool] = None
    sc_st_status: Optional[bool] = None
    home_address: Optional[str] = Field(default=None, min_length=5, max_length=500)
    guardian_name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    guardian_contact: Optional[str] = Field(default=None, pattern=r"^\d{10}$")
    selected_category_ids: Optional[list[int]] = None
    documents: Optional[list[DocumentRef]] = None


class AdvisorActionRequest(BaseModel):
    remarks: Optional[str] = Field(default=None, max_length=1000)

    @field_validator("remarks")
    @classmethod
    def strip_remarks(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip()
        return cleaned or None
