from typing import Literal, Optional
from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator


def _validate_phone(v: Optional[str]) -> Optional[str]:
    if v is None:
        return None
    cleaned = v.strip()
    if not cleaned:
        return None
    if not cleaned.isdigit() or len(cleaned) != 10:
        raise ValueError("Contact number must be exactly 10 digits")
    return cleaned


class CreateAdvisorRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    department: str = Field(..., min_length=2, max_length=100)
    email: EmailStr
    contact_no: Optional[str] = None
    temp_password: str = Field(default="TempPass@1234", min_length=8, max_length=128)

    @field_validator("name", "department")
    @classmethod
    def strip_text(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank")
        return cleaned

    @field_validator("contact_no")
    @classmethod
    def check_phone(cls, v: Optional[str]) -> Optional[str]:
        return _validate_phone(v)


class UpdateAdvisorRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    department: Optional[str] = Field(default=None, min_length=2, max_length=100)
    contact_no: Optional[str] = None

    @field_validator("contact_no")
    @classmethod
    def check_phone(cls, v: Optional[str]) -> Optional[str]:
        return _validate_phone(v)


class CreateClassRequest(BaseModel):
    degree_program: str = Field(..., min_length=2, max_length=40)
    department: str = Field(..., min_length=2, max_length=100)
    year: int = Field(..., ge=1, le=6)
    division: Optional[str] = Field(default=None, max_length=10)
    advisor_id: int = Field(..., gt=0)
    academic_year: str = Field(..., min_length=4, max_length=20)

    @model_validator(mode="after")
    def enforce_cs_only_division(self):
        if self.department.strip() == "Computer Science":
            div = (self.division or "").strip().upper()
            if div not in ("A", "B"):
                raise ValueError("Computer Science classes must specify Batch A or B.")
            self.division = div
        else:
            self.division = None
        return self


class UpdateClassRequest(BaseModel):
    degree_program: Optional[str] = Field(default=None, min_length=2, max_length=40)
    department: Optional[str] = Field(default=None, min_length=2, max_length=100)
    year: Optional[int] = Field(default=None, ge=1, le=6)
    division: Optional[str] = Field(default=None, max_length=10)
    advisor_id: Optional[int] = Field(default=None, gt=0)
    academic_year: Optional[str] = Field(default=None, min_length=4, max_length=20)


class CreateHostelRequest(BaseModel):
    hostel_name: str = Field(..., min_length=2, max_length=120)
    hostel_type: Literal["LH", "MH"]
    total_capacity: int = Field(..., ge=1, le=5000)
    reserved_seats: Optional[int] = Field(default=None, ge=0, le=5000)


class UpdateHostelRequest(BaseModel):
    total_capacity: Optional[int] = Field(default=None, ge=1, le=5000)
    reserved_seats: Optional[int] = Field(default=None, ge=0, le=5000)
    hostel_name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    hostel_type: Optional[Literal["LH", "MH"]] = None


class AssignWardenRequest(BaseModel):
    warden_id: Optional[int] = Field(default=None, gt=0)


class CreateWardenRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    email: EmailStr
    contact_no: Optional[str] = None
    hostel_id: Optional[int] = Field(default=None, gt=0)
    temp_password: str = Field(default="TempPass@1234", min_length=8, max_length=128)

    @field_validator("contact_no")
    @classmethod
    def check_phone(cls, v: Optional[str]) -> Optional[str]:
        return _validate_phone(v)


class UpdateWardenRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    contact_no: Optional[str] = None
    hostel_id: Optional[int] = Field(default=None, gt=0)

    @field_validator("contact_no")
    @classmethod
    def check_phone(cls, v: Optional[str]) -> Optional[str]:
        return _validate_phone(v)
