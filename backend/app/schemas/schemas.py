from uuid import UUID
from typing import Literal
from datetime import datetime, date
from typing import Optional, List, Dict, Any, Union
from pydantic import BaseModel, Field, ConfigDict, field_validator
from enum import Enum
try:
    from pydantic import EmailStr
except ImportError:
    EmailStr = str

# ===================================================================================
# 1. AUTH SCHEMAS
# ===================================================================================

class LoginRequest(BaseModel):
    username: str = Field(..., json_schema_extra={"example": "tz001"}, description="Tên đăng nhập hệ thống")
    password: str = Field(..., json_schema_extra={"example": "your-password"}, description="Mật khẩu người dùng")


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: int
    username: str
    full_name: Optional[str] = None
    roles: List[str] = Field(default_factory=list)
    permissions: List[str] = Field(default_factory=list)
    employee_id: Optional[int] = None
    store_id: Optional[int] = None
    store_name: Optional[str] = None
    avatar_url: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class UserProfile(BaseModel):
    user_id: int
    username: str
    email: str
    phone: Optional[str] = None
    avatar_url: Optional[str] = None
    is_active: bool = True
    roles: List[str] = Field(default_factory=list)
    permissions: List[str] = Field(default_factory=list)
    employee_id: Optional[int] = None
    employee_code: Optional[str] = None
    full_name: Optional[str] = None
    department_name: Optional[str] = None
    position_name: Optional[str] = None
    store_name: Optional[str] = None
    store_id: Optional[int] = None

    model_config = ConfigDict(from_attributes=True)


class AvatarUploadRequest(BaseModel):
    avatar_base64: str = Field(..., description="Chuỗi base64 của ảnh (hỗ trợ cả Data URL: data:image/png;base64,...)")


class TestAccountResponse(BaseModel):
    username: str
    role: str
    name: str
    desc: str

    model_config = ConfigDict(from_attributes=True)


# ===================================================================================
# 2. USER SCHEMAS
# ===================================================================================

class UserCreate(BaseModel):
    username: str = Field(..., min_length=3, max_length=50)
    password: str = Field(..., min_length=6)
    email: str
    phone: Optional[str] = None
    employee_id: Optional[int] = None
    role_id: Optional[int] = None
    role_ids: List[int] = Field(default_factory=lambda: [4]) # Mặc định là EMPLOYEE (role_id = 4)


class UserUpdate(BaseModel):
    email: Optional[str] = None
    phone: Optional[str] = None
    employee_id: Optional[int] = None
    is_active: Optional[bool] = None
    role_id: Optional[int] = None
    role_ids: Optional[List[int]] = None
    password: Optional[str] = None


class UserResponse(BaseModel):
    user_id: int
    username: str
    email: str
    phone: Optional[str] = None
    avatar_url: Optional[str] = None
    is_active: bool
    last_login: Optional[datetime] = None
    employee_id: Optional[int] = None
    employee_code: Optional[str] = None
    full_name: Optional[str] = None
    department_name: Optional[str] = None
    store_name: Optional[str] = None
    roles: List[str] = Field(default_factory=list)
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


# ===================================================================================
# 3. RBAC SCHEMAS
# ===================================================================================

class PermissionResponse(BaseModel):
    permission_id: int
    permission_code: str
    permission_name: str
    module: str

    model_config = ConfigDict(from_attributes=True)


class RoleResponse(BaseModel):
    role_id: int
    role_code: str
    role_name: str
    description: Optional[str] = None
    permissions: List[str] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class RBACMatrixItem(BaseModel):
    permission_code: str
    permission_name: str
    module: str
    roles: Dict[str, bool] = Field(default_factory=dict)

    model_config = ConfigDict(from_attributes=True)


# ===================================================================================
# 4. AUDIT LOG SCHEMAS
# ===================================================================================

class AuditLogResponse(BaseModel):
    log_id: int
    user_id: Optional[int] = None
    username: Optional[str] = None
    action: str
    entity_name: str
    entity_id: Optional[str] = None
    old_values: Optional[Any] = None
    new_values: Optional[Any] = None
    ip_address: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ===================================================================================
# 5. EMPLOYEE & CONTRACT SCHEMAS
# ===================================================================================

class EmployeeBase(BaseModel):
    employee_code: Optional[str] = None
    first_name: str
    last_name: str
    gender: Optional[str] = "MALE"
    dob: Optional[date] = None
    identity_card: Optional[str] = None
    phone: Optional[str] = None
    personal_email: Optional[str] = None
    company_email: Optional[str] = None
    permanent_address: Optional[str] = None
    current_address: Optional[str] = None
    store_id: Optional[int] = None
    department_id: Optional[int] = None
    position_id: Optional[int] = None
    education_level_id: Optional[int] = None
    join_date: Optional[date] = None
    employment_status: Optional[str] = "ACTIVE"
    bank_account_number: Optional[str] = None
    bank_name: Optional[str] = None


class EmployeeCreate(EmployeeBase):
    # Lương hợp đồng đầu tiên; bỏ trống thì lấy mức tối thiểu trong khung lương của chức vụ
    basic_salary: Optional[float] = None


