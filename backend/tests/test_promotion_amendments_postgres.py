"""Kiểm tra migration 20261129 (phụ lục hợp đồng, đề xuất thăng chức) trên PostgreSQL thật.

Cần một DB thử nghiệm đã chạy đủ migration và có dữ liệu seed (scripts/seed_clean_data.py).
Đặt PROMOTION_TEST_DATABASE_URL (psycopg2, loopback, tên DB chứa test/synthetic/fixture/e2e).
Mọi thay đổi nằm trong một transaction và luôn rollback.
"""
import ipaddress
import os
import re
from datetime import date, timedelta
from urllib.parse import urlparse

import pytest

psycopg2 = pytest.importorskip("psycopg2")

DATABASE_URL = os.getenv("PROMOTION_TEST_DATABASE_URL")


def _validated_url():
    if not DATABASE_URL:
        pytest.skip("Set PROMOTION_TEST_DATABASE_URL to run the PostgreSQL promotion/amendment checks")
    parsed = urlparse(DATABASE_URL)
    host = (parsed.hostname or "").lower()
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = host == "localhost"
    if not loopback:
        pytest.fail("Refusing PostgreSQL write test: database host must be loopback")
    if not re.search(r"(test|synthetic|fixture|e2e)", parsed.path, re.IGNORECASE):
        pytest.fail("Refusing PostgreSQL write test: database name must identify a test/synthetic database")
    return DATABASE_URL


def _try(cur, sql, params=None):
    """Chạy trong savepoint; trả về lỗi (hoặc None) mà không làm hỏng transaction."""
    cur.execute("SAVEPOINT chk")
    try:
        cur.execute(sql, params)
        cur.execute("RELEASE SAVEPOINT chk")
        return None
    except psycopg2.Error as exc:
        cur.execute("ROLLBACK TO SAVEPOINT chk")
        return exc


def _one(cur, sql, params=None):
    cur.execute(sql, params)
    row = cur.fetchone()
    return row[0] if row else None


