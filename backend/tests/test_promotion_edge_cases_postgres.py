"""Ca biên của quy trình thăng chức / điều chuyển trên PostgreSQL thật (xem tests/promotion_pg.py để biết cách chạy).

- scenario_eligibility: mọi lý do không đủ điều kiện, khung lương, số quyết định, dữ liệu sai.
- scenario_window: duyệt / ký chỉ trong tháng hiệu lực; ký trong tháng hiệu lực thì áp dụng ngay.
- scenario_catalog: ràng buộc phòng ban - chức vụ - cửa hàng (chọn phòng ban trước, chức vụ thuộc phòng ban).
- scenario_catalog_admin: trang danh mục (sửa khung lương, gán chức vụ cho phòng ban, quyền, cảnh báo, nhật ký).
- scenario_employee_create: thêm nhân viên mới theo cùng ràng buộc phòng ban - chức vụ - cửa hàng - khung lương.
- scenario_apply: áp dụng lúc đến hạn (nghỉ việc, trùng cửa hàng trưởng, hạ cấp cửa hàng trưởng, điều chuyển).
"""
import asyncio
from datetime import timedelta

import pytest
from sqlalchemy import text

from app.core import promotion_service as svc
from promotion_pg import (
    Checks, NoFixture, bypass_contract_lock, drive, load_fixtures, roles_of, row, scalar,
    session_scope, validated_async_url,
)


async def scenario_eligibility(db, fx, c: Checks):
    a, hr = fx.a, fx.HR
    A = a["employee_id"]

    async def attempt(**kw):
        return await c.outcome(svc.create_request(db, hr, fx.payload(**kw), fx.today))

    async def set_status(status):
        await db.execute(text("UPDATE employees SET employment_status = :s WHERE employee_id = :e"), {"s": status, "e": A})

    # ---- trạng thái nhân viên ----
    for status in ("RESIGNED", "TERMINATED"):
        await set_status(status)
        code, detail = await attempt()
        c.check(f"Nhân viên {status} bị chặn", code == 409 and "nghỉ việc" in str(detail), (code, detail))
    await set_status("ACTIVE")

    # ---- hợp đồng ----
    await db.execute(text("UPDATE contracts SET status = 'DRAFT' WHERE contract_id = :c"), {"c": a["contract_id"]})
    code, detail = await attempt()
    c.check("Hợp đồng chỉ ở trạng thái DRAFT bị chặn", code == 409 and "hợp đồng" in str(detail).lower(), (code, detail))
    await db.execute(text("UPDATE contracts SET status = 'ACTIVE' WHERE contract_id = :c"), {"c": a["contract_id"]})

    old_end = await scalar(db, "SELECT end_date FROM contracts WHERE contract_id = :c", c=a["contract_id"])
    await bypass_contract_lock(db, "UPDATE contracts SET end_date = :d WHERE contract_id = :c", d=fx.eff1 - timedelta(days=1), c=a["contract_id"])
    code, detail = await attempt()
    c.check("Hợp đồng hết hạn trước ngày hiệu lực bị chặn", code == 409 and "hết hạn" in str(detail), (code, detail))
    await bypass_contract_lock(db, "UPDATE contracts SET end_date = :d WHERE contract_id = :c", d=old_end, c=a["contract_id"])

    code, _ = await c.outcome(svc.create_request(db, hr, fx.payload(employee_id=999999999), fx.today))
    c.check("Nhân viên không tồn tại -> 404", code == 404, code)

    # ---- đơn thôi việc ----
    resign = dict(e=A, c=a["contract_id"], u=hr["user_id"])
    await db.execute(text("""INSERT INTO resignation_requests (employee_id, contract_id, submitted_date, requested_last_working_date, reason, created_by, status)
                             VALUES (:e, :c, :t, :t, 'thử', :u, 'PENDING')"""), {**resign, "t": fx.today})
    code, detail = await attempt()
    c.check("Đơn thôi việc đang chờ bị chặn", code == 409 and "thôi việc" in str(detail), (code, detail))
    await db.execute(text("UPDATE resignation_requests SET status = 'APPROVED', approved_last_working_date = :d WHERE employee_id = :e"),
                     {"d": fx.today + timedelta(days=20), "e": A})
    code, detail = await attempt()
    c.check("Đơn thôi việc đã duyệt, chưa tới ngày nghỉ bị chặn", code == 409, (code, detail))
    await db.execute(text("UPDATE resignation_requests SET approved_last_working_date = :d WHERE employee_id = :e"),
                     {"d": fx.today - timedelta(days=10), "e": A})
    code, res = await attempt()
    c.check("Đơn thôi việc cũ đã qua ngày nghỉ không còn chặn", code == 200, (code, res))
    if code == 200:
        await svc.cancel_request(db, hr, res["request_id"])
    await db.execute(text("DELETE FROM resignation_requests WHERE employee_id = :e"), {"e": A})

    # ---- nghỉ thai sản: ngày hiệu lực phải sau kỳ nghỉ ----
    await set_status("ON_LEAVE")
    leave_end = fx.eff2 + timedelta(days=10)
    await db.execute(text("""INSERT INTO leave_requests (employee_id, leave_type_id, start_date, end_date, total_days, reason, status)
                             VALUES (:e, 3, :s, :end, 100, 'thai sản', 'HR_APPROVED')"""),
                     {"e": A, "s": fx.today - timedelta(days=10), "end": leave_end})
    for eff in (fx.eff1, fx.eff2):
        code, detail = await attempt(effective_date=eff)
        c.check(f"ON_LEAVE: hiệu lực {eff} nằm trong kỳ nghỉ bị chặn", code == 422 and "sớm nhất" in str(detail), (code, detail))
    code, res = await attempt(effective_date=fx.eff3)
    c.check("ON_LEAVE: hiệu lực sau kỳ nghỉ được lập", code == 200, (code, res))
    if code == 200:
        await svc.cancel_request(db, hr, res["request_id"])
    await db.execute(text("DELETE FROM leave_requests WHERE employee_id = :e AND leave_type_id = 3"), {"e": A})
    await set_status("ACTIVE")

    # ---- khung lương / dữ liệu sai ----
    await db.execute(text("UPDATE positions SET base_salary_min = 0, base_salary_max = :m WHERE position_id = :p"),
                     {"m": a["basic_salary"] - 1, "p": fx.new_position})
    code, detail = await attempt()
    c.check("Lương vượt khung chức vụ mới bị chặn", code == 422 and "khung lương" in str(detail), (code, detail))
    await db.execute(text("UPDATE positions SET base_salary_min = :lo, base_salary_max = 1000000000 WHERE position_id = :p"),
                     {"lo": a["basic_salary"] + 10_000_000, "p": fx.new_position})
    code, detail = await attempt()
    c.check("Lương thấp hơn khung chức vụ mới bị chặn", code == 422 and "khung lương" in str(detail), (code, detail))
    await db.execute(text("UPDATE positions SET base_salary_min = 0, base_salary_max = 1000000000 WHERE position_id = :p"), {"p": fx.new_position})

    code, _ = await attempt(new_position_id=a["position_id"], new_basic_salary=a["basic_salary"])
    c.check("Không có thay đổi nào -> 400", code == 400, code)
    code, _ = await attempt(new_position_id=999999)
    c.check("Chức vụ không tồn tại -> 404", code == 404, code)
    code, _ = await attempt(new_department_id=999999)
    c.check("Phòng ban không tồn tại -> 404", code == 404, code)
    code, _ = await attempt(new_store_id=999999)
    c.check("Cửa hàng không tồn tại -> 404", code == 404, code)
    await db.execute(text("UPDATE stores SET is_active = FALSE WHERE store_id = :s"), {"s": fx.other_store})
    code, _ = await attempt(new_position_id=a["position_id"], new_basic_salary=a["basic_salary"], new_store_id=fx.other_store)
    c.check("Cửa hàng ngừng hoạt động bị chặn", code == 409, code)
    await db.execute(text("UPDATE stores SET is_active = TRUE WHERE store_id = :s"), {"s": fx.other_store})

    # ---- phân quyền chức vụ Giám đốc / Ban Giám đốc ----
    director_position = await scalar(db, "SELECT position_id FROM positions WHERE position_code = 'DIRECTOR'")
    bgd = await scalar(db, "SELECT department_id FROM departments WHERE department_code IN ('BOD', 'BGD') ORDER BY department_id LIMIT 1")
    code, _ = await attempt(new_position_id=director_position)
    c.check("HR không bổ nhiệm chức vụ Giám đốc", code == 403, code)
    if bgd:
        code, _ = await attempt(new_department_id=bgd)
        c.check("HR không điều chuyển vào Ban Giám đốc", code == 403, code)

    # ---- số quyết định ----
    legacy = await scalar(db, "SELECT decision_number FROM position_histories WHERE decision_number IS NOT NULL LIMIT 1")
    if legacy:
        code, _ = await attempt(decision_number=legacy.lower())
        c.check("Số quyết định trùng lịch sử bị chặn (không phân biệt hoa thường)", code == 409, code)
    code, res = await attempt(decision_number="QD-EC-DUP")
    c.check("Lập đề xuất hợp lệ cho nhân viên A", code == 200, (code, res))
    code, _ = await c.outcome(svc.create_request(db, hr, fx.payload(emp=fx.b, decision_number="qd-ec-dup"), fx.today))
    c.check("Số quyết định trùng đề xuất đang mở bị chặn", code == 409, code)
    code, _ = await attempt(decision_number="QD-EC-OTHER")
    c.check("Nhân viên đã có đề xuất mở bị chặn", code == 409, code)


