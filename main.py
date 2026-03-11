from datetime import datetime
from typing import List, Optional

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
import logging
from sqlalchemy.orm import Session
from sqlalchemy import func, cast, Integer
from sqlalchemy.exc import IntegrityError

from database import Base, engine, get_db
from models import Employee, Manager, LeaveType, LeaveRequest, LeaveBalance
from schemas import (
    EmployeeCreate,
    EmployeeUpdate,
    EmployeeOut,
    ManagerCreate,
    ManagerUpdate,
    ManagerOut,
    LeaveTypeCreate,
    LeaveTypeUpdate,
    LeaveTypeOut,
    LeaveRequestCreate,
    LeaveRequestUpdate,
    LeaveRequestOut,
    LeaveBalanceCreate,
    LeaveBalanceUpdate,
    LeaveBalanceOut,
)
from utils import api_response, detect_no_changes
from logging_config import setup_logging

logger = logging.getLogger(__name__)


tags_metadata = [
    {
        "name": "Admin",
        "description": "Admin operations: manage employees and leave types, view managers.",
    },
    {
        "name": "Employee",
        "description": "Employee operations: apply for leave, view status/history, manage own leave requests and balances.",
    },
    {
        "name": "Managers",
        "description": "Manager operations: view pending leave requests, approve/reject, and view managed employees.",
    },
]


app = FastAPI(
    title="Employee Leave Management System",
    openapi_tags=tags_metadata,
)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    errors = exc.errors()
    messages = []
    for err in errors:
        loc = " -> ".join(str(l) for l in err.get("loc", []))
        msg = err.get("msg", "")
        messages.append(f"{loc}: {msg}")
    body, _status = api_response(False, "; ".join(messages), data=None)
    logger.warning(f"Validation error on {request.method} {request.url.path} - {body['message']}")
    return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content=body)


@app.exception_handler(ValidationError)
async def pydantic_validation_exception_handler(
    request: Request, exc: ValidationError
):
    errors = exc.errors()
    messages = []
    for err in errors:
        loc = " -> ".join(str(l) for l in err.get("loc", []))
        msg = err.get("msg", "")
        messages.append(f"{loc}: {msg}")
    body, _status = api_response(False, "; ".join(messages), data=None)
    logger.warning(f"Pydantic validation error on {request.method} {request.url.path} - {body['message']}")
    return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content=body)


@app.on_event("startup")
def on_startup():
    setup_logging()
    logger.info("Application startup: initializing database and seeding defaults")
    # Ensure tables exist (for dev/demo; in production prefer Alembic migrations)
    Base.metadata.create_all(bind=engine)

    db = next(get_db())
    try:
        # Seed default managers per department if not present
        departments = ["python", "full-stack", "data_science"]
        for dept in departments:
            manager = (
                db.query(Manager).filter(Manager.department == dept).one_or_none()
            )
            if not manager:
                manager = Manager(
                    manager_name=f"Default {dept.capitalize()} Manager",
                    department=dept,
                    created_by="system",
                )
                db.add(manager)

        # Seed default leave types
        default_leave_types = {
            "sick": 3,
            "casual": 4,
        }
        for name, days in default_leave_types.items():
            lt = db.query(LeaveType).filter(LeaveType.leave_type == name).one_or_none()
            if not lt:
                lt = LeaveType(
                    leave_type=name,
                    max_days=days,
                    created_by="system",
                )
                db.add(lt)

        db.commit()
        logger.info("Default managers and leave types ensured")
    finally:
        db.close()


def get_next_emp_id(db: Session) -> str:
    """
    Business rule: emp_id is a string but auto-increments numerically starting from "100".
    """
    max_numeric = (
        db.query(func.max(cast(Employee.emp_id, Integer)))
        .filter(Employee.emp_id.isnot(None))
        .scalar()
    )
    if max_numeric is None or max_numeric < 100:
        return "100"
    return str(max_numeric + 1)


def ensure_role(role: str, required: str):
    if role != required:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=api_response(
                False, f"{required} role required for this action"
            )[0],
        )


def validate_put_required_fields(
    request: Request, payload, required_fields: List[str], entity_name: str
) -> None:
    """
    For PUT requests, ensure all required_fields are present in the payload.
    Uses payload.__fields_set__ to know which fields were actually provided
    by the client so that missing fields can be reported clearly.
    """
    if request.method != "PUT":
        return

    provided = getattr(payload, "__fields_set__", set())
    missing = [field for field in required_fields if field not in provided]
    if missing:
        body, code = api_response(
            False,
            f"Missing required fields for PUT on {entity_name}: {', '.join(missing)}",
        )
        raise HTTPException(status_code=code, detail=body)