class EmployeeUpdate(BaseModel):
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    gender: Optional[str] = None
    dob: Optional[date] = None
    identity_card: Optional[str] = None
    identity_issued_date: Optional[date] = None
    identity_issued_place: Optional[str] = None
    phone: Optional[str] = None
    personal_email: Optional[str] = None
    company_email: Optional[str] = None
    permanent_address: Optional[str] = None
    current_address: Optional[str] = None
    avatar: Optional[str] = None
    # store/department/position chỉ đổi qua /employees/promotions (có quyết định + lịch sử)
    education_level_id: Optional[int] = None
    join_date: Optional[date] = None
    resignation_date: Optional[date] = None
    employment_status: Optional[str] = None
    bank_account_number: Optional[str] = None
    bank_name: Optional[str] = None
    tax_code: Optional[str] = None
    insurance_code: Optional[str] = None
    basic_salary: Optional[float] = None

    @field_validator("dob", "join_date", "resignation_date", "identity_issued_date", mode="before")
    @classmethod
    def empty_str_to_none_date(cls, v):
        if v == "" or v is None:
            return None
        return v

    @field_validator("education_level_id", mode="before")
    @classmethod
    def empty_str_to_none_int(cls, v):
        if v == "" or v is None:
            return None
        return v


class EmployeeOut(EmployeeBase):
    employee_id: int
    full_name: Optional[str] = None
    department_name: Optional[str] = None
    position_name: Optional[str] = None
    store_name: Optional[str] = None
    education_level_name: Optional[str] = None
    created_at: Optional[datetime] = None
    identity_issued_date: Optional[date] = None
    identity_issued_place: Optional[str] = None
    tax_code: Optional[str] = None
    insurance_code: Optional[str] = None
    resignation_date: Optional[date] = None
    avatar: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


# ===================================================================================
# 5. CONTRACT SCHEMAS (Contract Management Module)
# ===================================================================================

class ContractTypeEnum(str, Enum):
    PROBATION = "PROBATION"
    FIXED_1_YEAR = "FIXED_1_YEAR"
    FIXED_2_YEAR = "FIXED_2_YEAR"
    FIXED_3_YEAR = "FIXED_3_YEAR"
    INDEFINITE = "INDEFINITE"


class ContractStatusEnum(str, Enum):
    DRAFT = "DRAFT"
    ACTIVE = "ACTIVE"
    EXPIRED = "EXPIRED"
    TERMINATED = "TERMINATED"
    CANCELLED = "CANCELLED"


class ContractCreate(BaseModel):
    """Schema để tạo hợp đồng mới"""
    employee_id: int = Field(..., description="ID nhân viên")
    contract_type: ContractTypeEnum = Field(
        default=ContractTypeEnum.FIXED_1_YEAR,
        description="Loại hợp đồng"
    )
    start_date: date = Field(..., description="Ngày bắt đầu")
    end_date: Optional[date] = Field(None, description="Ngày kết thúc (NULL cho INDEFINITE)")
    basic_salary: float = Field(..., ge=0, description="Lương cơ bản (>= 0)")
    insurance_salary: Optional[float] = Field(None, ge=0, description="Lương đóng bảo hiểm")
    # fn_employee_daily_standard_hours lấy giờ/ngày = giá trị này / 6 để tính lương giờ, OT, trừ giờ
    working_hours_per_week: Optional[Literal[40, 44, 48]] = Field(None, description="Thời giờ làm việc (giờ/tuần), mặc định 48")
    signed_date: date = Field(..., description="Ngày ký hợp đồng")
    position_id: Optional[int] = Field(None, description="ID chức vụ (snapshot)")
    department_id: Optional[int] = Field(None, description="ID phòng ban (snapshot)")
    notes: Optional[str] = Field(None, description="Ghi chú")
    file_url: Optional[str] = Field(None, description="URL file hợp đồng đã upload")

    @field_validator("start_date", "end_date", "signed_date", mode="before")
    @classmethod
    def empty_str_to_none_contract_date(cls, v):
        if v == "" or v is None:
            return None
        return v


class ContractUpdate(BaseModel):
    """Schema để cập nhật hợp đồng (chỉ DRAFT)"""
    contract_type: Optional[ContractTypeEnum] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    basic_salary: Optional[float] = Field(None, ge=0)
    insurance_salary: Optional[float] = Field(None, ge=0)
    working_hours_per_week: Optional[Literal[40, 44, 48]] = None
    signed_date: Optional[date] = None
    position_id: Optional[int] = None
    department_id: Optional[int] = None
    notes: Optional[str] = None
    file_url: Optional[str] = None

    @field_validator("start_date", "end_date", "signed_date", mode="before")
    @classmethod
    def empty_str_to_none_contract_update_date(cls, v):
        if v == "" or v is None:
            return None
        return v


class ContractTerminate(BaseModel):
    """Schema để chấm dứt hợp đồng"""
    termination_date: date = Field(..., description="Ngày chấm dứt")
    termination_reason: str = Field(
        ...,
        min_length=3,
        description="Lý do chấm dứt (ví dụ: EMPLOYEE_RESIGNATION, MUTUAL_AGREEMENT, EMPLOYER_TERMINATION, OTHER hoặc văn bản lý do)"
    )
    termination_type: Optional[str] = Field(None, description="Loại chấm dứt: EMPLOYEE_RESIGNATION, MUTUAL_AGREEMENT, EMPLOYER_TERMINATION, OTHER")
    resignation_id: Optional[int] = Field(None, description="ID đơn thôi việc nếu có")
    notes: Optional[str] = Field(None, description="Ghi chú chi tiết")
    document_url: Optional[str] = Field(None, description="URL tệp quyết định/biên bản/chứng từ thôi việc")
    decision_number: Optional[str] = Field(None, description="Số hiệu quyết định hoặc biên bản thôi việc")


