from datetime import datetime
from sqlalchemy import (
    Column,
    String,
    Integer,
    DateTime,
    ForeignKey,
    Enum,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from database import Base


class DepartmentEnum(str):
    PYTHON = "python"
    FULL_STACK = "full-stack"
    DATA_SCIENCE = "data_science"


class Manager(Base):
    __tablename__ = "managers"

    manager_id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    manager_name = Column(String(100), nullable=False)
    department = Column(String(50), nullable=False)
    created_by = Column(String(100), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_by = Column(String(100), nullable=True)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    employees = relationship("Employee", back_populates="manager")

    __table_args__ = (
        UniqueConstraint("department", name="uq_manager_department"),
    )


class Employee(Base):
    __tablename__ = "employees"

    # Business requirement: emp_id as string primary key starting from "100"
    emp_id = Column(String(20), primary_key=True, index=True)
    emp_name = Column(String(100), nullable=False)
    emp_mail = Column(String(255), nullable=False, unique=True, index=True)
    emp_phoneno = Column(Integer, nullable=False, unique=True)
    department = Column(String(50), nullable=False)

    manager_id = Column(Integer, ForeignKey("managers.manager_id"), nullable=False)

    created_by = Column(String(100), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_by = Column(String(100), nullable=True)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    manager = relationship("Manager", back_populates="employees")
    leave_requests = relationship("LeaveRequest", back_populates="employee")
    leave_balance = relationship(
        "LeaveBalance", uselist=False, back_populates="employee"
    )

