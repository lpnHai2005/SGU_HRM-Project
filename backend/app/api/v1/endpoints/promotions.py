"""API đề xuất thăng chức / điều chuyển / giáng chức và phụ lục hợp đồng.

Luồng, quy tắc và lý do thiết kế: docs/specs/TECHZONE_PROMOTION_WORKFLOW.md
Logic nghiệp vụ nằm ở app/core/promotion_service.py.
"""
import io
from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_roles
from app.core import promotion_service as svc
from app.core.amendment_pdf import generate_amendment_pdf
from app.core.attendance import local_now
from app.core.company import get_company_profile
from app.core.database import get_db
from app.core.storage import upload_file_to_storage

router = APIRouter()
amendments_router = APIRouter()

HR_OR_DIRECTOR = ["HR_MANAGER", "DIRECTOR"]
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
ATTACHMENT_TYPES = {"application/pdf", "image/jpeg", "image/png"}


class PromotionRequestCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    employee_id: int
    new_position_id: int
    new_department_id: Optional[int] = None
    new_store_id: Optional[int] = None
    new_basic_salary: Optional[Decimal] = Field(None, ge=0, le=Decimal("1000000000000"))
    new_insurance_salary: Optional[Decimal] = Field(None, ge=0, le=Decimal("1000000000000"))
    effective_date: Optional[date] = None
    appointment_date: Optional[date] = None
    transfer_date: Optional[date] = None
    decision_number: str = Field(..., min_length=1, max_length=svc.MAX_DECISION_LEN)
    reason: str = Field(..., min_length=1, max_length=svc.MAX_REASON_LEN)
    attachment_url: Optional[str] = Field(None, max_length=500)


class PromotionReject(BaseModel):
    reason: str = Field(..., min_length=1, max_length=1000)


class PromotionCancel(BaseModel):
    reason: Optional[str] = Field(None, max_length=1000)


class AmendmentActivate(BaseModel):
    signed_date: Optional[date] = None


REQUEST_SELECT = """
    SELECT r.request_id, r.employee_id, e.employee_code, e.full_name AS employee_name,
           r.contract_id, c.contract_number, r.request_type, r.status, r.effective_date, r.appointment_date,
           r.decision_number, r.reason, r.attachment_url,
           r.old_position_id, op.position_name AS old_position_name,
           r.new_position_id, np.position_name AS new_position_name,
           r.old_department_id, od.department_name AS old_department_name,
           r.new_department_id, nd.department_name AS new_department_name,
           r.old_store_id, os.store_name AS old_store_name,
           r.new_store_id, ns.store_name AS new_store_name,
           r.old_basic_salary, r.new_basic_salary, r.new_insurance_salary,
           r.requested_by, COALESCE(rue.full_name, ru.username) AS requested_by_name, r.requested_at,
           r.reviewed_by, COALESCE(vue.full_name, vu.username) AS reviewed_by_name, r.reviewed_at,
           r.rejection_reason, r.cancel_reason, r.applied_at,
           a.amendment_id, a.amendment_number, a.status AS amendment_status, a.file_url AS amendment_file_url
    FROM promotion_requests r
    JOIN employees e ON e.employee_id = r.employee_id
    JOIN contracts c ON c.contract_id = r.contract_id
    LEFT JOIN positions op ON op.position_id = r.old_position_id
    LEFT JOIN positions np ON np.position_id = r.new_position_id
    LEFT JOIN departments od ON od.department_id = r.old_department_id
    LEFT JOIN departments nd ON nd.department_id = r.new_department_id
    LEFT JOIN stores os ON os.store_id = r.old_store_id
    LEFT JOIN stores ns ON ns.store_id = r.new_store_id
    LEFT JOIN users ru ON ru.user_id = r.requested_by
    LEFT JOIN employees rue ON rue.employee_id = ru.employee_id
    LEFT JOIN users vu ON vu.user_id = r.reviewed_by
    LEFT JOIN employees vue ON vue.employee_id = vu.employee_id
    LEFT JOIN LATERAL (
        SELECT amendment_id, amendment_number, status, file_url
        FROM contract_amendments
        WHERE promotion_request_id = r.request_id AND status <> 'CANCELLED'
        ORDER BY amendment_id DESC LIMIT 1
    ) a ON TRUE
"""


