from datetime import datetime
from sqlalchemy import (
    Column,
    String,
    Integer,
    Date,
    DateTime,
    ForeignKey,
    Enum,
)
from sqlalchemy.orm import relationship

from database import Base


class LeaveStatusEnum(str):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


class LeaveType(Base):
    __tablename__ = "leave_types"

    leave_type_id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    leave_type = Column(String(50), nullable=False, unique=True)
    max_days = Column(Integer, nullable=False)
    created_by = Column(String(100), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_by = Column(String(100), nullable=True)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    leave_requests = relationship("LeaveRequest", back_populates="leave_type_rel")


class LeaveRequest(Base):
    __tablename__ = "leave_requests"

    leave_id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    emp_id = Column(String(20), ForeignKey("employees.emp_id"), nullable=False)
    leave_type_id = Column(
        Integer, ForeignKey("leave_types.leave_type_id"), nullable=False
    )
    approved_by = Column(String(100), nullable=True)
    no_of_days = Column(Integer, nullable=False)
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    status = Column(String(20), default=LeaveStatusEnum.PENDING, nullable=False)
    reason = Column(String(500), nullable=False)

    created_by = Column(String(100), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_by = Column(String(100), nullable=True)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    employee = relationship("Employee", back_populates="leave_requests")
    leave_type_rel = relationship("LeaveType", back_populates="leave_requests")


class LeaveBalance(Base):
    __tablename__ = "leave_balances"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    emp_id = Column(String(20), ForeignKey("employees.emp_id"), unique=True)
    sickleave_bal = Column(Integer, nullable=False, default=3)
    casualleave_bal = Column(Integer, nullable=False, default=4)

    created_by = Column(String(100), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_by = Column(String(100), nullable=True)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    employee = relationship("Employee", back_populates="leave_balance")