async def scenario_window(db, fx, c: Checks):
    a = fx.a
    A = a["employee_id"]

    # Duyệt quá tháng hiệu lực
    res = await svc.create_request(db, fx.HR, fx.payload(), fx.today)
    code, detail = await c.outcome(svc.approve_request(db, fx.DIRECTOR, res["request_id"], fx.eff2))
    c.check("Duyệt sau tháng hiệu lực bị chặn", code == 409 and "tháng hiệu lực" in str(detail), (code, detail))
    code, _ = await c.outcome(svc.approve_request(db, fx.DIRECTOR, res["request_id"], fx.eff1))
    c.check("Duyệt trong tháng hiệu lực được", code == 200, code)
    amendment_id = await scalar(db, "SELECT amendment_id FROM contract_amendments WHERE promotion_request_id = :r", r=res["request_id"])
    await svc.set_amendment_file(db, fx.HR, amendment_id, "/uploads/signed.pdf")
    code, detail = await c.outcome(svc.activate_amendment(db, fx.HR, amendment_id, today=fx.eff2))
    c.check("Kích hoạt phụ lục sau tháng hiệu lực bị chặn", code == 409 and "tháng hiệu lực" in str(detail), (code, detail))
    code, detail = await c.outcome(svc.activate_amendment(db, fx.HR, amendment_id, signed_date=fx.eff1, today=fx.eff1 - timedelta(days=5)))
    c.check("Ngày ký ở tương lai bị chặn", code == 422, (code, detail))

    # Ký ngay trong tháng hiệu lực: áp dụng tức thì
    code, out = await c.outcome(svc.activate_amendment(db, fx.HR, amendment_id, today=fx.eff1))
    c.check("Ký trong tháng hiệu lực áp dụng ngay", code == 200 and out["applied"] and out["applied"]["applied"], (code, out))
    now = await row(db, "SELECT position_id FROM employees WHERE employee_id = :e", e=A)
    c.check("Hồ sơ nhân viên đã đổi chức vụ", now["position_id"] == fx.new_position, now)
    hist = await row(db, "SELECT effective_date FROM position_histories WHERE promotion_request_id = :r", r=res["request_id"])
    c.check("Lịch sử ghi ngày hiệu lực theo phụ lục (ngày 1), không phải ngày bấm", hist and hist["effective_date"] == fx.eff1, hist)
    c.check("Chạy cron lần nữa không áp dụng lại", await svc.apply_due_requests(db, fx.eff1) == [])
    code, _ = await c.outcome(svc.apply_request(db, res["request_id"], fx.eff1))
    c.check("Áp dụng lặp trên đề xuất đã APPLIED không đổi gì",
            code == 200 and await scalar(db, "SELECT count(*) FROM position_histories WHERE promotion_request_id = :r", r=res["request_id"]) == 1)


