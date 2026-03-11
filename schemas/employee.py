from datetime import datetime
from typing import Optional

from pydantic import BaseModel, EmailStr, Field, constr, validator, root_validator


class BaseSchema(BaseModel):
    class Config:
        orm_mode = True
        anystr_strip_whitespace = True
        extra = "forbid"


EmpIDStr = constr(strip_whitespace=True, min_length=1)
NameStr = constr(regex=r"^[A-Za-z ]+$", min_length=1, max_length=100)
PhoneStr = constr(regex=r"^[0-9]{10}$")


class EmployeeBase(BaseSchema):
    emp_name: NameStr = Field(..., description="Employee name (alphabets only)")
    emp_mail: EmailStr
    emp_phoneno: PhoneStr
    department: constr(strip_whitespace=True, to_lower=True) = Field(
        ..., description="Department (python, full-stack, data_science)"
    )
    manager_id: int

    @validator("department")
    def validate_department(cls, v: str) -> str:
        allowed = {"python", "full-stack", "data_science"}
        if v not in allowed:
            raise ValueError(f"department must be one of {', '.join(sorted(allowed))}")
        return v


class EmployeeCreate(EmployeeBase):
    created_by: NameStr


class EmployeeUpdate(BaseSchema):
    emp_name: Optional[NameStr] = None
    emp_mail: Optional[EmailStr] = None
    emp_phoneno: Optional[PhoneStr] = None
    department: Optional[constr(strip_whitespace=True, to_lower=True)] = None
    manager_id: Optional[int] = None
    updated_by: Optional[NameStr] = None


class EmployeeOut(BaseSchema):
    emp_id: EmpIDStr
    emp_name: NameStr
    emp_mail: EmailStr
    emp_phoneno: PhoneStr
    department: str
    manager_id: int
    created_by: str
    created_at: datetime
    updated_by: Optional[str]
    updated_at: datetime


class ManagerBase(BaseSchema):
    manager_name: NameStr
    # Allow any non-empty department (lowercased), so admins can add
    # managers for new departments beyond the default three.
    department: constr(strip_whitespace=True, to_lower=True, min_length=1)


class ManagerCreate(ManagerBase):
    created_by: NameStr


class ManagerUpdate(BaseSchema):
    manager_name: Optional[NameStr] = None
    department: Optional[constr(strip_whitespace=True, to_lower=True)] = None
    updated_by: Optional[NameStr] = None


class ManagerOut(BaseSchema):
    manager_id: int
    manager_name: str
    department: str
    created_by: str
    created_at: datetime
    updated_by: Optional[str]
    updated_at: datetime