def to_dict_employee(emp: Employee) -> dict:
    return {
        "emp_id": emp.emp_id,
        "emp_name": emp.emp_name,
        "emp_mail": emp.emp_mail,
        "emp_phoneno": emp.emp_phoneno,
        "department": emp.department,
        "manager_id": emp.manager_id,
    }


def to_dict_leave_request(lr: LeaveRequest) -> dict:
    return {
        "leave_type_id": lr.leave_type_id,
        "no_of_days": lr.no_of_days,
        "start_date": lr.start_date,
        "end_date": lr.end_date,
        "reason": lr.reason,
        "status": lr.status,
        "approved_by": lr.approved_by,
    }


# ----------------- EMPLOYEE (Admin-controlled CRUD) -----------------


@app.post(
    "/admin/employees",
    response_model=dict,
    status_code=status.HTTP_201_CREATED,
    tags=["Admin"],
    summary="Create employee",
)
def create_employee(
    payload: EmployeeCreate,
    db: Session = Depends(get_db),
    x_role: str = "admin",
):
    ensure_role(x_role, "admin")

    # Unique constraints
    if (
        db.query(Employee)
        .filter(
            (Employee.emp_mail == payload.emp_mail)
            | (Employee.emp_phoneno == payload.emp_phoneno)
        )
        .first()
    ):
        body, code = api_response(
            False,
            "Employee with given email or phone already exists",
        )
        raise HTTPException(status_code=code, detail=body)

    # Ensure manager exists and belongs to the same department
    manager = (
        db.query(Manager).filter(Manager.manager_id == payload.manager_id).first()
    )
    if not manager:
        body, code = api_response(False, "manager_id does not exist")
        raise HTTPException(status_code=code, detail=body)

    if manager.department.lower() != payload.department.lower():
        body, code = api_response(
            False,
            f"Manager id {payload.manager_id} belongs to department '{manager.department}' "
            f"and cannot be assigned to employee department '{payload.department}'",
        )
        raise HTTPException(status_code=code, detail=body)

    # created_by derived from module / role (admin)
    creator = "admin"

    new_emp = Employee(
        emp_id=get_next_emp_id(db),
        emp_name=payload.emp_name,
        emp_mail=str(payload.emp_mail),
        emp_phoneno=payload.emp_phoneno,
        department=payload.department,
        manager_id=payload.manager_id,
        created_by=creator,
    )
    db.add(new_emp)

    # Default leave balance for employee
    balance = LeaveBalance(
        emp_id=new_emp.emp_id,
        sickleave_bal=3,
        casualleave_bal=4,
        created_by=creator,
    )
    db.add(balance)
    db.commit()
    db.refresh(new_emp)
    db.refresh(balance)

    data = EmployeeOut.from_orm(new_emp).dict()
    body, code = api_response(True, "Employee created successfully", data=data)
    return JSONResponse(status_code=code, content=body)


@app.get(
    "/admin/employees",
    response_model=dict,
    tags=["Admin"],
    summary="Get employees (all / by filters)",
)
def list_employees(
    emp_id: Optional[str] = None,
    name: Optional[str] = None,
    department: Optional[str] = None,
    manager_id: Optional[int] = None,
    db: Session = Depends(get_db),
    x_role: str = "admin",
):
    ensure_role(x_role, "admin")

    q = db.query(Employee)
    if emp_id:
        q = q.filter(Employee.emp_id == emp_id)
    if name:
        q = q.filter(Employee.emp_name.ilike(f"%{name}%"))
    if department:
        q = q.filter(Employee.department == department.lower())
    if manager_id:
        q = q.filter(Employee.manager_id == manager_id)

    employees = q.all()
    data = [EmployeeOut.from_orm(emp).dict() for emp in employees]
    body, code = api_response(True, "Employees fetched", data=data)
    return JSONResponse(status_code=code, content=body)


@app.get(
    "/admin/employees/{emp_id}",
    response_model=dict,
    tags=["Admin"],
    summary="Get employee by emp_id",
)
def get_employee(
    emp_id: str,
    db: Session = Depends(get_db),
    x_role: str = "admin",
):
    ensure_role(x_role, "admin")
    emp = db.query(Employee).filter(Employee.emp_id == emp_id).first()
    if not emp:
        body, code = api_response(False, "Employee not found")
        raise HTTPException(status_code=code, detail=body)
    data = EmployeeOut.from_orm(emp).dict()
    body, code = api_response(True, "Employee fetched", data=data)
    return JSONResponse(status_code=code, content=body)


