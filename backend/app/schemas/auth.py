from datetime import date
from typing import Literal, Optional
from pydantic import BaseModel, EmailStr, Field, field_validator


class StudentRegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    first_name: str = Field(..., min_length=1, max_length=80)
    middle_name: Optional[str] = Field(default="", max_length=80)
    last_name: str = Field(..., min_length=1, max_length=80)
    college_id: str = Field(..., min_length=4, max_length=32)
    gender: Literal["Male", "Female", "Other"]
    date_of_birth: str
    contact_number: str = Field(..., pattern=r"^\d{10}$")
    class_id: int = Field(..., gt=0)
    year_of_study: Optional[int] = Field(default=1, ge=1, le=6)
    family_annual_income: Optional[float] = Field(default=0.0, ge=0.0)
    distance_from_college: Optional[float] = Field(default=0.0, ge=0.0)
    bpl_status: bool = False
    pwd_status: bool = False
    sc_st_status: bool = False
    department: Optional[str] = Field(default=None, max_length=100)

    @field_validator("college_id")
    @classmethod
    def normalize_college_id(cls, v: str) -> str:
        cleaned = v.strip().upper()
        if not cleaned:
            raise ValueError("College ID is required")
        return cleaned

    @field_validator("first_name", "last_name")
    @classmethod
    def strip_names(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Name cannot be blank")
        return cleaned

    @field_validator("date_of_birth")
    @classmethod
    def validate_dob(cls, v: str) -> str:
        try:
            dob = date.fromisoformat(v)
        except ValueError as exc:
            raise ValueError("date_of_birth must be an ISO date (YYYY-MM-DD)") from exc
        if dob >= date.today():
            raise ValueError("date_of_birth must be in the past")
        return v


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1, max_length=128)


class ForgotPasswordRequest(BaseModel):
    email: EmailStr
