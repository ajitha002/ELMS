from datetime import date, datetime
from typing import Optional

from pydantic import Field, constr, root_validator

from .employee import BaseSchema, EmpIDStr, NameStr


class LeaveTypeBase(BaseSchema):
    leave_type: constr(strip_whitespace=True, to_lower=True, min_length=1)
    max_days: int = Field(..., gt=0)


class LeaveTypeCreate(LeaveTypeBase):
    # created_by is derived from role (e.g. admin), not provided by client
    pass


class LeaveTypeUpdate(BaseSchema):
    leave_type: Optional[constr(strip_whitespace=True, to_lower=True, min_length=1)]
    max_days: Optional[int] = Field(None, gt=0)
    updated_by: Optional[NameStr] = None


class LeaveTypeOut(BaseSchema):
    leave_type_id: int
    leave_type: str
    max_days: int
    created_by: str
    created_at: datetime
    updated_by: Optional[str]
    updated_at: datetime


class LeaveRequestBase(BaseSchema):
    emp_id: EmpIDStr
    leave_type_id: int
    no_of_days: int = Field(..., gt=0)
    start_date: date
    end_date: Optional[date] = None
    reason: constr(strip_whitespace=True, min_length=1)

    @root_validator
    def validate_dates_and_duration(cls, values):
        no_of_days = values.get("no_of_days")
        start_date = values.get("start_date")
        end_date = values.get("end_date")

        if no_of_days is None or start_date is None:
            return values

        if no_of_days == 1:
            # if duration 1, use only start_date
            values["end_date"] = start_date
        else:
            if end_date is None:
                raise ValueError(
                    "end_date is required when no_of_days is greater than 1"
                )
            if end_date < start_date:
                raise ValueError("end_date cannot be before start_date")

        return values


class LeaveRequestCreate(LeaveRequestBase):
    # created_by is derived from employee name, not provided by client
    pass


class LeaveRequestUpdate(BaseSchema):
    leave_type_id: Optional[int] = None
    no_of_days: Optional[int] = Field(None, gt=0)
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    reason: Optional[constr(strip_whitespace=True, min_length=1)] = None
    status: Optional[constr(strip_whitespace=True, to_upper=True)] = None
    approved_by: Optional[NameStr] = None
    updated_by: Optional[NameStr] = None


class LeaveRequestOut(BaseSchema):
    leave_id: int
    emp_id: EmpIDStr
    leave_type_id: int
    approved_by: Optional[str]
    no_of_days: int
    start_date: date
    end_date: date
    status: str
    reason: str
    created_by: str
    created_at: datetime
    updated_by: Optional[str]
    updated_at: datetime


class LeaveBalanceCreate(BaseSchema):
    emp_id: EmpIDStr
    sickleave_bal: int = Field(default=3, ge=0)
    casualleave_bal: int = Field(default=4, ge=0)
    # created_by is set internally, not by client
    pass


class LeaveBalanceUpdate(BaseSchema):
    sickleave_bal: Optional[int] = Field(None, ge=0)
    casualleave_bal: Optional[int] = Field(None, ge=0)
    updated_by: Optional[NameStr] = None


class LeaveBalanceOut(BaseSchema):
    id: int
    emp_id: EmpIDStr
    sickleave_bal: int
    casualleave_bal: int
    created_by: str
    created_at: datetime
    updated_by: Optional[str]
    updated_at: datetime