@app.put(
    "/admin/employees/{emp_id}",
    response_model=dict,
    tags=["Admin"],
    summary="Update employee (replace fields)",
)
@app.patch(
    "/admin/employees/{emp_id}",
    response_model=dict,
    tags=["Admin"],
    summary="Update employee (partial)",
)
def update_employee(
    emp_id: str,
    payload: EmployeeUpdate,
    request: Request,
    db: Session = Depends(get_db),
    x_role: str = "admin",
):
    ensure_role(x_role, "admin")
    # For PUT, require all core fields to be present
    validate_put_required_fields(
        request,
        payload,
        ["emp_name", "emp_mail", "emp_phoneno", "department", "manager_id"],
        "Employee",
    )
    emp = db.query(Employee).filter(Employee.emp_id == emp_id).first()
    if not emp:
        body, code = api_response(False, "Employee not found")
        raise HTTPException(status_code=code, detail=body)

    original = to_dict_employee(emp)
    update_data = payload.dict(exclude_unset=True)

    if not update_data:
        body, code = api_response(
            False, "You are updating without modifying any values"
        )
        raise HTTPException(status_code=code, detail=body)

    if detect_no_changes(update_data, original, list(update_data.keys())):
        body, code = api_response(
            False, "You are updating without modifying any values"
        )
        raise HTTPException(status_code=code, detail=body)

    # If manager_id or department is being changed, ensure they are consistent
    new_department = update_data.get("department", emp.department)
    new_manager_id = update_data.get("manager_id", emp.manager_id)
    if "department" in update_data or "manager_id" in update_data:
        manager = (
            db.query(Manager).filter(Manager.manager_id == new_manager_id).first()
        )
        if not manager:
            body, code = api_response(False, "manager_id does not exist")
            raise HTTPException(status_code=code, detail=body)
        if manager.department.lower() != str(new_department).lower():
            body, code = api_response(
                False,
                f"Manager id {new_manager_id} belongs to department '{manager.department}' "
                f"and cannot be assigned to employee department '{new_department}'",
            )
            raise HTTPException(status_code=code, detail=body)

    # Before applying, ensure uniqueness constraints are not violated
    if "emp_mail" in update_data:
        # check another employee doesn't already have this email
        conflict = (
            db.query(Employee)
            .filter(
                Employee.emp_mail == update_data["emp_mail"],
                Employee.emp_id != emp_id,
            )
            .first()
        )
        if conflict:
            body, code = api_response(
                False,
                "Another employee with the given email already exists",
            )
            raise HTTPException(status_code=code, detail=body)
    if "emp_phoneno" in update_data:
        conflict = (
            db.query(Employee)
            .filter(
                Employee.emp_phoneno == update_data["emp_phoneno"],
                Employee.emp_id != emp_id,
            )
            .first()
        )
        if conflict:
            body, code = api_response(
                False,
                "Another employee with the given phone number already exists",
            )
            raise HTTPException(status_code=code, detail=body)

    for field, value in update_data.items():
        setattr(emp, field, value)
    # updated_by derived from current employee name (after update)
    emp.updated_by = emp.emp_name
    emp.updated_at = datetime.utcnow()
    try:
        db.commit()
    except IntegrityError as exc:
        # this likely means a unique constraint failed despite validation
        db.rollback()
        body, code = api_response(
            False,
            "Database integrity error: email or phone conflict",
        )
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=body)
    except Exception as exc:  # fallback for any other DB errors
        db.rollback()
        msg = str(exc)
        body, code = api_response(False, "Database error: " + msg)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=body)
    db.refresh(emp)

    data = EmployeeOut.from_orm(emp).dict()
    body, code = api_response(True, "Employee updated", data=data)
    return JSONResponse(status_code=code, content=body)


@app.delete(
    "/admin/employees/{emp_id}",
    response_model=dict,
    tags=["Admin"],
    summary="Delete employee",
)
def delete_employee(
    emp_id: str,
    db: Session = Depends(get_db),
    x_role: str = "admin",
):
    ensure_role(x_role, "admin")
    emp = db.query(Employee).filter(Employee.emp_id == emp_id).first()
    if not emp:
        body, code = api_response(False, "Employee not found")
        raise HTTPException(status_code=code, detail=body)

    # Manually delete dependent records that reference this employee to
    # avoid NULLing the non-nullable emp_id foreign key in leave_requests.
    db.query(LeaveRequest).filter(LeaveRequest.emp_id == emp_id).delete(
        synchronize_session=False
    )
    db.query(LeaveBalance).filter(LeaveBalance.emp_id == emp_id).delete(
        synchronize_session=False
    )

    db.delete(emp)
    db.commit()
    body, code = api_response(True, "Employee deleted", data=None)
    return JSONResponse(status_code=code, content=body)