class ContractRenew(BaseModel):
    """Schema để gia hạn hợp đồng"""
    new_start_date: date = Field(..., description="Ngày bắt đầu mới")
    new_end_date: Optional[date] = Field(None, description="Ngày kết thúc mới")
    new_contract_type: Optional[ContractTypeEnum] = Field(None, description="Loại HĐ mới, bỏ trống thì giữ loại cũ")
    new_basic_salary: Optional[float] = Field(None, ge=0, description="Lương mới")
    new_insurance_salary: Optional[float] = Field(None, ge=0, description="Lương đóng BH mới, bỏ trống thì giữ mức cũ")
    new_working_hours_per_week: Optional[Literal[40, 44, 48]] = Field(None, description="Giờ/tuần mới, bỏ trống thì giữ mức cũ")
    new_position_id: Optional[int] = Field(None, description="Chức vụ mới")
    notes: Optional[str] = Field(None, description="Ghi chú")


class ContractOut(BaseModel):
    """Schema output chi tiết hợp đồng"""
    contract_id: int
    contract_number: str
    employee_id: int
    employee_code: Optional[str] = None
    employee_name: Optional[str] = None
    contract_type: str
    start_date: date
    end_date: Optional[date] = None
    basic_salary: Optional[float] = None
    insurance_salary: Optional[float] = None
    signed_date: date
    status: str
    notes: Optional[str] = None
    contract_file_url: Optional[str] = None
    termination_document_url: Optional[str] = None
    previous_contract_id: Optional[int] = None
    previous_contract_number: Optional[str] = None
    position_id: Optional[int] = None
    position_name: Optional[str] = None
    department_id: Optional[int] = None
    department_name: Optional[str] = None
    store_id: Optional[int] = None
    store_name: Optional[str] = None
    termination_date: Optional[date] = None
    termination_reason: Optional[str] = None
    created_at: Optional[datetime] = None
    activated_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


# ===================================================================================
# 5b. RESIGNATION SCHEMAS (Resignation Management Module)
# ===================================================================================

class ResignationStatusEnum(str, Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


class ResignationCreate(BaseModel):
    employee_id: int = Field(..., description="ID nhân viên")
    contract_id: int = Field(..., description="ID hợp đồng đang ACTIVE")
    submitted_date: date = Field(..., description="Ngày nộp đơn")
    requested_last_working_date: date = Field(..., description="Ngày dự kiến nghỉ việc")
    reason: str = Field(..., min_length=5, description="Lý do thôi việc")
    attachment_url: Optional[str] = Field(None, description="URL file đính kèm đơn thôi việc")
    notes: Optional[str] = Field(None, description="Ghi chú thêm của HR")

    @field_validator("submitted_date", "requested_last_working_date", mode="before")
    @classmethod
    def empty_str_to_none_resignation_date(cls, v):
        if v == "" or v is None:
            return None
        return v


class ResignationSelfCreate(BaseModel):
    contract_id: int = Field(..., description="ID hợp đồng đang ACTIVE của chính nhân viên")
    requested_last_working_date: date = Field(..., description="Ngày dự kiến nghỉ việc")
    reason: str = Field(..., min_length=5, description="Lý do thôi việc")
    attachment_url: Optional[str] = Field(None, description="URL file đính kèm (từ /resignations/upload-attachment)")


class ResignationApprove(BaseModel):
    approved_last_working_date: date = Field(..., description="Ngày làm việc cuối cùng được duyệt")
    notes: Optional[str] = Field(None, description="Ghi chú duyệt")


class ResignationReject(BaseModel):
    rejection_reason: str = Field(..., min_length=5, description="Lý do từ chối đơn thôi việc")


class ResignationOut(BaseModel):
    resignation_id: int
    employee_id: int
    employee_code: Optional[str] = None
    employee_name: Optional[str] = None
    department_id: Optional[int] = None
    department_name: Optional[str] = None
    position_id: Optional[int] = None
    position_name: Optional[str] = None
    store_id: Optional[int] = None
    store_name: Optional[str] = None
    contract_id: int
    contract_number: Optional[str] = None
    contract_type: Optional[str] = None
    contract_start_date: Optional[date] = None
    contract_end_date: Optional[date] = None
    submitted_date: date
    requested_last_working_date: date
    reason: str
    attachment_url: Optional[str] = None
    notes: Optional[str] = None
    status: str
    rejection_reason: Optional[str] = None
    approved_last_working_date: Optional[date] = None
    created_by: int
    created_by_name: Optional[str] = None
    approved_by: Optional[int] = None
    approved_by_name: Optional[str] = None
    approved_at: Optional[datetime] = None
    is_hr_or_admin_request: Optional[bool] = False
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)



# ===================================================================================
# 6. ATTENDANCE & SCHEDULE SCHEMAS
# ===================================================================================

class ShiftScheduleCreate(BaseModel):
    employee_id: int
    store_id: int
    shift_id: int
    work_date: date
    notes: Optional[str] = None


