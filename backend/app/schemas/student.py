from typing import Optional
from pydantic import BaseModel, Field, field_validator


class StudentProfileUpdate(BaseModel):
    contact_number: Optional[str] = None
    family_annual_income: Optional[float] = Field(default=None, ge=0.0, le=100000000.0)
    distance_from_college: Optional[float] = Field(default=None, ge=0.0, le=10000.0)
    bpl_status: Optional[bool] = None
    pwd_status: Optional[bool] = None
    sc_st_status: Optional[bool] = None

    @field_validator("contact_number")
    @classmethod
    def validate_contact(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip()
        if not cleaned.isdigit() or len(cleaned) != 10:
            raise ValueError("Contact number must be exactly 10 digits")
        return cleaned


class AcademicsUpdate(BaseModel):
    year_of_study: Optional[int] = Field(default=None, ge=1, le=6)
    cgpa: Optional[float] = Field(default=None, ge=0.0, le=10.0)
    semester: Optional[int] = Field(default=None, ge=1, le=12)
