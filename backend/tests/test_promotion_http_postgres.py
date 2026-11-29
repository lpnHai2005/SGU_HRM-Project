"""Tầng HTTP của quy trình thăng chức (route, phân quyền, JSON, thông báo, PDF, upload) qua ASGI.

Người dùng được giả lập bằng dependency override (không cần mật khẩu / token); upload file được giả để không ghi ra
ngoài DB. Hạ tầng và cách chạy: tests/promotion_pg.py.
"""
import asyncio
from unittest import mock

import httpx
import pytest

from app.api.deps import get_current_user
from app.core.database import get_db
from promotion_pg import (
    Checks, NoFixture, load_fixtures, session_scope, validated_async_url,
)

STAFF = {"user_id": 999999, "employee_id": 999999, "roles": ["EMPLOYEE"], "permissions": []}


async def scenario_http(db, fx, c: Checks):
    from app.api.v1.endpoints import promotions as promo_api
    from app.main import app

    current = {}

    async def override_db():
        yield db

    async def override_user():
        return current["user"]

    async def fake_upload(content, filename, folder="general", content_type="application/octet-stream"):
        return f"/uploads/{folder}/fake-{filename}"

    A = fx.a["employee_id"]
    hr = {**fx.HR, "permissions": []}
    director = {**fx.DIRECTOR, "permissions": []}
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    try:
        with mock.patch.object(promo_api, "upload_file_to_storage", fake_upload):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                async def call(user, method, url, **kw):
                    current["user"] = user
                    return await client.request(method, "/api/v1" + url, **kw)

                r = await call(STAFF, "GET", "/promotions")
                c.check("Nhân viên thường không xem được danh sách (403)", r.status_code == 403, r.status_code)
                r = await call(hr, "GET", "/promotions?limit=5")
                c.check("HR xem danh sách đề xuất (200, mảng JSON)", r.status_code == 200 and isinstance(r.json(), list), r.text[:200])
                r = await call(hr, "GET", f"/promotions/eligibility/{A}")
                j = r.json() if r.status_code == 200 else {}
                c.check("Eligibility trả JSON đủ trường",
                        r.status_code == 200 and j.get("can_change_position") and j.get("positions") and j.get("min_effective_date") == str(fx.eff1), r.text[:200])
                c.check("Eligibility kèm danh mục phòng ban và chức vụ thuộc phòng ban",
                        any(d.get("position_ids") for d in j.get("departments", [])) and all("is_store_role" in p for p in j.get("positions", [])), r.text[:200])
                r = await call(hr, "POST", "/employees/promotions", json={})
                c.check("Endpoint thăng chức trực tiếp cũ trả 410", r.status_code == 410, r.status_code)
                r = await call(hr, "POST", f"/employees/{A}/promote?new_position_id={fx.new_position}")
                c.check("Endpoint /employees/{id}/promote cũ trả 410", r.status_code == 410, r.status_code)

                payload = dict(employee_id=A, new_position_id=fx.new_position, new_basic_salary=float(fx.raise_salary),
                               effective_date=str(fx.eff1), decision_number=fx.decision("QD-HTTP"), reason="Kiểm thử HTTP")
                r = await call(hr, "POST", "/promotions", json={**payload, "decision_number": ""})
                c.check("Body thiếu số quyết định bị chặn (422)", r.status_code == 422, r.status_code)
                r = await call(hr, "POST", "/promotions", json={**payload, "effective_date": str(fx.eff1.replace(day=2))})
                c.check("Ngày hiệu lực không phải ngày 1 bị chặn (422)", r.status_code == 422, r.status_code)
                r = await call(hr, "POST", "/promotions", json=payload)
                created = r.json() if r.status_code == 200 else {}
                c.check("HR tạo đề xuất (200, PENDING)", r.status_code == 200 and created.get("status") == "PENDING", r.text[:200])
                rid = created.get("request_id")

                r = await call(director, "GET", "/operations/notifications")
                notes = [n for n in (r.json() if r.status_code == 200 else []) if n["id"].startswith(f"promotion-{rid}-")]
                c.check("Giám đốc nhận thông báo đề xuất chờ duyệt",
                        len(notes) == 1 and notes[0]["href"] == "/promotions" and notes[0]["tone"] == "warning", notes or r.text[:200])
                r = await call(hr, "GET", "/operations/notifications")
                c.check("HR chưa có thông báo cho đề xuất đang chờ",
                        r.status_code == 200 and not [n for n in r.json() if n["id"].startswith(f"promotion-{rid}-")])

                d = (await call(hr, "GET", f"/promotions/{rid}")).json()
                c.check("Chi tiết đề xuất: lương là số, ngày là chuỗi ISO, có tên",
                        isinstance(d.get("new_basic_salary"), (int, float)) and d.get("effective_date") == str(fx.eff1)
                        and d.get("employee_name") and d.get("new_position_name"), str(d)[:300])
                r = await call(hr, "POST", f"/promotions/{rid}/approve")
                c.check("HR duyệt bị chặn (403)", r.status_code == 403, r.status_code)
                r = await call(director, "POST", f"/promotions/{rid}/reject", json={"reason": ""})
                c.check("Từ chối thiếu lý do bị chặn (422)", r.status_code == 422, r.status_code)
                r = await call(director, "POST", f"/promotions/{rid}/approve")
                c.check("Giám đốc duyệt (200, có phụ lục)", r.status_code == 200 and r.json().get("amendment", {}).get("amendment_number"), r.text[:200])
                r = await call(hr, "GET", "/operations/notifications")
                c.check("HR nhận thông báo đề xuất đã duyệt",
                        any(n["id"] == f"promotion-{rid}-APPROVED" for n in (r.json() if r.status_code == 200 else [])))

                amendment_id = (await call(hr, "GET", f"/promotions/{rid}")).json()["amendment_id"]
                r = await call(hr, "GET", f"/contracts/amendments/{amendment_id}/pdf")
                c.check("PDF phụ lục tải được",
                        r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content.startswith(b"%PDF"), (r.status_code, r.headers.get("content-type")))
                r = await call(STAFF, "GET", f"/contracts/amendments/{amendment_id}/pdf")
                c.check("Nhân viên khác không tải được PDF phụ lục (403)", r.status_code == 403, r.status_code)
                r = await call(hr, "POST", f"/contracts/amendments/{amendment_id}/activate")
                c.check("Kích hoạt khi chưa có bản ký bị chặn (422)", r.status_code == 422, r.status_code)
                r = await call(hr, "POST", f"/contracts/amendments/{amendment_id}/file", files={"file": ("pl.txt", b"x", "text/plain")})
                c.check("Upload bản ký sai định dạng bị chặn (400)", r.status_code == 400, r.status_code)
                r = await call(hr, "POST", f"/contracts/amendments/{amendment_id}/file", files={"file": ("pl.pdf", b"%PDF-1.4 test", "application/pdf")})
                c.check("Upload bản ký PDF (200)", r.status_code == 200 and r.json().get("file_url", "").startswith("/uploads/"), r.text[:200])
                r = await call(hr, "POST", f"/contracts/amendments/{amendment_id}/activate", json={})
                c.check("Kích hoạt phụ lục (200, ACTIVE)", r.status_code == 200 and r.json().get("status") == "ACTIVE", r.text[:200])
                r = await call(hr, "GET", f"/contracts/{fx.a['contract_id']}/amendments")
                c.check("Danh sách phụ lục của hợp đồng",
                        any(a["amendment_id"] == amendment_id and a["status"] == "ACTIVE" for a in (r.json() if r.status_code == 200 else [])), r.text[:200])
                r = await call(STAFF, "GET", f"/contracts/{fx.a['contract_id']}/amendments")
                c.check("Nhân viên khác không xem phụ lục của hợp đồng người khác (403)", r.status_code == 403, r.status_code)
                r = await call(hr, "GET", "/promotions?status=SIGNED")
                c.check("Lọc theo trạng thái SIGNED", r.status_code == 200 and any(x["request_id"] == rid for x in r.json()))
                r = await call(hr, "POST", f"/promotions/{rid}/cancel", json={})
                c.check("Đề xuất đã ký không huỷ được (409)", r.status_code == 409, r.status_code)
                r = await call(hr, "POST", "/promotions/attachments", files={"file": ("bb.pdf", b"%PDF-1.4", "application/pdf")})
                c.check("Upload file đính kèm đề xuất", r.status_code == 200 and "file_url" in r.json(), r.text[:200])
                r = await call(hr, "POST", "/promotions/attachments", files={"file": ("bb.exe", b"MZ", "application/octet-stream")})
                c.check("Upload file đính kèm sai định dạng bị chặn (400)", r.status_code == 400, r.status_code)
                r = await call(hr, "POST", "/promotions/cron/apply")
                c.check("Cron áp dụng thủ công chạy được", r.status_code == 200 and "processed" in r.json(), r.text[:200])

                # ---- danh mục chức vụ & phòng ban: HR chỉ xem / sửa khung lương, Giám đốc mới thêm / đổi ----
                r = await call(STAFF, "GET", "/catalog/positions")
                c.check("Nhân viên thường không xem được danh mục (403)", r.status_code == 403, r.status_code)
                r = await call(hr, "GET", "/catalog/positions")
                row0 = (r.json() or [{}])[0] if r.status_code == 200 else {}
                c.check("HR xem danh mục chức vụ (200, có role mặc định và trạng thái)",
                        r.status_code == 200 and {"default_role_code", "is_active", "role_mismatch_count"} <= set(row0), r.text[:200])
                r = await call(hr, "GET", "/catalog/roles")
                c.check("HR xem danh sách role chọn được (200)", r.status_code == 200 and len(r.json()) == 3, r.text[:200])
                new_position = dict(position_code="HTTP_T1", position_name="Chức vụ thử HTTP", is_store_role=False,
                                    base_salary_min=1000000, base_salary_max=2000000, default_role_code="EMPLOYEE")
                r = await call(hr, "POST", "/catalog/positions", json=new_position)
                c.check("HR không thêm được chức vụ (403)", r.status_code == 403, r.status_code)
                r = await call(hr, "POST", "/catalog/departments", json=dict(department_code="HTTP_D1", department_name="Phòng thử HTTP"))
                c.check("HR không thêm được phòng ban (403)", r.status_code == 403, r.status_code)
                r = await call(hr, "PUT", f"/catalog/positions/{fx.new_position}", json=dict(default_role_code="HR_MANAGER"))
                c.check("HR không đổi được role mặc định (403)", r.status_code == 403, r.status_code)
                r = await call(hr, "PUT", f"/catalog/departments/{fx.other_dept}", json=dict(is_active=False))
                c.check("HR không ngừng sử dụng được phòng ban (403)", r.status_code == 403, r.status_code)
                r = await call(director, "POST", "/catalog/positions", json={**new_position, "default_role_code": "ADMIN"})
                c.check("Giám đốc chọn role ADMIN bị chặn (422)", r.status_code == 422, r.status_code)
                r = await call(director, "POST", "/catalog/positions", json=new_position)
                made = r.json() if r.status_code == 201 else {}
                c.check("Giám đốc thêm chức vụ (201)", r.status_code == 201 and made.get("position_code") == "HTTP_T1", r.text[:200])
                r = await call(director, "POST", "/catalog/positions", json=new_position)
                c.check("Thêm trùng mã chức vụ (409)", r.status_code == 409, r.status_code)
                r = await call(director, "PUT", f"/catalog/positions/{made.get('position_id', 0)}", json=dict(default_role_code="STORE_MANAGER"))
                c.check("Giám đốc đổi role mặc định (200)", r.status_code == 200 and r.json().get("default_role_code") == "STORE_MANAGER", r.text[:200])
                r = await call(director, "POST", "/catalog/departments", json=dict(department_code="HTTP_D1", department_name="Phòng thử HTTP"))
                c.check("Giám đốc thêm phòng ban (201)", r.status_code == 201 and r.json().get("is_active") is True, r.text[:200])
                r = await call(hr, "PUT", f"/catalog/positions/{fx.new_position}/salary-band",
                               json=dict(base_salary_min=1000000, base_salary_max=900000))
                c.check("Khung lương min lớn hơn max bị chặn (422)", r.status_code == 422, r.status_code)
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)


async def run_scenario(async_url):
    async with session_scope(async_url) as db:
        fx = await load_fixtures(db)
        checks = Checks()
        await scenario_http(db, fx, checks)
        return checks


def test_promotion_http_api():
    url = validated_async_url()
    try:
        checks = asyncio.run(run_scenario(url))
    except NoFixture as exc:
        pytest.skip(str(exc))
    assert not checks.failures(), "\n".join(checks.failures())