class ShiftScheduleOut(ShiftScheduleCreate):
    schedule_id: int
    employee_name: Optional[str] = None
    shift_name: Optional[str] = None
    store_name: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class WorkShiftOut(BaseModel):
    shift_id: int
    shift_code: Optional[str] = None
    shift_name: str
    start_time: Any
    end_time: Any
    work_hours: float

    model_config = ConfigDict(from_attributes=True)


class CheckInRequest(BaseModel):
    employee_id: Optional[int] = Field(None, gt=0)
    shift_id: int = Field(1, gt=0)
    notes: Optional[str] = None
    device_info: Optional[str] = None
    location: Optional[str] = None


class CheckOutRequest(BaseModel):
    attendance_id: Optional[int] = Field(None, gt=0)
    notes: Optional[str] = None
    location: Optional[str] = None


class AttendanceContextOut(BaseModel):
    schedule_status: str = "LEGACY_UNKNOWN"
    attendance_context: Optional[Dict[str, Any]] = None

    @field_validator('attendance_context', mode='before')
    @classmethod
    def parse_attendance_context(cls, value):
        import json
        return json.loads(value) if isinstance(value, str) else value


class AttendanceOut(AttendanceContextOut):
    attendance_id: int
    employee_id: int
    employee_name: Optional[str] = None
    store_id: Optional[int] = None
    store_name: Optional[str] = None
    shift_id: Optional[int] = None
    shift_name: Optional[str] = None
    work_date: date
    check_in_time: Optional[datetime] = None
    check_out_time: Optional[datetime] = None
    late_minutes: Optional[int] = 0
    early_minutes: Optional[int] = 0
    overtime_hours: Optional[float] = 0.0
    actual_work_hours: Optional[float] = 0.0
    status: str = "NORMAL"
    notes: Optional[str] = None
    holiday_name: Optional[str] = None
    is_weekend: Optional[bool] = False
    is_holiday: Optional[bool] = False

    model_config = ConfigDict(from_attributes=True)


class AttendanceWorkingDaysSummary(BaseModel):
    standard_days: float = 26.0
    actual_days: float = 0.0
    total_hours: float = 0.0
    payroll_time_adjustment_minutes: int = 0
    payroll_time_adjustment_hours: float = 0.0
    calendar_days: Optional[int] = None
    sundays_count: Optional[int] = None
    holidays_count: Optional[int] = None
    auto_standard_days: Optional[float] = None
    manual_standard_days: Optional[float] = None
    is_manual_override: bool = False
    is_locked: bool = False
    reason: Optional[str] = None


class AttendanceLeaveQuotaSummary(BaseModel):
    annual_leave: float = 12.0
    used_leave: float = 0.0
    remaining_leave: float = 12.0


class AttendanceCountAndMinutes(BaseModel):
    count: int = 0
    minutes: int = 0


class AttendanceOvertimeSummary(BaseModel):
    """OT đã được HR đối soát VERIFIED. Giờ ngoài ca thô chỉ để tham khảo."""
    shifts_count: int = 0  # số ngày có OT đã xác minh
    hours: float = 0.0  # = verified_hours
    approved_hours: float = 0.0  # giữ tương thích: = verified_hours
    verified_hours: float = 0.0  # đơn OT HR đã đối soát VERIFIED
    unverified_outside_hours: float = 0.0  # giờ ngoài ca thô từ máy chấm công — chưa xác minh
    normal_hours: float = 0.0
    weekend_hours: float = 0.0
    holiday_hours: float = 0.0
    source_available: bool = True


class AttendanceSingleValue(BaseModel):
    value: float = 0.0


class AttendanceSummaryOut(BaseModel):
    period: str
    month: int
    year: int
    employee_id: Optional[int] = None
    employee_name: Optional[str] = None
    working_days: AttendanceWorkingDaysSummary
    leave_quota: AttendanceLeaveQuotaSummary
    late_arrivals: AttendanceCountAndMinutes
    early_departures: AttendanceCountAndMinutes
    extra_work: dict
    business_trips: dict
    overtime: AttendanceOvertimeSummary
    compensatory_leave: dict


class TodayAttendanceStatusOut(AttendanceContextOut):
    can_check_in: bool = True
    can_check_out: bool = False
    cooldown_seconds_remaining: int = 0
    checkout_seconds_remaining: int = 0
    next_check_in_at: Optional[datetime] = None
    work_date: date
    has_checked_in: bool
    has_checked_out: bool
    attendance_id: Optional[int] = None
    check_in_time: Optional[datetime] = None
    check_out_time: Optional[datetime] = None
    late_minutes: int = 0
    early_minutes: int = 0
    actual_work_hours: float = 0.0
    overtime_hours: float = 0.0
    status: str = "NOT_CHECKED_IN"
    shift_id: Optional[int] = None
    shift_name: Optional[str] = None
    store_id: Optional[int] = None
    store_name: Optional[str] = None
    notes: Optional[str] = None



# ===================================================================================
# 7. LEAVE SCHEMAS
# ===================================================================================

class LeaveTypeOut(BaseModel):
    leave_type_id: int
    type_code: str
    type_name: str
    is_paid: bool
    max_days_allowed: int
    requires_attachment: bool = False

    model_config = ConfigDict(from_attributes=True)


class LeaveBalanceOut(BaseModel):
    employee_id: int
    employee_name: Optional[str] = None
    annual_leave_total: float = 12.0
    annual_leave_used: float = 0.0
    annual_leave_remaining: float = 12.0
    sick_leave_used: float = 0.0
    pending_leave_days: float = 0.0
    maternity_leave_used: float = 0.0
    unpaid_leave_used: float = 0.0
    seniority_bonus_days: float = 0.0

    model_config = ConfigDict(from_attributes=True)