async def scenario_apply(db, fx, c: Checks):
    a, b = fx.a, fx.b
    A = a["employee_id"]

    # ---- nhân viên nghỉ việc trước ngày áp dụng (dùng nhân viên B, giữ nguyên lương) ----
    rid, am = await drive(db, fx, fx.payload(emp=b, new_position_id=fx.new_position_b, new_basic_salary=b["basic_salary"]))
    await db.execute(text("UPDATE employees SET employment_status = 'RESIGNED' WHERE employee_id = :e"), {"e": b["employee_id"]})
    results = await svc.apply_due_requests(db, fx.eff1)
    state = await row(db, "SELECT status, cancel_reason FROM promotion_requests WHERE request_id = :r", r=rid)
    c.check("Nghỉ việc trước ngày áp dụng: đề xuất tự huỷ", state["status"] == "CANCELLED" and "nghỉ việc" in (state["cancel_reason"] or ""), (results, state))
    c.check("Phụ lục đã ký giữ nguyên (bản ghi pháp lý)", await scalar(db, "SELECT status FROM contract_amendments WHERE amendment_id = :a", a=am) == "ACTIVE")
    c.check("Hồ sơ nhân viên không bị đổi", await scalar(db, "SELECT position_id FROM employees WHERE employee_id = :e", e=b["employee_id"]) == b["position_id"])
    await db.execute(text("UPDATE employees SET employment_status = 'ACTIVE' WHERE employee_id = :e"), {"e": b["employee_id"]})

    # ---- bổ nhiệm cửa hàng trưởng gặp xung đột lúc áp dụng ----
    store = a["store_id"]
    await db.execute(text("UPDATE stores SET manager_employee_id = NULL WHERE store_id = :s"), {"s": store})
    rid, _ = await drive(db, fx, fx.payload(new_position_id=fx.store_mgr, effective_date=fx.eff2, new_basic_salary=a["basic_salary"]),
                         creator=fx.DIRECTOR)
    await db.execute(text("UPDATE stores SET manager_employee_id = :m WHERE store_id = :s"), {"m": b["employee_id"], "s": store})
    results = await svc.apply_due_requests(db, fx.eff2)
    mine = [r for r in results if r["request_id"] == rid]
    c.check("Cửa hàng đã có người khác làm trưởng: chưa áp dụng, báo lý do",
            mine and not mine[0]["applied"] and "cửa hàng trưởng" in str(mine[0].get("reason")), results)
    c.check("Đề xuất vẫn SIGNED để thử lại", await scalar(db, "SELECT status FROM promotion_requests WHERE request_id = :r", r=rid) == "SIGNED")
    await db.execute(text("UPDATE stores SET manager_employee_id = NULL WHERE store_id = :s"), {"s": store})
    results = await svc.apply_due_requests(db, fx.eff2)
    c.check("Hết xung đột thì lần cron sau áp dụng được", any(r["request_id"] == rid and r.get("applied") for r in results), results)
    c.check("stores.manager_employee_id trỏ tới người mới", await scalar(db, "SELECT manager_employee_id FROM stores WHERE store_id = :s", s=store) == A)
    c.check("Có role STORE_MANAGER, không còn EMPLOYEE", {"STORE_MANAGER"} <= await roles_of(db, A) and "EMPLOYEE" not in await roles_of(db, A))

    # ---- hạ cấp cửa hàng trưởng ----
    await drive(db, fx, fx.payload(new_position_id=fx.new_position, effective_date=fx.eff3,
                                   new_basic_salary=a["basic_salary"] + 500_000),
                today=fx.eff2, apply_on=fx.eff3, creator=fx.DIRECTOR)
    roles = await roles_of(db, A)
    c.check("Rời chức cửa hàng trưởng: gỡ STORE_MANAGER, vẫn còn role", "STORE_MANAGER" not in roles and bool(roles), roles)
    c.check("Rời chức cửa hàng trưởng: cửa hàng không còn trỏ vào người cũ",
            await scalar(db, "SELECT manager_employee_id FROM stores WHERE store_id = :s", s=store) is None)

    # ---- điều chuyển phòng ban (nhân viên B; eff1 đã có phụ lục của đề xuất bị huỷ nên dùng eff2) ----
    dept = fx.other_dept_b
    rid, _ = await drive(db, fx, fx.payload(emp=b, new_position_id=b["position_id"], new_basic_salary=b["basic_salary"],
                                            new_department_id=dept, effective_date=fx.eff2), apply_on=fx.eff2)
    state = await row(db, "SELECT position_id, department_id, store_id FROM employees WHERE employee_id = :e", e=b["employee_id"])
    c.check("Điều chuyển: chỉ đổi phòng ban",
            state == {"position_id": b["position_id"], "department_id": dept, "store_id": b["store_id"]}, state)
    hist = await row(db, "SELECT old_position_id, new_position_id, old_department_id, new_department_id FROM position_histories WHERE promotion_request_id = :r", r=rid)
    c.check("Lịch sử điều chuyển ghi phòng ban cũ / mới",
            hist and hist["old_position_id"] == hist["new_position_id"] and hist["old_department_id"] == b["department_id"] and hist["new_department_id"] == dept, hist)
    c.check("Ghi audit EMPLOYEE_TRANSFERRED",
            await scalar(db, "SELECT count(*) FROM audit_logs WHERE action = 'EMPLOYEE_TRANSFERRED' AND entity_id = :e", e=str(b["employee_id"])) == 1)


async def scenario_catalog(db, fx, c: Checks):
    """Chọn phòng ban trước, chức vụ phải thuộc phòng ban; chức vụ khối cửa hàng cần cửa hàng, văn phòng thì không."""
    a, hr = fx.a, fx.HR
    A = a["employee_id"]

    async def attempt(**kw):
        return await c.outcome(svc.create_request(db, hr, fx.payload(**kw), fx.today))

    # ---- dữ liệu cho form ----
    info = await svc.describe_eligibility(db, hr, A, today=fx.today)
    mine = next((d for d in info["departments"] if d["department_id"] == a["department_id"]), None)
    c.check("Form: phòng ban hiện tại liệt kê kèm chức vụ thuộc phòng ban",
            mine and a["position_id"] in mine["position_ids"] and fx.new_position in mine["position_ids"], mine)
    c.check("Form: chức vụ có cờ khối cửa hàng", all("is_store_role" in p for p in info["positions"]))
    c.check("HR không thấy Ban Giám đốc / chức vụ Giám đốc để chọn",
            not any(d["department_code"] in ("BOD", "BGD") for d in info["departments"])
            and not any(p["position_code"] == "DIRECTOR" for p in info["positions"]), [d["department_code"] for d in info["departments"]])
    boss = await svc.describe_eligibility(db, fx.DIRECTOR, A, today=fx.today)
    c.check("Giám đốc thấy Ban Giám đốc và chức vụ Giám đốc",
            any(d["department_code"] in ("BOD", "BGD") for d in boss["departments"]) and any(p["position_code"] == "DIRECTOR" for p in boss["positions"]))
    c.check("Phòng ban chưa có chức vụ nào có position_ids rỗng (Kế toán)",
            all(d["position_ids"] == [] for d in info["departments"] if d["department_code"] == "ACC"))

    # ---- chức vụ phải thuộc phòng ban ----
    code, detail = await attempt(new_department_id=fx.hr_dept)  # chức vụ cửa hàng sang phòng Nhân sự
    c.check("Chức vụ cửa hàng không thuộc phòng Nhân sự bị chặn", code == 422 and "không thuộc phòng ban" in str(detail), (code, detail))
    acc = await scalar(db, "SELECT department_id FROM departments WHERE department_code = 'ACC'")
    if acc:
        code, detail = await attempt(new_department_id=acc, new_position_id=a["position_id"], new_basic_salary=a["basic_salary"])
        c.check("Phòng ban chưa có chức vụ nào (Kế toán) không nhận được ai", code == 422 and "không thuộc phòng ban" in str(detail), (code, detail))
    code, detail = await attempt(new_department_id=None, new_position_id=fx.hr_position)
    c.check("Giữ phòng ban cũ nhưng chọn chức vụ phòng khác bị chặn", code == 422 and "không thuộc phòng ban" in str(detail), (code, detail))

    # ---- điều chuyển giữ chức vụ sang phòng ban khác có chức vụ đó ----
    code, res = await attempt(new_department_id=fx.other_dept, new_position_id=a["position_id"], new_basic_salary=a["basic_salary"])
    c.check("Điều chuyển giữ chức vụ sang phòng ban có chức vụ đó được chấp nhận", code == 200 and res["request_type"] == "TRANSFER", (code, res))
    if code == 200:
        await svc.cancel_request(db, hr, res["request_id"])

    # ---- chức vụ văn phòng: không gắn cửa hàng ----
    code, res = await attempt(new_department_id=fx.hr_dept, new_position_id=fx.hr_position)
    c.check("Chuyển sang chức vụ văn phòng đúng phòng ban được chấp nhận", code == 200, (code, res))
    if code == 200:
        stored = await row(db, "SELECT new_store_id, old_store_id FROM promotion_requests WHERE request_id = :r", r=res["request_id"])
        c.check("Chức vụ văn phòng: đề xuất ghi cửa hàng mới là rỗng", stored["new_store_id"] is None and stored["old_store_id"] == a["store_id"], stored)
        await svc.cancel_request(db, hr, res["request_id"])

    # ---- chức vụ khối cửa hàng bắt buộc có cửa hàng ----
    await db.execute(text("UPDATE employees SET store_id = NULL WHERE employee_id = :e"), {"e": A})
    code, detail = await attempt()
    c.check("Chức vụ khối cửa hàng mà không có cửa hàng bị chặn", code == 422 and "cửa hàng" in str(detail), (code, detail))
    code, res = await attempt(new_store_id=fx.other_store)
    c.check("Chọn cửa hàng thì được chấp nhận", code == 200, (code, res))
    if code == 200:
        await svc.cancel_request(db, hr, res["request_id"])
    await db.execute(text("UPDATE employees SET store_id = :s WHERE employee_id = :e"), {"s": a["store_id"], "e": A})

    # ---- dữ liệu cũ ngoài danh mục: chỉ bị kiểm tra khi đổi phòng ban / chức vụ ----
    await db.execute(text("UPDATE employees SET department_id = :d WHERE employee_id = :e"), {"d": fx.hr_dept, "e": A})
    code, res = await attempt(new_position_id=a["position_id"], new_basic_salary=a["basic_salary"], new_store_id=fx.other_store)
    c.check("Cặp (phòng ban, chức vụ) cũ ngoài danh mục vẫn được điều chuyển cửa hàng", code == 200 and res["request_type"] == "TRANSFER", (code, res))
    if code == 200:
        await svc.cancel_request(db, hr, res["request_id"])
    code, detail = await attempt()
    c.check("Nhưng đổi chức vụ trong phòng ban không chứa chức vụ đó thì bị chặn", code == 422 and "không thuộc phòng ban" in str(detail), (code, detail))
    await db.execute(text("UPDATE employees SET department_id = :d WHERE employee_id = :e"), {"d": a["department_id"], "e": A})