# ----------------- MANAGER CRUD (basic) -----------------


@app.post(
    "/admin/managers",
    response_model=dict,
    status_code=status.HTTP_201_CREATED,
    tags=["Admin"],
    summary="Create manager",
)
def create_manager(
    payload: ManagerCreate,
    db: Session = Depends(get_db),
    x_role: str = "admin",
):
    ensure_role(x_role, "admin")

    # Enforce one manager per department
    existing = (
        db.query(Manager)
        .filter(Manager.department == payload.department.lower())
        .one_or_none()
    )
    if existing:
        body, code = api_response(
            False, "Manager for this department already exists"
        )
        raise HTTPException(status_code=code, detail=body)

    manager = Manager(
        manager_name=payload.manager_name,
        department=payload.department.lower(),
        created_by="admin",
    )
    db.add(manager)
    db.commit()
    db.refresh(manager)

    data = ManagerOut.from_orm(manager).dict()
    body, code = api_response(True, "Manager created successfully", data=data)
    return JSONResponse(status_code=code, content=body)


@app.get(
    "/managers",
    response_model=dict,
    tags=["Admin"],
    summary="Get managers (all / by filters)",
)
def list_managers(
    department: Optional[str] = None,
    manager_id: Optional[int] = None,
    db: Session = Depends(get_db),
):
    q = db.query(Manager)
    if department:
        q = q.filter(Manager.department == department.lower())
    if manager_id:
        q = q.filter(Manager.manager_id == manager_id)
    managers = q.all()
    data = [ManagerOut.from_orm(m).dict() for m in managers]
    body, code = api_response(True, "Managers fetched", data=data)
    return JSONResponse(status_code=code, content=body)


@app.get(
    "/managers/{manager_id}",
    response_model=dict,
    tags=["Admin"],
    summary="Get manager by id",
)
def get_manager(manager_id: int, db: Session = Depends(get_db)):
    m = db.query(Manager).filter(Manager.manager_id == manager_id).first()
    if not m:
        body, code = api_response(False, "Manager not found")
        raise HTTPException(status_code=code, detail=body)
    data = ManagerOut.from_orm(m).dict()
    body, code = api_response(True, "Manager fetched", data=data)
    return JSONResponse(status_code=code, content=body)


# ----------------- LEAVE TYPE CRUD -----------------


@app.post(
    "/admin/leave-types",
    response_model=dict,
    status_code=status.HTTP_201_CREATED,
    tags=["Admin"],
    summary="Create leave type",
)
def create_leave_type(
    payload: LeaveTypeCreate,
    db: Session = Depends(get_db),
    x_role: str = "admin",
):
    ensure_role(x_role, "admin")
    existing = (
        db.query(LeaveType)
        .filter(LeaveType.leave_type == payload.leave_type.lower())
        .first()
    )
    if existing:
        body, code = api_response(False, "Leave type already exists")
        raise HTTPException(status_code=code, detail=body)

    creator = x_role or "admin"

    lt = LeaveType(
        leave_type=payload.leave_type.lower(),
        max_days=payload.max_days,
        created_by=creator,
    )
    db.add(lt)
    db.commit()
    db.refresh(lt)
    data = LeaveTypeOut.from_orm(lt).dict()
    body, code = api_response(True, "Leave type created", data=data)
    return JSONResponse(status_code=code, content=body)


@app.get(
    "/leave-types",
    response_model=dict,
    tags=["Admin"],
    summary="Get leave types",
)
def list_leave_types(db: Session = Depends(get_db)):
    lts = db.query(LeaveType).all()
    data = [LeaveTypeOut.from_orm(lt).dict() for lt in lts]
    body, code = api_response(True, "Leave types fetched", data=data)
    return JSONResponse(status_code=code, content=body)


@app.put(
    "/admin/leave-types/{leave_type_id}",
    response_model=dict,
    tags=["Admin"],
    summary="Update leave type (replace fields)",
)
@app.patch(
    "/admin/leave-types/{leave_type_id}",
    response_model=dict,
    tags=["Admin"],
    summary="Update leave type (partial)",
)
def update_leave_type(
    leave_type_id: int,
    payload: LeaveTypeUpdate,
    request: Request,
    db: Session = Depends(get_db),
    x_role: str = "admin",
):
    ensure_role(x_role, "admin")
    # For PUT, require all core fields
    validate_put_required_fields(
        request,
        payload,
        ["leave_type", "max_days"],
        "LeaveType",
    )
    lt = (
        db.query(LeaveType)
        .filter(LeaveType.leave_type_id == leave_type_id)
        .first()
    )
    if not lt:
        body, code = api_response(False, "Leave type not found")
        raise HTTPException(status_code=code, detail=body)

    original = {
        "leave_type": lt.leave_type,
        "max_days": lt.max_days,
    }
    update_data = payload.dict(exclude_unset=True)
    if not update_data or detect_no_changes(
        update_data, original, list(update_data.keys())
    ):
        body, code = api_response(
            False, "You are updating without modifying any values"
        )
        raise HTTPException(status_code=code, detail=body)

    for field, value in update_data.items():
        setattr(lt, field, value)
    # updated_by derived from leave type name (after update)
    lt.updated_by = lt.leave_type
    lt.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(lt)

    data = LeaveTypeOut.from_orm(lt).dict()
    body, code = api_response(True, "Leave type updated", data=data)
    return JSONResponse(status_code=code, content=body)