def run_checks(cur):
    """Trả về list (tên kiểm tra, đạt/không, chi tiết). Gọi trong transaction sẽ rollback."""
    results = []

    def check(name, ok, detail=""):
        results.append((name, bool(ok), detail))

    def rejected(name, exc, pgcode):
        check(name, exc is not None and getattr(exc, "pgcode", None) == pgcode,
              f"pgcode={getattr(exc, 'pgcode', None)} {str(exc).splitlines()[0] if exc else 'không có lỗi'}")

    today = date.today()
    eff = (today.replace(day=1) + timedelta(days=32)).replace(day=1)          # đầu tháng sau
    eff2 = (eff + timedelta(days=32)).replace(day=1)                          # đầu tháng sau nữa

    cur.execute("""
        SELECT c.contract_id, c.employee_id, c.basic_salary, c.insurance_salary, c.position_id,
               c.contract_number, c.working_hours_per_week, e.position_id
        FROM contracts c JOIN employees e USING (employee_id)
        WHERE c.status = 'ACTIVE' AND c.contract_type <> 'PROBATION'
          AND c.basic_salary IS NOT NULL AND c.start_date <= %s
          AND (c.end_date IS NULL OR c.end_date >= %s)
        ORDER BY c.contract_id LIMIT 1
    """, (today, eff2))
    row = cur.fetchone()
    if not row:
        pytest.skip("Không có hợp đồng chính thức ACTIVE phù hợp để kiểm thử")
    cid, emp_id, salary, insurance, c_pos, c_number, c_hours, emp_pos = row
    user_id = _one(cur, "SELECT user_id FROM users ORDER BY user_id LIMIT 1")
    other_pos = _one(cur, "SELECT position_id FROM positions WHERE position_id <> %s ORDER BY position_id LIMIT 1", (emp_pos,))
    new_salary = float(salary) + 1_000_000

    # ---- 1. Hợp đồng đã kích hoạt: bất biến điều khoản, vẫn đổi được trạng thái/ghi chú ----
    rejected("HĐ ACTIVE không được sửa lương", _try(cur, "UPDATE contracts SET basic_salary = basic_salary + 1 WHERE contract_id = %s", (cid,)), "23514")
    rejected("HĐ ACTIVE không được sửa ngày bắt đầu", _try(cur, "UPDATE contracts SET start_date = start_date - 1 WHERE contract_id = %s", (cid,)), "23514")
    check("HĐ ACTIVE vẫn sửa được ghi chú", _try(cur, "UPDATE contracts SET notes = 'kiểm thử' WHERE contract_id = %s", (cid,)) is None)
    cur.execute("SAVEPOINT bypass")
    cur.execute("SET LOCAL app.allow_contract_term_edit = 'on'")
    check("Cờ DBA cho phép sửa điều khoản", _try(cur, "UPDATE contracts SET basic_salary = basic_salary WHERE contract_id = %s", (cid,)) is None)
    cur.execute("SET LOCAL app.allow_contract_term_edit = 'off'")
    cur.execute("RELEASE SAVEPOINT bypass")

    # ---- 2. Phụ lục: tạo / ràng buộc ----
    ins = """INSERT INTO contract_amendments
             (amendment_number, contract_id, position_id, basic_salary, insurance_salary, effective_date, status, created_by)
             VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING amendment_id"""
    err = _try(cur, ins, ("PL-2099-0001", cid, other_pos, new_salary, new_salary, eff, "DRAFT", user_id))
    check("Tạo phụ lục DRAFT cho HĐ ACTIVE", err is None, str(err))
    amend_id = _one(cur, "SELECT amendment_id FROM contract_amendments WHERE amendment_number = 'PL-2099-0001'")
    rejected("Trùng ngày hiệu lực bị chặn", _try(cur, ins, ("PL-2099-0002", cid, other_pos, new_salary, new_salary, eff, "DRAFT", user_id)), "23505")
    rejected("Ngày hiệu lực không phải ngày 1 bị chặn",
             _try(cur, ins, ("PL-2099-0003", cid, other_pos, new_salary, new_salary, eff + timedelta(days=1), "DRAFT", user_id)), "23514")
    rejected("Tạo thẳng ở trạng thái ACTIVE bị chặn",
             _try(cur, ins, ("PL-2099-0004", cid, other_pos, new_salary, new_salary, eff2, "ACTIVE", user_id)), "23514")
    rejected("Số phụ lục sai định dạng bị chặn",
             _try(cur, ins, ("PL-99-1", cid, other_pos, new_salary, new_salary, eff2, "DRAFT", user_id)), "23514")
    rejected("Phụ lục không có thay đổi nào bị chặn",
             _try(cur, "INSERT INTO contract_amendments (amendment_number, contract_id, effective_date) VALUES ('PL-2099-0005', %s, %s)", (cid, eff2)), "23514")
    rejected("Ngày hiệu lực trước ngày bắt đầu HĐ bị chặn",
             _try(cur, ins, ("PL-2099-0006", cid, other_pos, new_salary, new_salary, date(2000, 1, 1), "DRAFT", user_id)), "23514")

    terminated = _one(cur, "SELECT contract_id FROM contracts WHERE status IN ('TERMINATED', 'EXPIRED') ORDER BY contract_id LIMIT 1")
    if terminated:
        rejected("Không lập phụ lục cho HĐ đã chấm dứt/hết hạn",
                 _try(cur, ins, ("PL-2099-0007", terminated, other_pos, new_salary, new_salary, eff, "DRAFT", user_id)), "23514")

    # ---- 3. Kích hoạt phụ lục ----
    rejected("Kích hoạt khi chưa có file đã ký bị chặn",
             _try(cur, "UPDATE contract_amendments SET status = 'ACTIVE' WHERE amendment_id = %s", (amend_id,)), "23514")
    check("Kích hoạt khi đã có file đã ký",
          _try(cur, "UPDATE contract_amendments SET status = 'ACTIVE', file_url = '/uploads/pl.pdf', activated_by = %s, activated_at = now() WHERE amendment_id = %s",
               (user_id, amend_id)) is None)
    rejected("Phụ lục ACTIVE không được sửa", _try(cur, "UPDATE contract_amendments SET basic_salary = 1 WHERE amendment_id = %s", (amend_id,)), "23514")
    rejected("Phụ lục ACTIVE không được xoá", _try(cur, "DELETE FROM contract_amendments WHERE amendment_id = %s", (amend_id,)), "23514")

    # ---- 4. Điều khoản hiệu lực + payroll đọc phụ lục ----
    before = eff - timedelta(days=1)
    cur.execute("SELECT position_id, basic_salary, insurance_salary FROM fn_contract_effective_terms(%s, %s)", (cid, before))
    check("Trước ngày hiệu lực: điều khoản = hợp đồng gốc",
          cur.fetchone() == (c_pos, salary, insurance))
    cur.execute("SELECT position_id, basic_salary, insurance_salary FROM fn_contract_effective_terms(%s, %s)", (cid, eff))
    after_terms = cur.fetchone()
    check("Từ ngày hiệu lực: điều khoản = phụ lục",
          after_terms is not None and after_terms[0] == other_pos and float(after_terms[1]) == new_salary and float(after_terms[2]) == new_salary,
          str(after_terms))

    period_end = (eff + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    cur.execute("SELECT contract_id, basic_salary, insurance_salary, position_id, working_hours_per_week FROM fn_payroll_contract(%s, %s, %s)",
                (emp_id, eff, period_end))
    got = cur.fetchone()
    check("fn_payroll_contract kỳ có phụ lục trả lương mới, giữ nguyên cột khác",
          got is not None and got[0] == cid and float(got[1]) == new_salary and got[3] == other_pos and got[4] == c_hours, str(got))
    prev_start = (before.replace(day=1))
    cur.execute("SELECT contract_id, basic_salary, position_id FROM fn_payroll_contract(%s, %s, %s)", (emp_id, prev_start, before))
    got = cur.fetchone()
    check("fn_payroll_contract kỳ trước phụ lục vẫn lương gốc",
          got is not None and got[0] == cid and got[1] == salary and got[2] == c_pos, str(got))

    # ---- 5. Chức vụ tại kỳ lương (position_histories) ----
    q_pos = other_pos
    cur.execute("""INSERT INTO position_histories (employee_id, old_position_id, new_position_id, decision_number, effective_date, reason)
                   VALUES (%s, %s, %s, 'TEST-HIST-001', %s, 'kiểm thử')""", (emp_id, q_pos, emp_pos, today - timedelta(days=30)))
    check("Chức vụ trước ngày đổi = chức vụ cũ", _one(cur, "SELECT fn_employee_position_at(%s, %s)", (emp_id, today - timedelta(days=31))) == q_pos)
    check("Chức vụ từ ngày đổi = chức vụ mới", _one(cur, "SELECT fn_employee_position_at(%s, %s)", (emp_id, today - timedelta(days=30))) == emp_pos)
    check("Chức vụ hiện tại = chức vụ trong hồ sơ", _one(cur, "SELECT fn_employee_position_at(%s, %s)", (emp_id, today)) == emp_pos)
    rejected("Số quyết định lịch sử không trùng (không phân biệt hoa thường)",
             _try(cur, """INSERT INTO position_histories (employee_id, old_position_id, new_position_id, decision_number, effective_date, reason)
                          VALUES (%s, %s, %s, 'test-hist-001', %s, 'trùng')""", (emp_id, q_pos, emp_pos, today)), "23505")

    # ---- 6. Đề xuất: ràng buộc ----
    req = """INSERT INTO promotion_requests
             (employee_id, contract_id, request_type, new_position_id, new_basic_salary, effective_date,
              decision_number, reason, attachment_url, requested_by)
             VALUES (%s, %s, %s, %s, %s, %s, %s, 'kiểm thử', %s, %s)"""
    rejected("Đề xuất ngày hiệu lực không phải ngày 1 bị chặn",
             _try(cur, req, (emp_id, cid, "PROMOTION", other_pos, new_salary, eff + timedelta(days=1), "QD-T-1", None, user_id)), "23514")
    rejected("Giáng chức thiếu biên bản đồng ý bị chặn",
             _try(cur, req, (emp_id, cid, "DEMOTION", other_pos, salary, eff2, "QD-T-2", None, user_id)), "23514")
    check("Tạo đề xuất hợp lệ", _try(cur, req, (emp_id, cid, "PROMOTION", other_pos, new_salary, eff2, "QD-T-3", None, user_id)) is None)
    rejected("Mỗi nhân viên chỉ 1 đề xuất đang mở",
             _try(cur, req, (emp_id, cid, "PROMOTION", other_pos, new_salary, eff2, "QD-T-4", None, user_id)), "23505")
    cur.execute("UPDATE promotion_requests SET status = 'CANCELLED', cancel_reason = 'thử' WHERE decision_number = 'QD-T-3'")
    check("Đề xuất đã huỷ thì dùng lại được số quyết định",
          _try(cur, req, (emp_id, cid, "PROMOTION", other_pos, new_salary, eff2, "qd-t-3", None, user_id)) is None)

    # ---- 7. Hợp đồng bị chấm dứt: phụ lục nháp + đề xuất đang mở tự huỷ ----
    check("Tạo phụ lục nháp thứ hai",
          _try(cur, ins, ("PL-2099-0008", cid, other_pos, new_salary, new_salary, eff2, "DRAFT", user_id)) is None)
    cur.execute("UPDATE contracts SET status = 'TERMINATED', termination_date = %s, termination_reason = 'kiểm thử', terminated_by = %s WHERE contract_id = %s",
                (today, user_id, cid))
    check("Chấm dứt HĐ: phụ lục DRAFT tự huỷ",
          _one(cur, "SELECT status FROM contract_amendments WHERE amendment_number = 'PL-2099-0008'") == "CANCELLED")
    check("Chấm dứt HĐ: phụ lục ACTIVE giữ nguyên",
          _one(cur, "SELECT status FROM contract_amendments WHERE amendment_id = %s", (amend_id,)) == "ACTIVE")
    open_left = _one(cur, "SELECT count(*) FROM promotion_requests WHERE contract_id = %s AND status IN ('PENDING','APPROVED','SIGNED')", (cid,))
    auto_cancelled = _one(cur, "SELECT count(*) FROM promotion_requests WHERE contract_id = %s AND cancel_reason LIKE %s", (cid, "Hợp đồng%"))
    check("Chấm dứt HĐ: đề xuất đang mở tự huỷ kèm lý do", open_left == 0 and auto_cancelled >= 1, f"open={open_left} auto_cancelled={auto_cancelled}")
    return results


def test_promotion_and_amendment_rules():
    url = _validated_url()
    conn = psycopg2.connect(url)
    try:
        with conn.cursor() as cur:
            results = run_checks(cur)
        failed = [f"{name}: {detail}" for name, ok, detail in results if not ok]
        assert not failed, "\n".join(failed)
    finally:
        conn.rollback()
        conn.close()