async def scenario_employee_create(db, fx, c: Checks):
    """Thêm nhân viên mới: bắt buộc phòng ban + chức vụ, chức vụ thuộc phòng ban, quy tắc cửa hàng, lương trong khung."""
    import time
    from datetime import date

    from app.api.v1.endpoints import employees
    from app.schemas.schemas import EmployeeCreate

    hr, a = fx.HR, fx.a
    base, seq = int(time.time()) % 1_000_000, iter(range(1, 100))

    async def create(user=None, **kw):
        n = next(seq)
        data = dict(first_name="Thử", last_name="Nguyễn", gender="MALE", identity_card=f"9{base:06d}{n:05d}",
                    phone=f"09{base:06d}{n:02d}", company_email=f"thu{base}{n}@techzone.test",
                    join_date=date.today(), employment_status="PROBATION", dob=date(1998, 5, 20),
                    current_address="12 Nguyễn Huệ, Phường Bến Nghé, Thành phố Hồ Chí Minh", education_level_id=education)
        data.update(kw)
        return await c.outcome(employees.create_employee(EmployeeCreate(**data), user or hr, db))

    retail_dept, shop_position = a["department_id"], fx.new_position
    education = await scalar(db, "SELECT education_level_id FROM education_levels ORDER BY education_level_id LIMIT 1")
    await db.execute(text("UPDATE positions SET base_salary_min = 9000000, base_salary_max = 14000000 WHERE position_id = :p"), {"p": fx.hr_position})

    code, detail = await create(department_id=retail_dept, position_id=shop_position, store_id=a["store_id"], dob=None, phone="")
    c.check("Thiếu ngày sinh / số điện thoại: báo rõ trường còn thiếu (422, không phải lỗi 500)",
            code == 422 and "ngày sinh" in str(detail) and "số điện thoại" in str(detail), (code, detail))
    code, detail = await create(position_id=shop_position, store_id=a["store_id"])
    c.check("Thiếu phòng ban bị chặn", code == 422 and "phòng ban" in str(detail), (code, detail))
    code, detail = await create(department_id=retail_dept, store_id=a["store_id"])
    c.check("Thiếu chức vụ bị chặn", code == 422 and "chức vụ" in str(detail), (code, detail))
    code, detail = await create(department_id=fx.hr_dept, position_id=shop_position, store_id=a["store_id"])
    c.check("Chức vụ không thuộc phòng ban bị chặn", code == 422 and "không thuộc phòng ban" in str(detail), (code, detail))
    code, detail = await create(department_id=retail_dept, position_id=shop_position)
    c.check("Chức vụ khối cửa hàng thiếu cửa hàng bị chặn", code == 422 and "cửa hàng" in str(detail), (code, detail))
    await db.execute(text("UPDATE stores SET is_active = FALSE WHERE store_id = :s"), {"s": fx.other_store})
    code, _ = await create(department_id=retail_dept, position_id=shop_position, store_id=fx.other_store)
    c.check("Cửa hàng ngừng hoạt động bị chặn", code == 409, code)
    await db.execute(text("UPDATE stores SET is_active = TRUE WHERE store_id = :s"), {"s": fx.other_store})
    bod = await row(db, "SELECT department_id FROM departments WHERE department_code IN ('BOD', 'BGD') ORDER BY department_id LIMIT 1")
    director_position = await scalar(db, "SELECT position_id FROM positions WHERE position_code = 'DIRECTOR'")
    if bod:
        code, _ = await create(department_id=bod["department_id"], position_id=director_position)
        c.check("HR không thêm người vào Ban Giám đốc", code == 403, code)

    # ---- chức vụ văn phòng: không gắn cửa hàng, lương mặc định = mức tối thiểu của khung ----
    code, res = await create(department_id=fx.hr_dept, position_id=fx.hr_position, store_id=fx.other_store)
    c.check("Thêm nhân viên khối văn phòng", code == 200, (code, res))
    if code == 200:
        new_id = res["employee_id"]
        c.check("Chức vụ văn phòng: không lưu cửa hàng", await scalar(db, "SELECT store_id FROM employees WHERE employee_id = :e", e=new_id) is None)
        contract = await row(db, "SELECT basic_salary, status FROM contracts WHERE employee_id = :e", e=new_id)
        c.check("Lương hợp đồng mặc định = mức tối thiểu của khung", contract and contract["basic_salary"] == 9000000 and contract["status"] == "DRAFT", contract)
    code, detail = await create(department_id=fx.hr_dept, position_id=fx.hr_position, basic_salary=20_000_000)
    c.check("Lương vượt khung bị chặn", code == 422 and "khung lương" in str(detail), (code, detail))
    code, detail = await create(department_id=fx.hr_dept, position_id=fx.hr_position, basic_salary=5_000_000)
    c.check("Lương thấp hơn khung bị chặn", code == 422 and "khung lương" in str(detail), (code, detail))
    code, res = await create(department_id=fx.hr_dept, position_id=fx.hr_position, basic_salary=12_000_000)
    c.check("Lương trong khung được chấp nhận", code == 200 and await scalar(
        db, "SELECT basic_salary FROM contracts WHERE employee_id = :e", e=res["employee_id"]) == 12000000, (code, res))

    # ---- cửa hàng trưởng: mỗi cửa hàng một người ----
    await db.execute(text("UPDATE stores SET manager_employee_id = :m WHERE store_id = :s"), {"m": fx.b["employee_id"], "s": fx.other_store})
    code, detail = await create(department_id=retail_dept, position_id=fx.store_mgr, store_id=fx.other_store)
    c.check("Cửa hàng đã có cửa hàng trưởng thì không thêm người thứ hai", code == 409 and "cửa hàng trưởng" in str(detail), (code, detail))
    await db.execute(text("UPDATE stores SET manager_employee_id = NULL WHERE store_id = :s"), {"s": fx.other_store})
    code, res = await create(department_id=retail_dept, position_id=fx.store_mgr, store_id=fx.other_store)
    c.check("Thêm cửa hàng trưởng vào cửa hàng chưa có người", code == 200, (code, res))
    if code == 200:
        c.check("stores.manager_employee_id trỏ tới người mới",
                await scalar(db, "SELECT manager_employee_id FROM stores WHERE store_id = :s", s=fx.other_store) == res["employee_id"])

    # ---- chức vụ khối cửa hàng thường ----
    code, res = await create(department_id=retail_dept, position_id=shop_position, store_id=a["store_id"], basic_salary=None)
    c.check("Thêm nhân viên khối cửa hàng", code == 200 and res["store_id"] == a["store_id"] and res["department_id"] == retail_dept, (code, res))

    # ---- danh mục cho form ----
    catalog = await employees.get_org_catalog(hr, db)
    c.check("Endpoint danh mục trả phòng ban kèm chức vụ và khung lương",
            any(d["position_ids"] for d in catalog["departments"]) and all("base_salary_min" in p and "is_store_role" in p for p in catalog["positions"]))
    c.check("HR không thấy Ban Giám đốc trong danh mục", not any(d["department_code"] in ("BOD", "BGD") for d in catalog["departments"]))
    boss = await employees.get_org_catalog(fx.DIRECTOR, db)
    c.check("Giám đốc thấy Ban Giám đốc trong danh mục", any(d["department_code"] in ("BOD", "BGD") for d in boss["departments"]))