@app.delete(
    "/admin/leave-types/{leave_type_id}",
    response_model=dict,
    tags=["Admin"],
    summary="Delete leave type",
)
def delete_leave_type(
    leave_type_id: int,
    db: Session = Depends(get_db),
    x_role: str = "admin",
):
    ensure_role(x_role, "admin")
    lt = (
        db.query(LeaveType)
        .filter(LeaveType.leave_type_id == leave_type_id)
        .first()
    )
    if not lt:
        body, code = api_response(False, "Leave type not found")
        raise HTTPException(status_code=code, detail=body)
    db.delete(lt)
    db.commit()
    body, code = api_response(True, "Leave type deleted", data=None)
    return JSONResponse(status_code=code, content=body)


# ----------------- LEAVE BALANCE -----------------


@app.get(
    "/employees/{emp_id}/leave-balance",
    response_model=dict,
    tags=["Employee"],
    summary="Get employee leave balance",
)
def get_leave_balance(emp_id: str, db: Session = Depends(get_db)):
    balance = (
        db.query(LeaveBalance).filter(LeaveBalance.emp_id == emp_id).one_or_none()
    )
    if not balance:
        body, code = api_response(False, "Employee leave balance not found")
        raise HTTPException(status_code=code, detail=body)
    data = LeaveBalanceOut.from_orm(balance).dict()
    body, code = api_response(True, "Leave balance fetched", data=data)
    return JSONResponse(status_code=code, content=body)


# ----------------- LEAVE REQUESTS (Employee actions) -----------------


def ensure_employee_exists(db: Session, emp_id: str) -> Employee:
    emp = db.query(Employee).filter(Employee.emp_id == emp_id).first()
    if not emp:
        body, code = api_response(False, "Employee id is not present")
        raise HTTPException(status_code=code, detail=body)
    return emp


def ensure_leave_balance_available(
    db: Session, emp_id: str, leave_type_id: int, no_of_days: int
):
    balance = (
        db.query(LeaveBalance).filter(LeaveBalance.emp_id == emp_id).one_or_none()
    )
    if not balance:
        body, code = api_response(False, "Leave balance not initialized for employee")
        raise HTTPException(status_code=code, detail=body)

    lt = (
        db.query(LeaveType)
        .filter(LeaveType.leave_type_id == leave_type_id)
        .one_or_none()
    )
    if not lt:
        body, code = api_response(False, "Leave type not found")
        raise HTTPException(status_code=code, detail=body)

    if no_of_days > lt.max_days:
        body, code = api_response(
            False,
            f"Requested days exceed max allowed for {lt.leave_type} ({lt.max_days})",
        )
        raise HTTPException(status_code=code, detail=body)

    if lt.leave_type == "sick":
        if balance.sickleave_bal <= 0 or balance.sickleave_bal < no_of_days:
            body, code = api_response(
                False, "Sick leave balance is not sufficient or is over"
            )
            raise HTTPException(status_code=code, detail=body)
    elif lt.leave_type == "casual":
        if balance.casualleave_bal <= 0 or balance.casualleave_bal < no_of_days:
            body, code = api_response(
                False, "Casual leave balance is not sufficient or is over"
            )
            raise HTTPException(status_code=code, detail=body)


def deduct_leave_balance(db: Session, emp_id: str, leave_type_id: int, days: int):
    balance = (
        db.query(LeaveBalance).filter(LeaveBalance.emp_id == emp_id).one_or_none()
    )
    lt = (
        db.query(LeaveType)
        .filter(LeaveType.leave_type_id == leave_type_id)
        .one_or_none()
    )
    if not balance or not lt:
        return

    if lt.leave_type == "sick":
        balance.sickleave_bal -= days
    elif lt.leave_type == "casual":
        balance.casualleave_bal -= days
    balance.updated_at = datetime.utcnow()
    db.add(balance)