class MaternityDetailsInput(BaseModel):
    benefit_category: Literal[
        "CHILDBIRTH_FEMALE", "PATERNITY_MALE", "PRENATAL_CHECKUP",
        "MISCARRIAGE_STILLBIRTH", "ADOPTION_UNDER_6M", "CONTRACEPTION",
        "POSTPARTUM_RECOVERY"
    ] = "CHILDBIRTH_FEMALE"
    eligibility_rule: Literal[
        "STD_6_IN_12", "MEDICAL_REST_3_IN_12", "INFERTILITY_6_IN_24", "NO_MIN_MONTHS"
    ] = "STD_6_IN_12"
    prior_bhxh_months_override: int = Field(0, ge=0)
    delivery_date: Optional[date] = None
    children_count: int = Field(1, ge=1, le=10)
    is_cesarean_or_preterm: bool = False
    early_return_date: Optional[date] = None
    lump_sum_period: Optional[str] = Field(None, pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")
    payout_mode: Literal["COMPANY_ADVANCE", "BHXH_DIRECT"] = "COMPANY_ADVANCE"
    notes: Optional[str] = None


class MaternityCaseUpdate(BaseModel):
    benefit_category: Optional[Literal[
        "CHILDBIRTH_FEMALE", "PATERNITY_MALE", "PRENATAL_CHECKUP",
        "MISCARRIAGE_STILLBIRTH", "ADOPTION_UNDER_6M", "CONTRACEPTION",
        "POSTPARTUM_RECOVERY"
    ]] = None
    eligibility_rule: Optional[Literal[
        "STD_6_IN_12", "MEDICAL_REST_3_IN_12", "INFERTILITY_6_IN_24", "NO_MIN_MONTHS"
    ]] = None
    prior_bhxh_months_override: Optional[int] = Field(None, ge=0)
    avg_insurance_salary_6m: Optional[float] = Field(None, ge=0)
    delivery_date: Optional[date] = None
    children_count: Optional[int] = Field(None, ge=1, le=10)
    is_cesarean_or_preterm: Optional[bool] = None
    early_return_date: Optional[date] = None
    lump_sum_period: Optional[str] = Field(None, pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")
    payout_mode: Optional[Literal["COMPANY_ADVANCE", "BHXH_DIRECT"]] = None
    notes: Optional[str] = None


class MaternityClaimStatusUpdate(BaseModel):
    bhxh_claim_status: Literal[
        "DRAFT", "SUBMITTED_TO_BHXH", "BHXH_APPROVED",
        "REIMBURSED_TO_COMPANY", "PAID_TO_EMPLOYEE"
    ]
    bhxh_claim_code: Optional[str] = Field(None, max_length=50)
    notes: Optional[str] = None


class LeaveRequestCreate(BaseModel):
    employee_id: Optional[int] = None
    leave_type_id: int
    start_date: date
    end_date: date
    total_days: Optional[float] = None  # server tự tính, giữ để client cũ không lỗi
    reason: str
    attachment_url: Optional[str] = None
    maternity_details: Optional[MaternityDetailsInput] = None


class LeaveApproveRequest(BaseModel):
    note: Optional[str] = None


class LeaveRejectRequest(BaseModel):
    rejection_reason: str


class LeaveRequestOut(BaseModel):
    request_id: int
    employee_id: int
    employee_code: Optional[str] = None
    employee_name: Optional[str] = None
    store_id: Optional[int] = None
    store_name: Optional[str] = None
    department_name: Optional[str] = None
    position_name: Optional[str] = None
    leave_type_id: int
    leave_type_name: Optional[str] = None
    leave_type_code: Optional[str] = None
    start_date: date
    end_date: date
    total_days: Optional[float] = 0.0
    reason: Optional[str] = None
    status: str = "PENDING"
    attachment_url: Optional[str] = None
    store_manager_id: Optional[int] = None
    store_manager_name: Optional[str] = None
    store_approved_at: Optional[datetime] = None
    store_manager_note: Optional[str] = None
    hr_approver_id: Optional[int] = None
    hr_approver_name: Optional[str] = None
    hr_approved_at: Optional[datetime] = None
    director_approver_id: Optional[int] = None
    director_approver_name: Optional[str] = None
    director_approved_at: Optional[datetime] = None
    rejection_reason: Optional[str] = None
    rejected_by_id: Optional[int] = None
    rejected_by_name: Optional[str] = None
    rejected_by_role: Optional[str] = None
    rejected_at: Optional[datetime] = None
    is_store_manager_request: Optional[bool] = False
    is_hr_or_admin_request: Optional[bool] = False
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


# ===================================================================================
# 8. SALES & PAYROLL SCHEMAS
# ===================================================================================

class SalesRecordCreate(BaseModel):
    employee_id: int
    store_id: int
    salary_period: str = "2026-09"
    phone_revenue: float = 0.0
    laptop_revenue: float = 0.0
    accessory_revenue: float = 0.0
    target_kpi: float = 100000000.0


class SalesRecordOut(SalesRecordCreate):
    sale_record_id: int
    total_revenue: float = 0.0
    kpi_achievement_rate: float = 0.0
    employee_name: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class CalculatePayrollRequest(BaseModel):
    salary_period: str = Field(..., json_schema_extra={"example": "2026-09"})
    employee_id: Optional[int] = None


class PayrollDetailOut(BaseModel):
    detail_id: int
    item_code: str
    item_name: str
    item_type: str
    calculation_formula: Optional[str] = None
    amount: Optional[float] = 0.0
    notes: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class PayrollProjectAllowanceItemOut(BaseModel):
    project_id: int
    project_code: Optional[str] = None
    project_name: str
    project_role: str
    project_role_name: Optional[str] = None
    project_status: Optional[str] = None
    eff_start: Optional[date] = None
    eff_end: Optional[date] = None
    active_days: int = 0
    month_days: int = 0
    tier_pct: int = 0
    monthly_allowance: float = 0
    earned_amount: float = 0


class PayrollOut(BaseModel):
    payroll_id: int
    employee_id: int
    employee_code: Optional[str] = None
    employee_name: Optional[str] = None
    store_name: Optional[str] = None
    position_name: Optional[str] = None
    join_date: Optional[date] = None
    resignation_date: Optional[date] = None
    salary_period: str
    standard_working_days: Optional[float] = 26.0
    actual_working_days: Optional[float] = 0.0
    paid_leave_days: Optional[float] = 0.0
    holiday_paid_days: Optional[float] = 0.0
    unpaid_leave_days: Optional[float] = 0.0
    absent_days: Optional[float] = 0.0
    confirmed_absent_days: Optional[int] = 0
    confirmed_absent_dates: List[str] = Field(default_factory=list)
    pre_join_days: Optional[int] = 0
    post_resign_days: Optional[int] = 0
    daily_standard_hours: Optional[float] = 8.0
    unworked_hours: Optional[float] = 0.0
    time_deduction_amount: Optional[float] = 0.0
    contract_salary: Optional[float] = 0.0
    total_earnings: Optional[float] = 0.0
    total_allowances: Optional[float] = 0.0
    total_bonuses: Optional[float] = 0.0
    total_deductions: Optional[float] = 0.0
    actual_base_salary: Optional[float] = 0.0
    actual_base_salary_formula: Optional[str] = None
    overtime_salary: Optional[float] = 0.0
    position_allowance: Optional[float] = 0.0
    seniority_allowance: Optional[float] = 0.0
    project_allowance: Optional[float] = 0.0
    meal_transport_allowance: Optional[float] = 0.0
    commission_amount: Optional[float] = 0.0
    extra_commission_amount: Optional[float] = 0.0
    bonus_amount: Optional[float] = 0.0
    system_bonus_amount: Optional[float] = 0.0
    extra_bonus_amount: Optional[float] = 0.0
    holiday_bonus: Optional[float] = 0.0
    productivity_bonus: Optional[float] = 0.0
    extra_allowance_amount: Optional[float] = 0.0
    gross_income: Optional[float] = 0.0
    bhxh_amount: Optional[float] = 0.0
    bhyt_amount: Optional[float] = 0.0
    bhtn_amount: Optional[float] = 0.0
    total_insurance: Optional[float] = 0.0
    personal_income_tax: Optional[float] = 0.0
    penalty_deduction: Optional[float] = 0.0
    absent_penalty_deduction: Optional[float] = 0.0
    extra_penalty_amount: Optional[float] = 0.0
    total_deduction: Optional[float] = 0.0
    net_salary: Optional[float] = 0.0
    attendance_actual_days: Optional[int] = 0
    attendance_hours: Optional[float] = 0.0
    attendance_late_minutes: Optional[int] = 0
    attendance_early_minutes: Optional[int] = 0
    attendance_actual_overtime_hours: Optional[float] = 0.0
    attendance_approved_overtime_hours: Optional[float] = 0.0
    manual_addition: Optional[float] = 0.0
    manual_deduction: Optional[float] = 0.0
    adjustment_reason: Optional[str] = None
    payment_status: Optional[str] = "DRAFT"
    payment_date: Optional[date] = None
    maternity_leave_days: Optional[float] = 0.0
    maternity_calendar_days: Optional[float] = 0.0
    maternity_bhxh_benefit: Optional[float] = 0.0
    maternity_bhxh_monthly: Optional[float] = 0.0
    maternity_bhxh_lump_sum: Optional[float] = 0.0
    maternity_bhxh_recovery: Optional[float] = 0.0
    maternity_company_support: Optional[float] = 0.0
    bhxh_payout_mode: Optional[str] = "COMPANY_ADVANCE"
    is_insurance_exempt: Optional[bool] = False
    details: List[PayrollDetailOut] = Field(default_factory=list)
    project_allowance_items: List[PayrollProjectAllowanceItemOut] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class SalesRecordUpdate(BaseModel):
    phone_revenue: Optional[float] = None
    laptop_revenue: Optional[float] = None
    accessory_revenue: Optional[float] = None
    target_kpi: Optional[float] = None


class CommissionOut(BaseModel):
    commission_id: int
    sale_record_id: Optional[int] = None
    employee_id: int
    employee_code: Optional[str] = None
    employee_name: Optional[str] = None
    salary_period: str
    commission_rate: Optional[float] = 1.00
    commission_amount: float = 0.0
    kpi_bonus_amount: float = 0.0
    notes: Optional[str] = None
    phone_revenue: Optional[float] = 0.0
    laptop_revenue: Optional[float] = 0.0
    accessory_revenue: Optional[float] = 0.0
    total_revenue: Optional[float] = 0.0
    kpi_achievement_rate: Optional[float] = 0.0
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class PayrollStatusUpdate(BaseModel):
    payment_status: str = Field(..., json_schema_extra={"example": "CONFIRMED"}, description="DRAFT, CONFIRMED, PAID")
    payment_date: Optional[date] = None


class BatchPayrollStatusRequest(BaseModel):
    salary_period: str = Field(..., json_schema_extra={"example": "2026-09"})
    payment_status: str = Field("CONFIRMED", json_schema_extra={"example": "CONFIRMED"}, description="CONFIRMED or PAID")
    payment_date: Optional[date] = None


class PayrollPeriodReopenRequest(BaseModel):
    salary_period: str = Field(..., pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")
    reason: str = Field(..., min_length=5, max_length=500)


# ===================================================================================
# 9. PROJECT SCHEMAS
# ===================================================================================

class ProjectCreate(BaseModel):
    project_code: str
    project_name: str
    description: Optional[str] = None
    start_date: date
    end_date: Optional[date] = None
    status: Optional[str] = "IN_PROGRESS"
    budget: Optional[float] = 0.0


class ProjectUpdate(BaseModel):
    project_name: Optional[str] = None
    description: Optional[str] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    clear_end_date: Optional[bool] = False
    status: Optional[str] = None
    budget: Optional[float] = None


class ProjectMemberCreate(BaseModel):
    employee_id: int
    project_role: Optional[str] = "MEMBER"
    project_allowance: Optional[float] = 0.0
    joined_date: date
    left_date: Optional[date] = None
    is_active: Optional[bool] = True


class ProjectMemberUpdate(BaseModel):
    project_role: Optional[str] = None
    project_allowance: Optional[float] = None
    joined_date: Optional[date] = None
    left_date: Optional[date] = None
    clear_left_date: Optional[bool] = False
    is_active: Optional[bool] = None


class ProjectMemberOut(BaseModel):
    project_member_id: int
    project_id: int
    employee_id: int
    employee_code: Optional[str] = None
    employee_name: Optional[str] = None
    position_name: Optional[str] = None
    project_role: str = "Thành viên"
    project_allowance: Optional[float] = 0.0
    joined_date: date
    left_date: Optional[date] = None
    is_active: bool = True

    model_config = ConfigDict(from_attributes=True)


class ProjectOut(BaseModel):
    project_id: int
    project_code: str
    project_name: str
    description: Optional[str] = None
    start_date: date
    end_date: Optional[date] = None
    status: str = "IN_PROGRESS"
    budget: Optional[float] = 0.0
    role_allowances: List['ProjectRoleAllowanceOut'] = Field(default_factory=list)
    members: List[ProjectMemberOut] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


# ===================================================================================
# 10. AI CHATBOT SCHEMAS
# ===================================================================================

class CreateLeaveProposalPayload(BaseModel):
    leave_type_id: int
    leave_type_code: str
    leave_type_name: str
    start_date: str
    end_date: str
    total_days: float
    reason: str = Field(..., max_length=500)
    requires_attachment: bool = False
    attachment_url: Optional[str] = Field(None, max_length=1000)


class CancelLeaveProposalPayload(BaseModel):
    request_id: Optional[int] = None
    request_ids: Optional[List[int]] = None
    cancel_all: bool = False
    reason: Optional[str] = Field(None, max_length=500)


class ActionProposal(BaseModel):
    proposal_id: Optional[UUID] = None
    action_type: Literal["create_leave_request", "cancel_leave_request"]
    title: str
    description: str
    payload: Dict[str, Any]
    requires_attachment: bool = False
    attachment_hint: Optional[str] = None


class AIChatbotQuery(BaseModel):
    query: str = Field(..., min_length=1, max_length=1000, description="Nội dung câu hỏi của người dùng")
    user_context: Optional[Dict[str, Any]] = None
    conversation_history: Optional[List[Dict[str, str]]] = Field(default_factory=list)
    thread_id: Optional[str] = Field(None, max_length=100, pattern=r"^[a-zA-Z0-9_\-\.:]+$", description="Mã phiên hội thoại")


class AIChatbotConfirmActionRequest(BaseModel):
    proposal_id: Optional[UUID] = Field(None, description="Mã định danh đề xuất hành động HITL")
    action_type: Literal["create_leave_request", "cancel_leave_request"]
    payload: Optional[Dict[str, Any]] = Field(default_factory=dict)
    confirmed: bool  # Bắt buộc, không có giá trị mặc định
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    reason: Optional[str] = Field(None, max_length=500)
    attachment_url: Optional[str] = Field(None, max_length=1000)
    thread_id: Optional[str] = Field(None, max_length=100, pattern=r"^[a-zA-Z0-9_\-\.:]+$")

    @field_validator("attachment_url")
    @classmethod
    def validate_attachment_url(cls, v: Optional[str]) -> Optional[str]:
        if not v:
            return None
        v_strip = v.strip()
        if not v_strip.startswith("https://"):
            raise ValueError("Đường dẫn minh chứng (attachment_url) bắt buộc phải sử dụng giao thức HTTPS an toàn (bắt đầu bằng https://)")
        return v_strip


class AIChatbotResponse(BaseModel):
    answer: str
    sources: List[str] = Field(default_factory=list)
    confidence: float = 0.95
    tools_used: List[str] = Field(default_factory=list)
    action_proposal: Optional[ActionProposal] = None
    requires_action: bool = False
    thread_id: Optional[str] = None





# ===================================================================================
# 11. PROJECT ROLES & ROLE ALLOWANCE SCHEMAS
# ===================================================================================

class ProjectRoleOut(BaseModel):
    role_code: str
    role_name: str
    description: Optional[str] = None
    display_order: Optional[int] = 1
    is_active: Optional[bool] = True
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class ProjectRoleCreate(BaseModel):
    role_code: str = Field(..., pattern=r"^[A-Z0-9_]{3,50}$", description="Mã vai trò in hoa (VD: PROJECT_LEAD)")
    role_name: str = Field(..., min_length=2, max_length=100)
    description: Optional[str] = None
    display_order: Optional[int] = 1


class ProjectRoleAllowanceCreate(BaseModel):
    role_code: str
    allowance_amount: float = Field(ge=0, description="Mức tiền phụ cấp cho vai trò này trong dự án")
    notes: Optional[str] = None


class ProjectRoleAllowanceOut(BaseModel):
    id: int
    project_id: int
    role_code: str
    role_name: Optional[str] = None
    allowance_amount: float
    notes: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


# ===================================================================================
# 12. SALARY POLICY & PERIOD BONUS SCHEMAS
# ===================================================================================

class PayrollPolicySettingOut(BaseModel):
    setting_id: int
    setting_key: str
    setting_name: str
    setting_group: str
    numeric_value: float
    unit: Optional[str] = "VND"
    description: Optional[str] = None
    is_active: bool = True
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class PayrollPolicySettingUpdate(BaseModel):
    numeric_value: float = Field(..., ge=0, allow_inf_nan=False, description="Giá trị tham số mới")
    description: Optional[str] = None

class PositionAllowanceOut(BaseModel):
    position_id: int
    position_name: str
    position_allowance: float
    position_coefficient: Optional[float] = 1.0

    model_config = ConfigDict(from_attributes=True)


class PositionAllowanceUpdate(BaseModel):
    position_allowance: float = Field(..., ge=0, description="Định mức phụ cấp chức vụ mới (VNĐ)")
    position_coefficient: Optional[float] = Field(None, ge=0.5, description="Hệ số chức vụ")



class PayrollPeriodBonusCreate(BaseModel):
    salary_period: str = Field(..., pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$", description="Kỳ lương 'YYYY-MM'")
    bonus_code: str = Field(..., pattern=r"^[A-Z0-9_]{3,50}$", description="Mã thưởng (VD: TET_BONUS)")
    bonus_name: str = Field(..., min_length=3, max_length=150)
    calculation_type: str = Field("COEFFICIENT", pattern=r"^(FIXED_AMOUNT|COEFFICIENT|CONTRACT_SALARY)$")
    base_amount: float = Field(ge=0, description="Số tiền cơ sở làm căn cứ tính thưởng")
    applies_to: Optional[str] = "ALL"
    is_recurring: Optional[bool] = False


class PayrollPeriodBonusUpdate(BaseModel):
    bonus_name: Optional[str] = None
    calculation_type: Optional[str] = None
    base_amount: Optional[float] = None
    applies_to: Optional[str] = None
    is_recurring: Optional[bool] = None
    is_active: Optional[bool] = None


class PayrollPeriodBonusOut(BaseModel):
    bonus_id: int
    salary_period: str
    bonus_code: str
    bonus_name: str
    calculation_type: str
    base_amount: float
    applies_to: Optional[str] = "ALL"
    is_recurring: Optional[bool] = False
    is_active: bool = True
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


# ===================================================================================
# 8.1. PUBLIC HOLIDAYS & FLEXIBLE STANDARD DAYS SCHEMAS
# ===================================================================================

class PublicHolidayCreate(BaseModel):
    holiday_date: date
    holiday_name: str = Field(..., min_length=2, max_length=150)
    notes: Optional[str] = Field(None, max_length=255)


class PublicHolidayUpdate(BaseModel):
    holiday_date: Optional[date] = None
    holiday_name: Optional[str] = Field(None, min_length=2, max_length=150)
    notes: Optional[str] = Field(None, max_length=255)


class PublicHolidayOut(BaseModel):
    holiday_id: int
    holiday_date: date
    holiday_name: str
    notes: Optional[str] = None
    created_by: Optional[int] = None
    created_at: Optional[datetime] = None
    warning: Optional[str] = None
    adjusted_leaves_count: Optional[int] = None

    model_config = ConfigDict(from_attributes=True)


class PayrollPeriodOverrideCreate(BaseModel):
    override_working_days: float = Field(..., gt=0, le=31.0)
    reason: Optional[str] = Field(None, max_length=255)


class PayrollPeriodWorkingDaysOut(BaseModel):
    salary_period: str
    calendar_days: int
    sundays_count: int
    holidays_count: int
    auto_standard_days: float
    manual_standard_days: Optional[float] = None
    locked_standard_days: Optional[float] = None
    applied_standard_days: float
    is_manual_override: bool
    is_locked: bool
    reason: Optional[str] = None
    updated_at: Optional[datetime] = None
    is_sync_needed: bool = False
    draft_standard_days: Optional[float] = None

    model_config = ConfigDict(from_attributes=True)