async def scenario_catalog_admin(db, fx, c: Checks):
    """Trang danh mục: sửa khung lương chức vụ, gán chức vụ cho phòng ban, quyền, cảnh báo và nhật ký."""
    from decimal import Decimal

    from pydantic import ValidationError

    from app.api.v1.endpoints import catalog, employees

    hr, boss, a = fx.HR, fx.DIRECTOR, fx.a
    pos = a["position_id"]

    # ---- danh sách ----
    rows = await catalog.list_positions(hr, db)
    mine = next(r for r in rows if r["position_id"] == pos)
    c.check("Danh sách chức vụ có khung lương, số nhân viên, số nhân viên ngoài khung",
            {"base_salary_min", "base_salary_max", "employee_count", "out_of_band_count", "is_store_role"} <= set(mine) and mine["employee_count"] >= 1, mine)

    # ---- khung lương: kiểm tra đầu vào ----
    for lo, hi, why in ((2, 1, "min lớn hơn max"), (-1, 5, "số âm")):
        try:
            catalog.SalaryBandUpdate(base_salary_min=lo, base_salary_max=hi)
            c.check(f"Khung lương không hợp lệ bị chặn ({why})", False, "không báo lỗi")
        except ValidationError:
            c.check(f"Khung lương không hợp lệ bị chặn ({why})", True)

    # ---- khung lương: sửa + cảnh báo nhân viên ngoài khung + nhật ký ----
    lo, hi = a["basic_salary"] + 1, a["basic_salary"] + 2          # cả nhân viên A lẫn các nhân viên cùng chức vụ nằm dưới khung mới
    updated = await catalog.update_salary_band(pos, catalog.SalaryBandUpdate(base_salary_min=lo, base_salary_max=hi), hr, db)
    c.check("HR sửa khung lương chức vụ", updated["base_salary_min"] == lo and updated["base_salary_max"] == hi, updated)
    c.check("Cảnh báo có nhân viên đang có lương ngoài khung mới", updated["out_of_band_count"] >= 1, updated["out_of_band_count"])
    audit = await row(db, """SELECT old_values, new_values FROM audit_logs WHERE action = 'POSITION_SALARY_BAND_UPDATED'
                             AND entity_id = :p ORDER BY log_id DESC LIMIT 1""", p=str(pos))
    c.check("Ghi nhật ký kèm giá trị cũ và mới", audit and audit["new_values"]["base_salary_min"] == str(Decimal(lo).quantize(Decimal("0.01")))
            and "base_salary_min" in audit["old_values"], audit)
    # khung mới có hiệu lực ngay ở form thêm nhân viên
    catalog_view = await employees.get_org_catalog(hr, db)
    seen = next(p for p in catalog_view["positions"] if p["position_id"] == pos)
    c.check("Khung mới có hiệu lực ngay trong danh mục của form nhân sự", seen["base_salary_min"] == lo, seen)
    wide = await catalog.update_salary_band(pos, catalog.SalaryBandUpdate(base_salary_min=0, base_salary_max=1_000_000_000), hr, db)
    c.check("Mở rộng khung thì hết cảnh báo", wide["out_of_band_count"] == 0, wide["out_of_band_count"])

    code, _ = await c.outcome(catalog.update_salary_band(999999, catalog.SalaryBandUpdate(base_salary_min=0, base_salary_max=1), hr, db))
    c.check("Chức vụ không tồn tại -> 404", code == 404, code)

    # ---- chức vụ Giám đốc chỉ Giám đốc sửa ----
    director_position = await scalar(db, "SELECT position_id FROM positions WHERE position_code = 'DIRECTOR'")
    band = catalog.SalaryBandUpdate(base_salary_min=50_000_000, base_salary_max=100_000_000)
    code, _ = await c.outcome(catalog.update_salary_band(director_position, band, hr, db))
    c.check("HR không sửa khung lương chức vụ Giám đốc", code == 403, code)
    code, _ = await c.outcome(catalog.update_salary_band(director_position, band, boss, db))
    c.check("Giám đốc sửa được khung lương chức vụ Giám đốc", code == 200, code)

    # ---- chức vụ thuộc phòng ban ----
    depts = await catalog.list_departments(hr, db)
    retail = next(d for d in depts if d["department_id"] == a["department_id"])
    c.check("Danh sách phòng ban có chức vụ thuộc phòng ban và số nhân viên đang giữ",
            a["position_id"] in retail["position_ids"] and retail["holder_counts"].get(str(pos), 0) >= 1, retail)
    keep = [p for p in retail["position_ids"] if p != pos]
    code, res = await c.outcome(catalog.update_department_positions(a["department_id"], catalog.DepartmentPositionsUpdate(position_ids=keep), hr, db))
    c.check("Gỡ chức vụ khỏi phòng ban: cảnh báo nhân viên đang giữ cặp này",
            code == 200 and pos not in res["position_ids"] and any(h["position_id"] == pos and h["employee_count"] >= 1 for h in res["removed_still_held"]), (code, res))
    form = await employees.get_org_catalog(hr, db)
    in_form = next(d for d in form["departments"] if d["department_id"] == a["department_id"])
    c.check("Form nhân sự không còn cho chọn chức vụ vừa gỡ", pos not in in_form["position_ids"], in_form)
    code, detail = await c.outcome(svc.create_request(db, hr, fx.payload(new_position_id=pos, new_basic_salary=a["basic_salary"], new_store_id=fx.other_store), fx.today))
    c.check("Đề xuất thấy ngay ràng buộc mới: giữ cặp cũ vẫn điều chuyển được (chỉ đổi cửa hàng)", code == 200, (code, detail))
    if code == 200:
        await svc.cancel_request(db, hr, detail["request_id"])
    res = await catalog.update_department_positions(a["department_id"], catalog.DepartmentPositionsUpdate(position_ids=retail["position_ids"]), hr, db)
    c.check("Gán lại chức vụ cho phòng ban", pos in res["position_ids"] and res["removed_still_held"] == [], res)
    audit = await scalar(db, "SELECT count(*) FROM audit_logs WHERE action = 'DEPARTMENT_POSITIONS_UPDATED' AND entity_id = :d", d=str(a["department_id"]))
    c.check("Ghi nhật ký khi đổi chức vụ của phòng ban", audit >= 2, audit)
    code, _ = await c.outcome(catalog.update_department_positions(a["department_id"], catalog.DepartmentPositionsUpdate(position_ids=[999999]), hr, db))
    c.check("Chức vụ không tồn tại -> 404", code == 404, code)
    code, _ = await c.outcome(catalog.update_department_positions(999999, catalog.DepartmentPositionsUpdate(position_ids=[]), hr, db))
    c.check("Phòng ban không tồn tại -> 404", code == 404, code)

    # ---- Ban Giám đốc chỉ Giám đốc sửa ----
    bod = next((d for d in depts if d["department_code"] in ("BOD", "BGD")), None)
    if bod:
        code, _ = await c.outcome(catalog.update_department_positions(bod["department_id"], catalog.DepartmentPositionsUpdate(position_ids=bod["position_ids"][:1]), hr, db))
        c.check("HR không sửa chức vụ của Ban Giám đốc", code == 403, code)
        code, _ = await c.outcome(catalog.update_department_positions(bod["department_id"], catalog.DepartmentPositionsUpdate(position_ids=bod["position_ids"]), boss, db))
        c.check("Giám đốc sửa được (giữ nguyên) chức vụ của Ban Giám đốc", code == 200, code)
    code, _ = await c.outcome(catalog.update_department_positions(a["department_id"], catalog.DepartmentPositionsUpdate(position_ids=retail["position_ids"] + [director_position]), hr, db))
    c.check("HR không gán chức vụ Giám đốc vào phòng ban khác", code == 403, code)