@app.post(
    "/employees/{emp_id}/leave-requests",
    response_model=dict,
    status_code=status.HTTP_201_CREATED,
    tags=["Employee"],
    summary="Apply for leave",
)
def apply_leave(
    emp_id: str,
    payload: LeaveRequestCreate,
    db: Session = Depends(get_db),
):
    if emp_id != payload.emp_id:
        body, code = api_response(
            False, "Path emp_id and body emp_id must be same"
        )
        raise HTTPException(status_code=code, detail=body)

    emp = ensure_employee_exists(db, emp_id)

    # Validate relationship between no_of_days and the provided dates.
    no_of_days = payload.no_of_days
    start_date = payload.start_date
    end_date = payload.end_date or payload.start_date

    if no_of_days <= 0:
        body, code = api_response(
            False, "Leave duration must be greater than zero"
        )
        raise HTTPException(status_code=code, detail=body)

    if end_date < start_date:
        body, code = api_response(
            False, "end_date cannot be before start_date"
        )
        raise HTTPException(status_code=code, detail=body)

    actual_days = (end_date - start_date).days + 1
    if actual_days != no_of_days:
        body, code = api_response(
            False,
            f"no_of_days ({no_of_days}) does not match the number of days between start_date and end_date ({actual_days})",
        )
        raise HTTPException(status_code=code, detail=body)

    ensure_leave_balance_available(
        db, emp_id, payload.leave_type_id, no_of_days
    )

    lr = LeaveRequest(
        emp_id=payload.emp_id,
        leave_type_id=payload.leave_type_id,
        no_of_days=no_of_days,
        start_date=start_date,
        end_date=end_date,
        reason=payload.reason,
        status="PENDING",
        created_by=emp.emp_name,
    )
    db.add(lr)
    db.commit()
    db.refresh(lr)

    data = LeaveRequestOut.from_orm(lr).dict()
    body, code = api_response(True, "Leave request created", data=data)
    return JSONResponse(status_code=code, content=body)


@app.get(
    "/employees/{emp_id}/leave-requests",
    response_model=dict,
    tags=["Employee"],
    summary="Get leave requests (status / type filters)",
)
def list_employee_leaves(
    emp_id: str,
    leave_type: Optional[str] = None,
    status_filter: Optional[str] = None,
    db: Session = Depends(get_db),
):
    ensure_employee_exists(db, emp_id)

    q = db.query(LeaveRequest).filter(LeaveRequest.emp_id == emp_id)
    if status_filter:
        q = q.filter(LeaveRequest.status == status_filter.upper())
    if leave_type:
        q = q.join(LeaveType).filter(LeaveType.leave_type == leave_type.lower())
    leaves = q.order_by(LeaveRequest.created_at.desc()).all()
    data = [LeaveRequestOut.from_orm(lr).dict() for lr in leaves]
    body, code = api_response(True, "Leave requests fetched", data=data)
    return JSONResponse(status_code=code, content=body)


@app.get(
    "/employees/{emp_id}/leave-requests/{leave_id}",
    response_model=dict,
    tags=["Employee"],
    summary="Get leave request by id",
)
def get_leave_request(
    emp_id: str,
    leave_id: int,
    db: Session = Depends(get_db),
):
    ensure_employee_exists(db, emp_id)
    lr = (
        db.query(LeaveRequest)
        .filter(LeaveRequest.leave_id == leave_id, LeaveRequest.emp_id == emp_id)
        .one_or_none()
    )
    if not lr:
        body, code = api_response(False, "Leave request not found")
        raise HTTPException(status_code=code, detail=body)
    data = LeaveRequestOut.from_orm(lr).dict()
    body, code = api_response(True, "Leave request fetched", data=data)
    return JSONResponse(status_code=code, content=body)