async def _read_upload(file: UploadFile, allowed: set) -> bytes:
    if file.content_type not in allowed:
        raise HTTPException(status_code=400, detail="Định dạng file không được hỗ trợ")
    content = await file.read()
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=400, detail="File không được quá 10MB")
    return content


# ===================================================================================
# Đề xuất thăng chức / điều chuyển / giáng chức
# ===================================================================================

@router.get("", summary="Danh sách đề xuất thăng chức / điều chuyển")
async def list_requests(
    status: Optional[str] = Query(None, description="PENDING, APPROVED, SIGNED, APPLIED, REJECTED, CANCELLED"),
    employee_id: Optional[int] = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(require_roles(HR_OR_DIRECTOR)),
    db: AsyncSession = Depends(get_db),
):
    where, params = [], {"limit": limit, "offset": offset}
    if status:
        where.append("r.status = :status")
        params["status"] = status.upper()
    if employee_id:
        where.append("r.employee_id = :employee_id")
        params["employee_id"] = employee_id
    sql = REQUEST_SELECT + (" WHERE " + " AND ".join(where) if where else "") + \
        " ORDER BY r.requested_at DESC, r.request_id DESC LIMIT :limit OFFSET :offset"
    rows = (await db.execute(text(sql), params)).mappings().all()
    return [dict(r) for r in rows]


@router.get("/eligibility/{employee_id}", summary="Điều kiện đề xuất của nhân viên, hợp đồng hiện hành và khung lương")
async def get_eligibility(
    employee_id: int,
    effective_date: Optional[date] = None,
    current_user: dict = Depends(require_roles(HR_OR_DIRECTOR)),
    db: AsyncSession = Depends(get_db),
):
    return await svc.describe_eligibility(db, current_user, employee_id, effective_date)


@router.post("/attachments", summary="Tải file đính kèm đề xuất (biên bản đồng ý, quyết định...)")
async def upload_attachment(
    file: UploadFile = File(...),
    current_user: dict = Depends(require_roles(HR_OR_DIRECTOR)),
):
    content = await _read_upload(file, ATTACHMENT_TYPES)
    url = await upload_file_to_storage(
        content=content, filename=file.filename or "promotion_attachment.pdf",
        folder="promotions", content_type=file.content_type,
    )
    return {"file_url": url}


@router.post("", summary="Lập đề xuất thăng chức / điều chuyển / giáng chức")
async def create_request(
    body: PromotionRequestCreate,
    current_user: dict = Depends(require_roles(HR_OR_DIRECTOR)),
    db: AsyncSession = Depends(get_db),
):
    return await svc.create_request(db, current_user, body.model_dump())


@router.post("/cron/apply", summary="Áp dụng các đề xuất đã ký và tới ngày hiệu lực (cron / chạy tay)")
async def apply_due(
    current_user: dict = Depends(require_roles(HR_OR_DIRECTOR)),
    db: AsyncSession = Depends(get_db),
):
    results = await svc.apply_due_requests(db)
    return {"processed": len(results), "applied": sum(1 for r in results if r.get("applied")), "results": results}


@router.get("/{request_id}", summary="Chi tiết đề xuất")
async def get_request(
    request_id: int,
    current_user: dict = Depends(require_roles(HR_OR_DIRECTOR)),
    db: AsyncSession = Depends(get_db),
):
    row = (await db.execute(text(REQUEST_SELECT + " WHERE r.request_id = :id"), {"id": request_id})).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Không tìm thấy đề xuất")
    return dict(row)