async def scenario_catalog_manage(db, fx, c: Checks):
    """Giám đốc thêm phòng ban / chức vụ, chỉnh role mặc định; role đổi theo khi thăng chức; chức vụ ngừng dùng."""
    from pydantic import ValidationError

    from app.api.v1.endpoints import catalog

    boss, hr, a = fx.DIRECTOR, fx.HR, fx.a
    A = a["employee_id"]
    uniq = str(await scalar(db, "SELECT nextval('positions_position_id_seq')"))

    # ---- kiểm tra đầu vào ----
    def invalid(**kw):
        base = dict(position_code=f"T_{uniq}", position_name=f"Chức vụ thử {uniq}", is_store_role=False,
                    base_salary_min=10_000_000, base_salary_max=20_000_000)
        base.update(kw)
        try:
            catalog.PositionCreate(**base)
            return False
        except ValidationError:
            return True
    c.check("Mã chức vụ sai định dạng bị chặn", invalid(position_code="mã sai!") and invalid(position_code="1ABC"))
    c.check("Role mặc định ADMIN / DIRECTOR bị chặn", invalid(default_role_code="ADMIN") and invalid(default_role_code="DIRECTOR"))
    c.check("Khung lương min lớn hơn max bị chặn", invalid(base_salary_min=5, base_salary_max=1))
    c.check("Tên quá ngắn bị chặn", invalid(position_name="A"))
    try:
        catalog.PositionUpdate(default_role_code="ADMIN")
        c.check("Sửa role mặc định thành ADMIN bị chặn", False, "không báo lỗi")
    except ValidationError:
        c.check("Sửa role mặc định thành ADMIN bị chặn", True)

    roles = await catalog.list_assignable_roles(hr, db)
    c.check("Chỉ có 3 role chọn được làm role mặc định", [r["role_code"] for r in roles] == ["EMPLOYEE", "STORE_MANAGER", "HR_MANAGER"], roles)

    # ---- tạo phòng ban ----
    dep = await catalog.create_department(catalog.DepartmentCreate(department_code=f"D_{uniq}", department_name=f"Phòng thử {uniq}"), boss, db)
    c.check("Tạo phòng ban: hoạt động, chưa có chức vụ, chưa có nhân viên",
            dep["is_active"] and dep["position_ids"] == [] and dep["employee_count"] == 0, dep)
    code, _ = await c.outcome(catalog.create_department(catalog.DepartmentCreate(department_code=f"D_{uniq}", department_name="Tên khác"), boss, db))
    c.check("Trùng mã phòng ban -> 409", code == 409, code)
    code, _ = await c.outcome(catalog.create_department(catalog.DepartmentCreate(department_code=f"E_{uniq}", department_name=f"PHÒNG THỬ {uniq}"), boss, db))
    c.check("Trùng tên phòng ban (không phân biệt hoa thường) -> 409", code == 409, code)

    # ---- tạo chức vụ khối văn phòng, role HR_MANAGER, gán vào phòng ban mới ----
    pos = await catalog.create_position(catalog.PositionCreate(
        position_code=f"T_{uniq}", position_name=f"Trưởng nhóm thử {uniq}", is_store_role=False,
        base_salary_min=a["basic_salary"], base_salary_max=a["basic_salary"] * 3,
        default_role_code="HR_MANAGER", department_ids=[dep["department_id"]]), boss, db)
    pid = pos["position_id"]
    c.check("Tạo chức vụ với role mặc định HR_MANAGER", pos["default_role_code"] == "HR_MANAGER" and pos["is_active"], pos)
    c.check("Chức vụ mới thuộc phòng ban mới", pid in (await catalog._department_rows(db, dep["department_id"]))[0]["position_ids"])
    code, _ = await c.outcome(catalog.create_position(catalog.PositionCreate(
        position_code=f"T_{uniq}", position_name="Tên khác hẳn", is_store_role=False, base_salary_min=1, base_salary_max=2), boss, db))
    c.check("Trùng mã chức vụ -> 409", code == 409, code)
    code, _ = await c.outcome(catalog.create_position(catalog.PositionCreate(
        position_code=f"U_{uniq}", position_name=f"trưởng nhóm thử {uniq}", is_store_role=False, base_salary_min=1, base_salary_max=2), boss, db))
    c.check("Trùng tên chức vụ -> 409", code == 409, code)
    code, _ = await c.outcome(catalog.create_position(catalog.PositionCreate(
        position_code=f"V_{uniq}", position_name=f"Chức vụ phòng lạ {uniq}", is_store_role=False, base_salary_min=1, base_salary_max=2,
        department_ids=[999999]), boss, db))
    c.check("Gán chức vụ mới vào phòng ban không tồn tại -> 404", code == 404, code)
    c.check("Ghi nhật ký khi tạo chức vụ và phòng ban",
            await scalar(db, "SELECT count(*) FROM audit_logs WHERE action = 'POSITION_CREATED' AND entity_id = :p", p=str(pid)) == 1
            and await scalar(db, "SELECT count(*) FROM audit_logs WHERE action = 'DEPARTMENT_CREATED' AND entity_id = :d", d=str(dep["department_id"])) == 1)

    # ---- thăng chức lên chức vụ mới: nhận role mặc định, bỏ EMPLOYEE ----
    before = await roles_of(db, A)
    await drive(db, fx, fx.payload(new_position_id=pid, new_department_id=dep["department_id"], new_store_id=None,
                                   new_basic_salary=a["basic_salary"] + 1_000_000), apply_on=fx.eff1)
    after = await roles_of(db, A)
    c.check("Thăng chức lên chức vụ role HR_MANAGER: có HR_MANAGER, không còn EMPLOYEE",
            "HR_MANAGER" in after and "EMPLOYEE" not in after, (before, after))
    log = await row(db, """SELECT new_values FROM audit_logs WHERE entity_id = :e AND new_values ? 'role_added'
                           ORDER BY log_id DESC LIMIT 1""", e=str(A))
    c.check("Nhật ký đề xuất ghi role được thêm", log and log["new_values"].get("role_added") == "HR_MANAGER", log)

    # ---- đổi role mặc định chỉ áp dụng cho lần sau; báo người đang giữ chưa có role ----
    updated = await catalog.update_position(pid, catalog.PositionUpdate(default_role_code="STORE_MANAGER"), boss, db)
    c.check("Đổi role mặc định sang STORE_MANAGER; người đang giữ chưa có role này được báo",
            updated["default_role_code"] == "STORE_MANAGER" and updated["role_mismatch_count"] >= 1, updated)
    c.check("Đổi role mặc định không đổi role của người đang giữ", "HR_MANAGER" in await roles_of(db, A))
    log = await row(db, "SELECT old_values, new_values FROM audit_logs WHERE action = 'POSITION_UPDATED' AND entity_id = :p ORDER BY log_id DESC LIMIT 1", p=str(pid))
    c.check("Nhật ký đổi role mặc định có giá trị cũ và mới",
            log and log["old_values"]["default_role_code"] == "HR_MANAGER" and log["new_values"]["default_role_code"] == "STORE_MANAGER", log)
    await catalog.update_position(pid, catalog.PositionUpdate(default_role_code="HR_MANAGER"), boss, db)

    # ---- rời chức vụ: gỡ role mặc định của chức vụ cũ, trả lại EMPLOYEE ----
    await drive(db, fx, fx.payload(new_position_id=fx.new_position, new_department_id=a["department_id"], new_store_id=a["store_id"],
                                   effective_date=fx.eff2, new_basic_salary=a["basic_salary"] + 1_000_000),
                today=fx.eff1, apply_on=fx.eff2, creator=boss)
    roles = await roles_of(db, A)
    c.check("Rời chức vụ HR_MANAGER: gỡ HR_MANAGER, có lại EMPLOYEE", "HR_MANAGER" not in roles and "EMPLOYEE" in roles, roles)

    # ---- chức vụ hệ thống được bảo vệ ----
    for code_name in ("STORE_MGR", "DIRECTOR", "ADMIN_SYS"):
        sys_id = await scalar(db, "SELECT position_id FROM positions WHERE position_code = :c", c=code_name)
        code, _ = await c.outcome(catalog.update_position(sys_id, catalog.PositionUpdate(is_active=False), boss, db))
        c.check(f"Chức vụ hệ thống {code_name} không ngừng sử dụng được", code == 409, code)
    sys_id = await scalar(db, "SELECT position_id FROM positions WHERE position_code = 'STORE_MGR'")
    code, _ = await c.outcome(catalog.update_position(sys_id, catalog.PositionUpdate(default_role_code="EMPLOYEE"), boss, db))
    c.check("Chức vụ Cửa hàng trưởng không đổi role mặc định được", code == 409, code)

    # ---- ngừng sử dụng chức vụ ----
    off = await catalog.update_position(pid, catalog.PositionUpdate(is_active=False), boss, db)
    c.check("Ngừng sử dụng chức vụ", off["is_active"] is False, off)
    form = await svc.load_org_catalog(db, hr)
    c.check("Chức vụ ngừng sử dụng biến khỏi danh mục của form", pid not in {p["position_id"] for p in form["positions"]})
    code, detail = await c.outcome(svc.validate_org_assignment(db, department_id=dep["department_id"], position_id=pid, store_id=None))
    c.check("Không chọn mới chức vụ ngừng sử dụng -> 422", code == 422 and "ngừng sử dụng" in str(detail), (code, detail))
    current = (await catalog._department_rows(db, a["department_id"]))[0]["position_ids"]
    code, _ = await c.outcome(catalog.update_department_positions(a["department_id"], catalog.DepartmentPositionsUpdate(position_ids=current + [pid]), hr, db))
    c.check("Không gán chức vụ ngừng sử dụng vào phòng ban -> 422", code == 422, code)
    code, _ = await c.outcome(svc.validate_org_assignment(db, department_id=dep["department_id"], position_id=pid, store_id=None,
                                                          current_department_id=dep["department_id"], current_position_id=pid))
    c.check("Người đang giữ chức vụ ngừng sử dụng vẫn hợp lệ khi giữ nguyên", code == 200, code)

    # ---- phòng ban ----
    code, _ = await c.outcome(catalog.update_department(a["department_id"], catalog.DepartmentUpdate(is_active=False), boss, db))
    c.check("Không ngừng sử dụng phòng ban còn nhân viên -> 409", code == 409, code)
    bod = await row(db, "SELECT department_id FROM departments WHERE department_code IN ('BOD','BGD') LIMIT 1")
    if bod:
        code, _ = await c.outcome(catalog.update_department(bod["department_id"], catalog.DepartmentUpdate(is_active=False), boss, db))
        c.check("Không ngừng sử dụng Ban Giám đốc -> 409", code == 409, code)
    renamed = await catalog.update_department(dep["department_id"], catalog.DepartmentUpdate(department_name=f"Phòng đổi tên {uniq}"), boss, db)
    c.check("Đổi tên phòng ban", renamed["department_name"] == f"Phòng đổi tên {uniq}", renamed)
    gone = await catalog.update_department(dep["department_id"], catalog.DepartmentUpdate(is_active=False), boss, db)
    c.check("Ngừng sử dụng phòng ban đã trống", gone["is_active"] is False and gone["employee_count"] == 0, gone)
    form = await svc.load_org_catalog(db, hr)
    c.check("Phòng ban ngừng sử dụng biến khỏi form", dep["department_id"] not in {d["department_id"] for d in form["departments"]})
    code, detail = await c.outcome(svc.validate_org_assignment(db, department_id=dep["department_id"], position_id=fx.new_position, store_id=a["store_id"]))
    c.check("Không điều chuyển vào phòng ban ngừng sử dụng -> 422", code == 422, (code, detail))