@app.put(
    "/employees/{emp_id}/leave-requests/{leave_id}",
    response_model=dict,
    tags=["Employee"],
    summary="Update leave request (replace fields)",
)
@app.patch(
    "/employees/{emp_id}/leave-requests/{leave_id}",
    response_model=dict,
    tags=["Employee"],
    summary="Update leave request (partial)",
)
def update_leave_request(
    emp_id: str,
    leave_id: int,
    payload: LeaveRequestUpdate,
    request: Request,
    db: Session = Depends(get_db),
):
    emp = ensure_employee_exists(db, emp_id)
    # For PUT, require all core fields related to the leave itself.
    validate_put_required_fields(
        request,
        payload,
        ["leave_type_id", "no_of_days", "start_date", "end_date", "reason"],
        "LeaveRequest",
    )
    lr = (
        db.query(LeaveRequest)
        .filter(LeaveRequest.leave_id == leave_id, LeaveRequest.emp_id == emp_id)
        .one_or_none()
    )
    if not lr:
        body, code = api_response(False, "Leave request not found")
        raise HTTPException(status_code=code, detail=body)

    original = to_dict_leave_request(lr)
    update_data = payload.dict(exclude_unset=True)

    if not update_data or detect_no_changes(
        update_data, original, list(update_data.keys())
    ):
        body, code = api_response(
            False, "You are updating without modifying any values"
        )
        raise HTTPException(status_code=code, detail=body)

    # If changing days or type, re-validate balance
    target_type_id = update_data.get("leave_type_id", lr.leave_type_id)
    target_days = update_data.get("no_of_days", lr.no_of_days)
    if target_days <= 0:
        body, code = api_response(
            False, "Leave duration must be greater than zero"
        )
        raise HTTPException(status_code=code, detail=body)
    ensure_leave_balance_available(db, emp_id, target_type_id, target_days)

    for field, value in update_data.items():
        setattr(lr, field, value)
    # updated_by derived from module / role (employee)
    lr.updated_by = emp.emp_name
    lr.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(lr)

    data = LeaveRequestOut.from_orm(lr).dict()
    body, code = api_response(True, "Leave request updated", data=data)
    return JSONResponse(status_code=code, content=body)


@app.post(
    "/employees/{emp_id}/leave-requests/{leave_id}/cancel",
    response_model=dict,
    tags=["Employee"],
    summary="Cancel leave request",
)
def cancel_leave(
    emp_id: str,
    leave_id: int,
    db: Session = Depends(get_db),
):
    emp = ensure_employee_exists(db, emp_id)
    lr = (
        db.query(LeaveRequest)
        .filter(LeaveRequest.leave_id == leave_id, LeaveRequest.emp_id == emp_id)
        .one_or_none()
    )
    if not lr:
        body, code = api_response(False, "Leave request not found")
        raise HTTPException(status_code=code, detail=body)

    if lr.status in ("APPROVED", "PENDING"):
        lr.status = "CANCELLED"
        # updated_by derived from module / role (employee)
        lr.updated_by = emp.emp_name
        lr.updated_at = datetime.utcnow()
        db.commit()
        db.refresh(lr)
        data = LeaveRequestOut.from_orm(lr).dict()
        body, code = api_response(True, "Leave request cancelled", data=data)
        return JSONResponse(status_code=code, content=body)
    else:
        body, code = api_response(
            False, f"Cannot cancel leave with status {lr.status}"
        )
        raise HTTPException(status_code=code, detail=body)


@app.delete(
    "/employees/{emp_id}/leave-requests/{leave_id}",
    response_model=dict,
    tags=["Employee"],
    summary="Delete leave request",
)
def delete_leave_request(
    emp_id: str,
    leave_id: int,
    db: Session = Depends(get_db),
):
    """
    Delete a leave request for an employee.
    For simplicity, this behaves like cancel: only PENDING or APPROVED can be deleted (set to CANCELLED).
    """
    emp = ensure_employee_exists(db, emp_id)
    lr = (
        db.query(LeaveRequest)
        .filter(LeaveRequest.leave_id == leave_id, LeaveRequest.emp_id == emp_id)
        .one_or_none()
    )
    if not lr:
        body, code = api_response(False, "Leave request not found")
        raise HTTPException(status_code=code, detail=body)

    if lr.status in ("APPROVED", "PENDING"):
        lr.status = "CANCELLED"
        # updated_by derived from module / role (employee)
        lr.updated_by = emp.emp_name
        lr.updated_at = datetime.utcnow()
        db.commit()
        db.refresh(lr)
        data = LeaveRequestOut.from_orm(lr).dict()
        body, code = api_response(True, "Leave request deleted (cancelled)", data=data)
        return JSONResponse(status_code=code, content=body)
    else:
        body, code = api_response(
            False, f"Cannot delete leave with status {lr.status}"
        )
        raise HTTPException(status_code=code, detail=body)


# ----------------- MANAGER VIEW / APPROVAL -----------------


@app.get(
    "/managers/{manager_id}/leave-requests",
    response_model=dict,
    tags=["Managers"],
    summary="Get manager's employees' leave requests (with optional status filter)",
)
def manager_list_leaves(
    manager_id: int,
    status_filter: Optional[str] = None,
    db: Session = Depends(get_db),
):
    manager = db.query(Manager).filter(Manager.manager_id == manager_id).one_or_none()
    if not manager:
        body, code = api_response(False, "Manager not found")
        raise HTTPException(status_code=code, detail=body)

    q = (
        db.query(LeaveRequest)
        .join(Employee, Employee.emp_id == LeaveRequest.emp_id)
        .filter(Employee.manager_id == manager_id)
    )
    if status_filter:
        q = q.filter(LeaveRequest.status == status_filter.upper())
    leaves = q.order_by(LeaveRequest.created_at.desc()).all()
    data = [LeaveRequestOut.from_orm(lr).dict() for lr in leaves]
    body, code = api_response(True, "Leave requests for manager fetched", data=data)
    return JSONResponse(status_code=code, content=body)