@router.post("/{request_id}/approve", summary="Giám đốc duyệt đề xuất (sinh phụ lục nháp)")
async def approve_request(
    request_id: int,
    current_user: dict = Depends(require_roles(["DIRECTOR"])),
    db: AsyncSession = Depends(get_db),
):
    return await svc.approve_request(db, current_user, request_id)


@router.post("/{request_id}/reject", summary="Giám đốc từ chối đề xuất")
async def reject_request(
    request_id: int,
    body: PromotionReject,
    current_user: dict = Depends(require_roles(["DIRECTOR"])),
    db: AsyncSession = Depends(get_db),
):
    return await svc.reject_request(db, current_user, request_id, body.reason)


@router.post("/{request_id}/cancel", summary="Huỷ đề xuất khi chưa ký phụ lục")
async def cancel_request(
    request_id: int,
    body: Optional[PromotionCancel] = None,
    current_user: dict = Depends(require_roles(HR_OR_DIRECTOR)),
    db: AsyncSession = Depends(get_db),
):
    return await svc.cancel_request(db, current_user, request_id, body.reason if body else None)


# ===================================================================================
# Phụ lục hợp đồng (mount tại /contracts)
# ===================================================================================

@amendments_router.get("/{contract_id}/amendments", summary="Danh sách phụ lục của hợp đồng")
async def list_amendments(
    contract_id: int,
    applied_only: bool = False,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    owner = (await db.execute(text("SELECT employee_id FROM contracts WHERE contract_id = :id"),
                              {"id": contract_id})).scalar()
    if owner is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy hợp đồng")
    if not set(current_user.get("roles", [])) & set(HR_OR_DIRECTOR) and owner != current_user.get("employee_id"):
        raise HTTPException(status_code=403, detail="Không có quyền xem phụ lục của hợp đồng này")
    rows = (await db.execute(text("""
        SELECT a.amendment_id, a.amendment_number, a.contract_id, a.promotion_request_id, r.request_type,
               r.decision_number, a.position_id, p.position_name, a.department_id, d.department_name,
               a.store_id, s.store_name, a.basic_salary, a.insurance_salary, a.effective_date,
               a.status, a.file_url, a.signed_date, a.created_at, a.activated_at
        FROM contract_amendments a
        LEFT JOIN promotion_requests r ON r.request_id = a.promotion_request_id
        LEFT JOIN positions p ON p.position_id = a.position_id
        LEFT JOIN departments d ON d.department_id = a.department_id
        LEFT JOIN stores s ON s.store_id = a.store_id
        WHERE a.contract_id = :id
          AND (NOT :applied_only OR (
              a.status = 'ACTIVE' AND (
                  r.status = 'APPLIED'
                  OR (a.promotion_request_id IS NULL AND a.effective_date <= :today)
              )
          ))
        ORDER BY a.effective_date DESC, a.amendment_id DESC
    """), {"id": contract_id, "applied_only": applied_only, "today": local_now().date()})).mappings().all()
    return [dict(r) for r in rows]


@amendments_router.post("/amendments/{amendment_id}/file", summary="Tải bản phụ lục đã ký")
async def upload_amendment_file(
    amendment_id: int,
    file: UploadFile = File(...),
    current_user: dict = Depends(require_roles(HR_OR_DIRECTOR)),
    db: AsyncSession = Depends(get_db),
):
    content = await _read_upload(file, {"application/pdf"})
    url = await upload_file_to_storage(
        content=content, filename=file.filename or f"amendment_{amendment_id}.pdf",
        folder="contract_amendments", content_type="application/pdf",
    )
    await svc.set_amendment_file(db, current_user, amendment_id, url)
    return {"message": "Tải phụ lục đã ký thành công", "file_url": url}


@amendments_router.post("/amendments/{amendment_id}/activate", summary="Kích hoạt phụ lục (cần bản đã ký)")
async def activate_amendment(
    amendment_id: int,
    body: Optional[AmendmentActivate] = None,
    current_user: dict = Depends(require_roles(HR_OR_DIRECTOR)),
    db: AsyncSession = Depends(get_db),
):
    return await svc.activate_amendment(db, current_user, amendment_id, body.signed_date if body else None)


@amendments_router.get("/amendments/{amendment_id}/pdf", summary="Xem / in phụ lục hợp đồng (PDF sinh tự động để ký)")
async def download_amendment_pdf(
    amendment_id: int,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    am = (await db.execute(text("""
        SELECT a.amendment_id, a.amendment_number, a.contract_id, a.position_id, a.department_id, a.store_id,
               a.basic_salary, a.insurance_salary, a.effective_date, a.signed_date,
               c.contract_number, c.signed_date AS contract_signed_date, c.start_date AS contract_start_date,
               c.employee_id, r.decision_number, r.old_position_id, r.old_department_id, r.old_store_id,
               r.old_basic_salary, r.appointment_date,
               (SELECT t.insurance_salary FROM public.fn_contract_effective_terms(a.contract_id, a.effective_date - 1) t) AS old_insurance_salary,
               np.position_name AS new_position_name, nd.department_name AS new_department_name, ns.store_name AS new_store_name,
               op.position_name AS old_position_name, od.department_name AS old_department_name, os.store_name AS old_store_name
        FROM contract_amendments a
        JOIN contracts c ON c.contract_id = a.contract_id
        LEFT JOIN promotion_requests r ON r.request_id = a.promotion_request_id
        LEFT JOIN positions np ON np.position_id = a.position_id
        LEFT JOIN departments nd ON nd.department_id = a.department_id
        LEFT JOIN stores ns ON ns.store_id = a.store_id
        LEFT JOIN positions op ON op.position_id = r.old_position_id
        LEFT JOIN departments od ON od.department_id = r.old_department_id
        LEFT JOIN stores os ON os.store_id = r.old_store_id
        WHERE a.amendment_id = :id
    """), {"id": amendment_id})).mappings().first()
    if not am:
        raise HTTPException(status_code=404, detail="Không tìm thấy phụ lục")
    if not set(current_user.get("roles", [])) & set(HR_OR_DIRECTOR) and am["employee_id"] != current_user.get("employee_id"):
        raise HTTPException(status_code=403, detail="Không có quyền xem phụ lục này")

    employee = (await db.execute(text("""
        SELECT employee_code, full_name, identity_card, permanent_address FROM employees WHERE employee_id = :id
    """), {"id": am["employee_id"]})).mappings().first()
    from app.api.v1.endpoints.contracts import _get_contract_signer
    company = {**await get_company_profile(db), **await _get_contract_signer(db)}
    amendment = {
        "amendment_number": am["amendment_number"], "effective_date": am["effective_date"], "signed_date": am["signed_date"],
        "appointment_date": am["appointment_date"],
        "decision_number": am["decision_number"],
        "position_id": am["position_id"], "position_name": am["new_position_name"],
        "department_id": am["department_id"], "department_name": am["new_department_name"],
        "store_id": am["store_id"], "store_name": am["new_store_name"],
        "basic_salary": am["basic_salary"], "insurance_salary": am["insurance_salary"],
    }
    old_terms = {
        "position_name": am["old_position_name"], "department_name": am["old_department_name"],
        "store_name": am["old_store_name"], "basic_salary": am["old_basic_salary"],
        "insurance_salary": am["old_insurance_salary"],
    }
    contract = {"contract_number": am["contract_number"],
                "signed_date": am["contract_signed_date"], "start_date": am["contract_start_date"]}
    pdf = generate_amendment_pdf(amendment, contract, dict(employee), old_terms, company)
    return StreamingResponse(
        io.BytesIO(pdf), media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{am["amendment_number"]}.pdf"'},
    )