async def scenario_salary_band(db, fx, c: Checks):
    """Chặn lương ngoài khung của chức vụ ở mọi nơi nhập và chấp nhận: hợp đồng (tạo, sửa, kích hoạt, gia hạn), đề xuất (duyệt, ký phụ lục)."""
    from datetime import date, timedelta
    from unittest import mock

    from app.api.v1.endpoints import contracts
    from app.core.contract_service import FIXED_TERM_YEARS, ContractService
    from app.schemas.schemas import ContractCreate, ContractRenew, ContractUpdate

    hr, boss, a = fx.HR, fx.DIRECTOR, fx.a
    A, pos, sal = a["employee_id"], a["position_id"], int(a["basic_salary"])
    user = {"user_id": hr["user_id"], "roles": ["HR_MANAGER"]}

    async def set_band(position_id, lo, hi):
        await db.execute(text("UPDATE positions SET base_salary_min = :lo, base_salary_max = :hi WHERE position_id = :p"),
                         {"lo": lo, "hi": hi, "p": position_id})

    def new_contract(salary, **kw):
        return ContractCreate(employee_id=A, contract_type="INDEFINITE", start_date=date(2040, 1, 1), end_date=None,
                              basic_salary=salary, insurance_salary=salary, signed_date=date(2039, 12, 1),
                              file_url="/uploads/x.pdf", **kw)

    lo, hi = sal - 500_000, sal + 500_000
    await set_band(pos, lo, hi)

    # ---- tạo hợp đồng ----
    code, detail = await c.outcome(contracts.create_contract(new_contract(hi + 1_000), user, db))
    c.check("Tạo hợp đồng: lương trên khung bị chặn (422)", code == 422 and "ngoài khung lương" in str(detail), (code, detail))
    code, detail = await c.outcome(contracts.create_contract(new_contract(lo - 1_000), user, db))
    c.check("Tạo hợp đồng: lương dưới khung bị chặn (422)", code == 422, (code, detail))
    code, res = await c.outcome(contracts.create_contract(new_contract(lo), user, db))
    c.check("Tạo hợp đồng: lương đúng bằng cận dưới được chấp nhận", code == 200 and res.get("status") == "DRAFT", (code, res))
    draft = res.get("contract_id") if code == 200 else None
    await set_band(fx.new_position, 1, 2)
    code, detail = await c.outcome(contracts.create_contract(new_contract(sal, position_id=fx.new_position), user, db))
    c.check("Hợp đồng ghi chức vụ riêng thì dùng khung của chức vụ đó (422)", code == 422 and "ngoài khung lương" in str(detail), (code, detail))

    # ---- sửa hợp đồng nháp ----
    if draft:
        code, detail = await c.outcome(contracts.update_contract(draft, ContractUpdate(basic_salary=hi + 1_000), user, db))
        c.check("Sửa hợp đồng nháp: lương ngoài khung bị chặn (422)", code == 422, (code, detail))
        code, _ = await c.outcome(contracts.update_contract(draft, ContractUpdate(basic_salary=hi), user, db))
        c.check("Sửa hợp đồng nháp: lương trong khung được chấp nhận", code == 200, code)
        code, detail = await c.outcome(contracts.update_contract(draft, ContractUpdate(position_id=fx.new_position), user, db))
        c.check("Sửa chức vụ của hợp đồng nháp sang chức vụ có khung không chứa lương (422)", code == 422, (code, detail))
        await set_band(pos, 1, 2)    # khung đổi sau khi soạn: lương trong hợp đồng nay nằm ngoài khung
        code, _ = await c.outcome(contracts.update_contract(draft, ContractUpdate(notes="Chỉ sửa ghi chú"), user, db))
        c.check("Sửa trường khác (không đụng lương) không bị chặn", code == 200, code)

        # ---- kích hoạt (chấp nhận) hợp đồng ----
        code, detail = await c.outcome(contracts.activate_contract(draft, user, db))
        c.check("Kích hoạt hợp đồng khi lương nằm ngoài khung hiện hành bị chặn (422)",
                code == 422 and "Lương cơ bản của hợp đồng" in str(detail), (code, detail))
        c.check("Hợp đồng vẫn là bản nháp", await scalar(db, "SELECT status FROM contracts WHERE contract_id = :c", c=draft) == "DRAFT")
        await set_band(pos, lo, hi)

    # ---- gia hạn hợp đồng ----
    old = await row(db, """
        SELECT c.contract_id, c.contract_type, c.end_date, c.position_id, c.employee_id, c.basic_salary
        FROM contracts c
        WHERE c.status = 'ACTIVE' AND c.contract_type LIKE 'FIXED%' AND c.end_date IS NOT NULL AND c.basic_salary IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM contracts n WHERE n.previous_contract_id = c.contract_id AND n.status <> 'CANCELLED')
          AND NOT EXISTS (SELECT 1 FROM contract_amendments m WHERE m.contract_id = c.contract_id)
        ORDER BY c.contract_id LIMIT 1""")
    if old:
        old_pos = old["position_id"] or await scalar(db, "SELECT position_id FROM employees WHERE employee_id = :e", e=old["employee_id"])
        old_sal = int(old["basic_salary"])
        await set_band(old_pos, old_sal - 500_000, old_sal + 500_000)
        start = old["end_date"] + timedelta(days=1)
        end = ContractService.fixed_term_end_date(start, FIXED_TERM_YEARS[old["contract_type"]])

        async def no_pdf(*args, **kwargs):
            return None
        with mock.patch.object(contracts, "_generate_and_save_contract_pdf", no_pdf):
            code, detail = await c.outcome(contracts.renew_contract(
                old["contract_id"], ContractRenew(new_start_date=start, new_end_date=end, new_basic_salary=old_sal + 2_000_000), user, db))
            c.check("Gia hạn: lương mới ngoài khung bị chặn (422)", code == 422 and "gia hạn" in str(detail), (code, detail))
            await set_band(old_pos, old_sal + 100_000, old_sal + 900_000)
            code, detail = await c.outcome(contracts.renew_contract(old["contract_id"], ContractRenew(new_start_date=start, new_end_date=end), user, db))
            c.check("Gia hạn giữ nguyên lương cũ nay nằm ngoài khung bị chặn (422)", code == 422, (code, detail))
            code, res = await c.outcome(contracts.renew_contract(
                old["contract_id"], ContractRenew(new_start_date=start, new_end_date=end, new_basic_salary=old_sal + 500_000), user, db))
            c.check("Gia hạn với lương trong khung được chấp nhận", code == 200, (code, detail))

    # ---- đề xuất thăng chức: duyệt và ký phụ lục kiểm tra lại theo khung hiện hành ----
    await set_band(fx.new_position, sal, sal * 3)
    payload = fx.payload(new_basic_salary=sal + 1_000_000)
    created = await svc.create_request(db, hr, payload, fx.today)
    rid = created["request_id"]
    await set_band(fx.new_position, sal, sal + 500_000)      # khung đổi sau khi lập đề xuất
    code, detail = await c.outcome(svc.approve_request(db, boss, rid, fx.today))
    c.check("Duyệt đề xuất khi lương đề xuất nay nằm ngoài khung bị chặn (422)", code == 422 and "Lương đề xuất" in str(detail), (code, detail))
    c.check("Đề xuất vẫn chờ duyệt", await scalar(db, "SELECT status FROM promotion_requests WHERE request_id = :r", r=rid) == "PENDING")
    await set_band(fx.new_position, sal, sal * 3)
    await svc.approve_request(db, boss, rid, fx.today)
    am = await scalar(db, "SELECT amendment_id FROM contract_amendments WHERE promotion_request_id = :r AND status <> 'CANCELLED'", r=rid)
    await svc.set_amendment_file(db, hr, am, "/uploads/signed.pdf")
    await set_band(fx.new_position, sal, sal + 500_000)
    code, detail = await c.outcome(svc.activate_amendment(db, hr, am, today=fx.today))
    c.check("Ký phụ lục khi lương nay nằm ngoài khung bị chặn (422)", code == 422 and "Lương trong phụ lục" in str(detail), (code, detail))
    c.check("Phụ lục vẫn là bản nháp", await scalar(db, "SELECT status FROM contract_amendments WHERE amendment_id = :a", a=am) == "DRAFT")
    await set_band(fx.new_position, sal, sal * 3)
    code, _ = await c.outcome(svc.activate_amendment(db, hr, am, today=fx.today))
    c.check("Khung phù hợp thì ký phụ lục được", code == 200, code)

    # ---- điều chuyển không đổi lương: không bị chặn dù lương hiện tại lệch khung ----
    b = fx.b
    await set_band(b["position_id"], 1, 2)
    transfer = fx.payload(emp=b, new_position_id=b["position_id"], new_department_id=fx.other_dept_b,
                          new_basic_salary=b["basic_salary"], effective_date=fx.eff2)
    code, detail = await c.outcome(svc.create_request(db, hr, transfer, fx.today))
    c.check("Điều chuyển giữ nguyên lương không bị chặn dù lương lệch khung", code == 200, (code, detail))


SCENARIOS = {"eligibility": scenario_eligibility, "catalog": scenario_catalog, "window": scenario_window, "apply": scenario_apply,
             "employee_create": scenario_employee_create, "catalog_admin": scenario_catalog_admin, "catalog_manage": scenario_catalog_manage, "salary_band": scenario_salary_band}


async def run_scenario(name, async_url):
    async with session_scope(async_url) as db:
        fx = await load_fixtures(db)
        checks = Checks()
        await SCENARIOS[name](db, fx, checks)
        return checks


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_promotion_edge_cases(name):
    url = validated_async_url()
    try:
        checks = asyncio.run(run_scenario(name, url))
    except NoFixture as exc:
        pytest.skip(str(exc))
    assert not checks.failures(), "\n".join(checks.failures())