@app.post(
    "/managers/{manager_id}/leave-requests/{leave_id}/approve",
    response_model=dict,
    tags=["Managers"],
    summary="Approve leave request",
)
def approve_leave(
    manager_id: int,
    leave_id: int,
    db: Session = Depends(get_db),
):
    manager = db.query(Manager).filter(Manager.manager_id == manager_id).one_or_none()
    if not manager:
        body, code = api_response(False, "Manager not found")
        raise HTTPException(status_code=code, detail=body)

    lr = (
        db.query(LeaveRequest)
        .join(Employee, Employee.emp_id == LeaveRequest.emp_id)
        .filter(
            LeaveRequest.leave_id == leave_id, Employee.manager_id == manager_id
        )
        .one_or_none()
    )
    if not lr:
        body, code = api_response(False, "Leave request not found for this manager")
        raise HTTPException(status_code=code, detail=body)

    if lr.status != "PENDING":
        body, code = api_response(
            False, f"Only PENDING leaves can be approved (current: {lr.status})"
        )
        raise HTTPException(status_code=code, detail=body)

    ensure_leave_balance_available(
        db, lr.emp_id, lr.leave_type_id, lr.no_of_days
    )
    deduct_leave_balance(db, lr.emp_id, lr.leave_type_id, lr.no_of_days)

    lr.status = "APPROVED"
    lr.approved_by = manager.manager_name
    # updated_by derived from module / role (manager)
    lr.updated_by = manager.manager_name
    lr.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(lr)

    data = LeaveRequestOut.from_orm(lr).dict()
    body, code = api_response(True, "Leave approved", data=data)
    return JSONResponse(status_code=code, content=body)


@app.post(
    "/managers/{manager_id}/leave-requests/{leave_id}/reject",
    response_model=dict,
    tags=["Managers"],
    summary="Reject leave request",
)
def reject_leave(
    manager_id: int,
    leave_id: int,
    db: Session = Depends(get_db),
):
    manager = db.query(Manager).filter(Manager.manager_id == manager_id).one_or_none()
    if not manager:
        body, code = api_response(False, "Manager not found")
        raise HTTPException(status_code=code, detail=body)

    lr = (
        db.query(LeaveRequest)
        .join(Employee, Employee.emp_id == LeaveRequest.emp_id)
        .filter(
            LeaveRequest.leave_id == leave_id, Employee.manager_id == manager_id
        )
        .one_or_none()
    )
    if not lr:
        body, code = api_response(False, "Leave request not found for this manager")
        raise HTTPException(status_code=code, detail=body)

    if lr.status != "PENDING":
        body, code = api_response(
            False, f"Only PENDING leaves can be rejected (current: {lr.status})"
        )
        raise HTTPException(status_code=code, detail=body)

    lr.status = "REJECTED"
    lr.approved_by = manager.manager_name
    # updated_by derived from module / role (manager)
    lr.updated_by = manager.manager_name
    lr.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(lr)

    data = LeaveRequestOut.from_orm(lr).dict()
    body, code = api_response(True, "Leave rejected", data=data)
    return JSONResponse(status_code=code, content=body)


@app.get(
    "/managers/{manager_id}/employees",
    response_model=dict,
    tags=["Managers"],
    summary="Get employees under manager (with optional filters)",
)
def manager_list_employees(
    manager_id: int,
    department: Optional[str] = None,
    name: Optional[str] = None,
    db: Session = Depends(get_db),
):
    manager = db.query(Manager).filter(Manager.manager_id == manager_id).one_or_none()
    if not manager:
        body, code = api_response(False, "Manager not found")
        raise HTTPException(status_code=code, detail=body)

    q = db.query(Employee).filter(Employee.manager_id == manager_id)
    if department:
        q = q.filter(Employee.department == department.lower())
    if name:
        q = q.filter(Employee.emp_name.ilike(f"%{name}%"))

    employees = q.all()
    data = [EmployeeOut.from_orm(emp).dict() for emp in employees]
    body, code = api_response(True, "Employees for manager fetched", data=data)
    return JSONResponse(status_code=code, content=body)


@app.get("/", response_model=dict)
def root():
    body, code = api_response(True, "Employee Leave Management System API", data=None)
    return JSONResponse(status_code=code, content=body)

