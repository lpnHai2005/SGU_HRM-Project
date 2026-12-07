"""Tạo lại dữ liệu demo TechZone, chấm công từ 01/2025 đến hôm nay và lương đến tháng trước.

XÓA dữ liệu nhân sự/nghiệp vụ, giữ danh mục. Chạy trong MỘT transaction, tự kiểm tra rồi mới commit.
Cố ý không đọc .env: phải truyền URL tường minh để không vô tình chạy vào database thật.

    SEED_DATABASE_URL=postgresql://... python scripts/seed_clean_data.py --dry-run   # chạy thử rồi rollback
    SEED_DATABASE_URL=postgresql://... python scripts/seed_clean_data.py --yes-wipe  # commit thật
"""
import argparse
import calendar
import json
import os
import random
import sys
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import bcrypt
import psycopg2
from psycopg2 import sql
from psycopg2.extras import Json, execute_values

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

VN = ZoneInfo("Asia/Ho_Chi_Minh")
AS_OF = datetime.now(VN)
CUTOFF = AS_OF.date()
PERIOD_START = date(2025, 1, 1)
SCHEDULE_END = date(CUTOFF.year, CUTOFF.month, calendar.monthrange(CUTOFF.year, CUTOFF.month)[1])
HOLIDAYS = set()
HOLIDAYS_2025 = (
    (date(2025, 1, 1), "Tết Dương lịch 2025"),
    (date(2025, 1, 28), "Tết Nguyên đán (29 Tết)"),
    (date(2025, 1, 29), "Tết Nguyên đán (Mùng 1 Tết)"),
    (date(2025, 1, 30), "Tết Nguyên đán (Mùng 2 Tết)"),
    (date(2025, 1, 31), "Tết Nguyên đán (Mùng 3 Tết)"),
    (date(2025, 2, 1), "Tết Nguyên đán (Mùng 4 Tết)"),
    (date(2025, 4, 7), "Giỗ Tổ Hùng Vương (10/3 ÂL)"),
    (date(2025, 4, 30), "Ngày Chiến thắng 30/4"),
    (date(2025, 5, 1), "Ngày Quốc tế Lao động"),
    (date(2025, 9, 1), "Nghỉ liền kề Quốc khánh"),
    (date(2025, 9, 2), "Quốc khánh 2/9"),
)
DEMO_PASSWORD = "TechZone@2026"
SHIFTS = {}
ROLE = {"ADMIN": 1, "HR_MANAGER": 2, "STORE_MANAGER": 3, "EMPLOYEE": 4, "DIRECTOR": 5}
POS = {"ADMIN_SYS": 1, "HR_DIR": 2, "HR_STAFF": 3, "STORE_MGR": 4, "SALES_LEAD": 5,
       "SALES_STAFF": 6, "TECH_STAFF": 7, "CASHIER": 8, "DIRECTOR": 9}
SALARY = {"ADMIN_SYS": (15, 25), "HR_DIR": (18, 30), "HR_STAFF": (9, 14), "STORE_MGR": (14, 22),
          "SALES_LEAD": (10, 16), "SALES_STAFF": (7, 12), "TECH_STAFF": (8.5, 15),
          "CASHIER": (7.5, 11), "DIRECTOR": (50, 100)}
STORES = {1: date(2024, 1, 15), 2: date(2024, 6, 20), 3: date(2025, 2, 10),
          4: date(2025, 8, 5), 5: date(2025, 11, 12), 6: date(2026, 10, 14)}
# 9 nhân sự gốc: tài liệu, tài khoản demo và test đang nhắc tới họ. Ngày, cửa hàng, lương được chỉnh để đúng quy chế.
LEGACY = [
    dict(code="TZ-001", first="An", last="Nguyễn Văn", female=False, pos="ADMIN_SYS", store=None, role="ADMIN", mail="admin",
         personal="an.nguyen", join=date(2023, 1, 10), dob=date(1995, 4, 12), identity="079095000001", phone="0901112221",
         bank="Vietcombank CN HCM", account="1234567890", tax="8345672189", salary=21_000_000),
    dict(code="TZ-002", first="Bình", last="Trần Thị", female=True, pos="HR_DIR", store=None, role="HR_MANAGER", mail="hr_manager",
         personal="binh.tran", join=date(2023, 3, 1), dob=date(1992, 8, 25), identity="079092000002", phone="0902223332",
         bank="Techcombank CN Hội Sở", account="19038882223334", tax="8345672190", salary=22_000_000),
    dict(code="TZ-003", first="Cường", last="Lê Văn", female=False, pos="STORE_MGR", store=1, role="STORE_MANAGER", mail="store_mgr_q1",
         personal="cuong.le", join=date(2024, 1, 15), dob=date(1994, 11, 15), identity="079094000003", phone="0903334443",
         bank="Vietinbank CN Quận 1", account="102839485761", tax="8345672191", salary=16_500_000),
    dict(code="TZ-004", first="Dũng", last="Phạm Quốc", female=False, pos="SALES_STAFF", store=2, role="EMPLOYEE", mail="dung.pq",
         personal="dung.pham", join=date(2024, 5, 10), dob=date(2001, 2, 18), identity="079101000004", phone="0904445554",
         bank="Techcombank CN Tân Bình", account="19036788899999", tax="8345672192", salary=12_000_000),
    dict(code="TZ-005", first="Em", last="Hoàng Thị", female=True, pos="TECH_STAFF", store=5, role="EMPLOYEE", mail="em.ht",
         personal="em.hoang", join=date(2024, 6, 1), dob=date(2000, 9, 5), identity="079100000005", phone="0905556665",
         bank="Vietcombank CN Nam Sài Gòn", account="0381000456789", tax="8345672193", salary=9_500_000),
    dict(code="TZ-006", first="Giang", last="Vũ Trường", female=False, pos="SALES_LEAD", store=3, role="EMPLOYEE", mail="giang.vt",
         personal="giang.vu", join=date(2024, 6, 20), dob=date(1993, 7, 20), identity="079093000006", phone="0906667776",
         bank="Techcombank CN Gia Định", account="19037776665554", tax="8345672194", salary=12_000_000),
    dict(code="TZ-007", first="Hoa", last="Đỗ Mai", female=True, pos="STORE_MGR", store=3, role="STORE_MANAGER", mail="hoa.dm",
         personal="hoa.do", join=date(2024, 8, 1), dob=date(1998, 12, 10), identity="079098000007", phone="0907778887",
         bank="MB Bank CN TP.HCM", account="686899992222", tax="8345672195", salary=15_000_000),
    dict(code="TZ-008", first="Khánh", last="Ngô Quốc", female=False, pos="SALES_STAFF", store=1, role="EMPLOYEE", mail="khanh.nq",
         personal="khanh.ngo", join=date(2024, 2, 1), dob=date(1999, 5, 30), identity="079099000008", phone="0908889998",
         bank="ACB CN Bến Thành", account="090911223344", tax="8345672196", salary=8_000_000),
    dict(code="TZ-DIR", first="Vượng", last="Phạm Nguyệt", female=False, pos="DIRECTOR", store=None, role="DIRECTOR", mail="director",
         personal="vuong.pham", join=date(2024, 1, 1), dob=date(1980, 1, 1), identity="079080000009", phone="0909000001",
         bank="Vietcombank CN HCM", account="0071000123456", tax="8345672197", salary=60_000_000),
]
STORE_LINEUP = ["STORE_MGR", "SALES_LEAD", "SALES_STAFF", "SALES_STAFF", "SALES_STAFF",
                "SALES_STAFF", "TECH_STAFF", "TECH_STAFF", "CASHIER"]

# Con trước, cha sau. Các bảng sự kiện append-only được TRUNCATE riêng (trigger chặn DELETE).
# position_histories và contract_amendments trỏ tới promotion_requests, promotion_requests trỏ tới contracts.
# department_positions (danh mục phòng ban - chức vụ) là danh mục nên được giữ lại.
APPEND_ONLY = ["overtime_reconciliation_case_events", "overtime_reconciliation_events", "overtime_request_events"]
WIPE = ["overtime_reconciliation_cases", "attendance_overtime_approvals", "overtime_reconciliations",
        "overtime_requests", "mobile_attendance_proofs", "attendance_photo_proofs", "attendances",
        "work_schedule_audits", "work_schedules", "fixed_schedule_audits", "fixed_schedule_rules",
        "leave_requests", "resignation_requests", "payroll_details", "payroll_manual_adjustments", "payrolls",
        "payroll_calculation_runs", "payroll_period_bonuses", "payroll_period_overrides",
        "payroll_import_overrides", "payroll_import_batches", "commissions", "employee_sales",
        "project_members", "position_histories", "contract_amendments", "promotion_requests", "contracts", "ai_chat_action_proposals", "ai_chat_messages",
        "notification_reads", "notifications", "audit_logs", "user_roles", "users", "employees"]

MALE = ["An", "Bảo", "Cường", "Dũng", "Đạt", "Đức", "Hải", "Hiếu", "Hoàng", "Huy", "Khang", "Khoa", "Kiên",
        "Lâm", "Long", "Minh", "Nam", "Nghĩa", "Phát", "Phong", "Phúc", "Quân", "Quang", "Sơn", "Tài", "Thắng",
        "Thành", "Thịnh", "Tiến", "Trung", "Tuấn", "Việt", "Vinh"]
FEMALE = ["Anh", "Châu", "Chi", "Diệp", "Dung", "Giang", "Hà", "Hạnh", "Hiền", "Hoa", "Hương", "Lan", "Linh",
          "Loan", "Mai", "My", "Nga", "Ngân", "Ngọc", "Nhung", "Oanh", "Phương", "Quyên", "Tâm", "Thảo", "Thu",
          "Thủy", "Trang", "Trâm", "Uyên", "Vân", "Vy", "Yến"]
SURNAMES = ["Nguyễn", "Trần", "Lê", "Phạm", "Hoàng", "Huỳnh", "Phan", "Vũ", "Võ", "Đặng", "Bùi", "Đỗ", "Hồ", "Ngô", "Dương"]
MIDDLE_M = ["Văn", "Quốc", "Minh", "Đức", "Hữu", "Thanh", "Gia", "Anh"]
MIDDLE_F = ["Thị", "Ngọc", "Thu", "Mai", "Thanh", "Kim", "Bích", "Hoài"]
# Phường/xã lấy từ frontend-web/public/data/province.json (sau sáp nhập 07/2025).
# Tên đường lấy từ địa chỉ trụ sở UBND phường đã công bố, nên chắc chắn nằm trong đúng phường đó.
# Một số tên trong province.json có 2 dấu cách; giữ nguyên để form sửa nhân viên khớp đúng phường.
PERMANENT_AREAS = {
    "Thành phố Hà Nội": {"Phường Hoàn Kiếm": ["Hàng Trống"], "Phường Ba Đình": ["Trúc Bạch", "Hàng Than"], "Phường Đống Đa": ["Hoàng Cầu"]},
    "Thành phố Hải Phòng": {"Phường An Biên": ["Nguyễn Công Hòa"]},
    "Thành phố Đà Nẵng": {"Phường Hải Châu": ["Lê Hồng Phong"], "Phường Thanh Khê": ["Trần Cao Vân"],
                          "Phường Tam Kỳ": ["Hùng Vương", "Trưng Nữ Vương"], "Phường Hội An": ["Trần Hưng Đạo", "Hoàng Diệu"]},
    "Thành phố Huế": {"Phường Thuận Hóa": ["Lê Viết Lượng"]},
    "Thành phố Cần Thơ": {"Phường Ninh Kiều": ["Hòa Bình"]},
    "Thanh Hóa": {"Phường Hạc Thành": ["Đại lộ Lê Lợi"]},
    "Khánh Hòa": {"Phường Nha Trang": ["Lạc Long Quân"], "Phường Bắc Nha Trang": ["2 Tháng 4"], "Phường Tây Nha Trang": ["Lương Định Của"]},
    "Đắk Lắk": {"Phường  Buôn Ma Thuột": ["Lý Nam Đế", "Trường Chinh"]},
    "An Giang": {"Phường Rạch Giá": ["Nam Kỳ Khởi Nghĩa"]},
    "Quảng Ninh": {"Phường Hạ Long": ["Nguyễn Văn Cừ"]},
    "Lâm Đồng": {"Phường Xuân Hương - Đà Lạt": ["Đinh Tiên Hoàng"]},
    "Gia Lai": {"Phường Quy Nhơn": ["Nguyễn Huệ"]},
    "Đồng Nai": {"Phường Trấn Biên": ["Võ Thị Sáu", "Hưng Đạo Vương"]},
}
HCM = "Thành phố Hồ Chí Minh"
HCM_WARDS = {
    "Phường Sài Gòn": ["Lê Duẩn"], "Phường Tân Định": ["Nguyễn Đình Chiểu"], "Phường Bến Thành": ["Nguyễn Trãi", "Đề Thám"],
    "Phường Cầu Ông Lãnh": ["Trần Đình Xu"], "Phường Bàn Cờ": ["Nguyễn Thiện Thuật"], "Phường Xuân Hòa": ["Trần Quốc Thảo"],
    "Phường Nhiêu Lộc": ["Bà Huyện Thanh Quan"], "Phường Xóm Chiếu": ["Đoàn Như Hài"], "Phường Khánh Hội": ["Bến Vân Đồn"],
    "Phường Vĩnh Hội": ["Tôn Thất Thuyết"], "Phường Chợ Quán": ["An Dương Vương"], "Phường An Đông": ["An Dương Vương"],
    "Phường Chợ Lớn": ["Triệu Quang Phục"], "Phường Bình Tây": ["Hậu Giang"], "Phường Bình Tiên": ["Cao Văn Lầu"],
    "Phường Diên Hồng": ["Thành Thái"], "Phường Vườn Lài": ["Hùng Vương"], "Phường Hòa Hưng": ["Tam Đảo"],
    "Phường Hòa Bình": ["Lạc Long Quân"], "Phường Phú Thọ": ["Lê Đại Hành", "Bình Thới"], "Phường Minh Phụng": ["Thuận Kiều"],
    "Phường Tân Bình": ["Trường Chinh"], "Phường Tân Sơn Hòa": ["Lê Văn Sỹ"], "Phường Tân Sơn Nhất": ["Hoàng Việt"],
    "Phường Bảy Hiền": ["Lạc Long Quân"], "Phường Phú Nhuận": ["Nguyễn Văn Trỗi"], "Phường Cầu Kiệu": ["Đoàn Thị Điểm"],
    "Phường Đức Nhuận": ["Nguyễn Kiệm"], "Phường Gia Định": ["Hoàng Hoa Thám", "Phan Bội Châu"], "Phường Bình Thạnh": ["Phan Đăng Lưu"],
    "Phường Bình Lợi Trung": ["Nơ Trang Long"], "Phường Thạnh Mỹ Tây": ["Phạm Viết Chánh"], "Phường Gò Vấp": ["Quang Trung"],
    "Phường An Hội Tây": ["Phan Huy Ích"], "Phường Hạnh Thông": ["Nguyễn Văn Nghi"], "Phường  An Nhơn": ["Nguyễn Văn Lượng"],
    "Phường Thông Tây Hội": ["Nguyễn Văn Khối"], "Phường An Hội Đông": ["Thống Nhất"], "Phường Tân Phú": ["Thoại Ngọc Hầu"],
    "Phường Phú Thạnh": ["Nguyễn Sơn"], "Phường Tân Thuận": ["Huỳnh Tấn Phát"], "Phường Phú Thuận": ["Huỳnh Tấn Phát"],
    "Phường Thủ Đức": ["Nguyễn Công Trứ"], "Phường Linh Xuân": ["Kha Vạn Cân", "Hoàng Cầm"],
}
PERMANENT_AREAS[HCM] = HCM_WARDS
BANKS = ["Vietcombank CN HCM", "Techcombank CN Tân Bình", "Vietinbank CN Quận 1", "MB Bank CN TP.HCM", "ACB CN Bến Thành"]
STORE_SLUG = {1: "q1", 2: "q3", 3: "q6", 4: "bt", 5: "tb", 6: "q5"}
# Đơn nghỉ ốm/thai sản bắt buộc có minh chứng (TZ-DOC-04): dùng lại tệp đã upload trong dữ liệu cũ.
PROOF_URL = "https://res.cloudinary.com/fnh16fft/image/upload/v1793029528/techzone-leaves/4/48535d64-c01.png"
LEAVE_REASONS = {1: ["Về quê thăm gia đình", "Nghỉ phép năm đi du lịch cùng gia đình", "Giải quyết việc gia đình"],
                 3: ["Nghỉ chế độ thai sản theo quy định công ty"],
                 2: ["Sốt siêu vi, có giấy khám bệnh", "Đau dạ dày cấp, bác sĩ yêu cầu nghỉ ngơi"],
                 4: ["Đám cưới em ruột", "Tang lễ người thân"],
                 5: ["Việc cá nhân đột xuất", "Chăm người nhà nằm viện"]}
OT_REASONS = ["Tăng ca kiểm kê hàng tồn kho", "Tăng ca phụ trách đợt khuyến mãi", "Tăng ca chốt doanh thu quầy thu ngân",
              "Tăng ca nhận và sắp xếp lô hàng mới", "Tăng ca xử lý đơn bảo hành tồn"]


def addresses_for(employee_id):
    """(thường trú, hiện tại). Thường trú trải đều 14 tỉnh thành để lọc tìm kiếm; hiện tại ở TP.HCM nơi nhân viên làm việc."""
    rng = random.Random(f"address-{employee_id}")

    def pick(province, wards):
        ward = rng.choice(sorted(wards))
        return f"{rng.randint(3, 150)} {rng.choice(wards[ward])}, {ward}, {province}"

    provinces = sorted(PERMANENT_AREAS)
    province = provinces[employee_id * 5 % len(provinces)]  # bước 5 đi qua đủ 14 tỉnh thành
    permanent, current = pick(province, PERMANENT_AREAS[province]), pick(HCM, HCM_WARDS)
    while current == permanent:
        current = pick(HCM, HCM_WARDS)
    return permanent, current


def vn(day, at):
    return datetime.combine(day, at, VN)


def month_end(period):
    y, m = map(int, period.split("-"))
    return date(y, m, calendar.monthrange(y, m)[1])


def finished_periods():
    start = PERIOD_START
    while start < CUTOFF.replace(day=1):
        period = start.strftime("%Y-%m")
        yield period
        start = month_end(period) + timedelta(days=1)


def add_years(day, years):
    year = day.year + years
    return day.replace(year=year, day=min(day.day, calendar.monthrange(year, day.month)[1]))


def weekdays_between(start, end):
    day = start
    while day <= end:
        yield day
        day += timedelta(days=1)


def insert(cur, table, cols, rows):
    if rows:
        execute_values(cur, f"INSERT INTO {table} ({','.join(cols)}) VALUES %s", rows, page_size=1000)


def wipe(cur):
    cur.execute(f"TRUNCATE {','.join(APPEND_ONLY)}")
    cur.execute("SET LOCAL app.allow_contract_term_edit = 'on'")
    for table in WIPE[:-2]:
        cur.execute(f"DELETE FROM {table}")
    cur.execute("SET LOCAL app.allow_contract_term_edit = 'off'")
    # Bảng giữ lại nhưng trỏ tới users/employees: gỡ tham chiếu trước khi xóa người.
    cur.execute("""
        SELECT c.conrelid::regclass::text, a.attname FROM pg_constraint c
        JOIN pg_attribute a ON a.attrelid=c.conrelid AND a.attnum=ANY(c.conkey)
        WHERE c.contype='f' AND c.confrelid IN ('public.users'::regclass,'public.employees'::regclass)
          AND c.connamespace='public'::regnamespace""")
    wiped = set(WIPE) | set(APPEND_ONLY)
    for table, column in cur.fetchall():
        if table.replace("public.", "") not in wiped:
            cur.execute(f"UPDATE {table} SET {column}=NULL WHERE {column} IS NOT NULL")
    cur.execute("DELETE FROM users")
    cur.execute("DELETE FROM employees")
    reset_sequences(cur, set(WIPE) | set(APPEND_ONLY) | {"projects", "project_role_allowances", "public_holidays"})


def seed_calendar(cur):
    execute_values(cur, """
        INSERT INTO public_holidays (holiday_date, holiday_name) VALUES %s
        ON CONFLICT (holiday_date) DO NOTHING
    """, HOLIDAYS_2025)
    cur.execute("SELECT holiday_date FROM public_holidays WHERE holiday_date BETWEEN %s AND %s",
                (PERIOD_START, SCHEDULE_END))
    HOLIDAYS.update(day for day, in cur.fetchall())

    cur.execute("""SELECT shift_id, start_time, end_time, work_hours, COALESCE(break_minutes, 0), shift_name
                   FROM work_shifts WHERE shift_id IN (1, 2, 4) AND is_active""")
    SHIFTS.update({sid: (start, end, float(hours), pause, name) for sid, start, end, hours, pause, name in cur.fetchall()})
    if SHIFTS.keys() != {1, 2, 4}:
        raise ValueError("Thiếu ca sáng, ca chiều hoặc ca hành chính đang hoạt động.")


def build_people(rng):
    specs = [("HR_STAFF", None, "EMPLOYEE")] * 3
    for store in STORES:
        specs += [(p, store, "STORE_MANAGER" if p == "STORE_MGR" else "EMPLOYEE") for p in STORE_LINEUP]
    people = []
    for idx, person in enumerate(LEGACY, 1):
        # Hoa là cửa hàng trưởng cũ của Q6, nên chiếm một chỗ bán hàng thay vì chỗ của người kế nhiệm.
        slot = ("SALES_STAFF", 3, "EMPLOYEE") if person["code"] == "TZ-007" else (person["pos"], person["store"], person["role"])
        if slot in specs:
            specs.remove(slot)
        people.append(dict(person, id=idx, legacy=True, status="ACTIVE", resign=None,
                           shift=4 if person["store"] is None else (1 if idx % 2 else 2)))
    seen_names = {(p["last"], p["first"]) for p in people}
    seen_mail = {p["mail"] for p in people}
    for idx, (pos, store, role) in enumerate(specs, len(people) + 1):
        while True:
            female = rng.random() < 0.45
            given = rng.choice(FEMALE if female else MALE)
            surname = rng.choice(SURNAMES)
            last = f"{surname} {rng.choice(MIDDLE_F if female else MIDDLE_M)}"
            if (last, given) not in seen_names:
                seen_names.add((last, given))
                break
        initials = "".join(word[0] for word in last.split())
        base = f"store_mgr_{STORE_SLUG[store]}" if pos == "STORE_MGR" else _ascii(f"{given}.{initials}")
        mail, n = base, 1
        while mail in seen_mail:
            n += 1
            mail = f"{base}{n}"
        seen_mail.add(mail)
        if store is None:
            join = date(2023, 1, 10) + timedelta(days=rng.randint(0, 500))
        elif store == 6:
            join = STORES[6]  # chi nhánh khai trương 14/10/2026
        else:
            latest = min(STORES[store] + timedelta(days=400), date(2026, 5, 15))
            join = STORES[store] + timedelta(days=0 if pos == "STORE_MGR" else rng.randint(0, (latest - STORES[store]).days))
        lo, hi = SALARY[pos]
        dob = date(rng.randint(1978, 1985) if store is None or pos == "STORE_MGR" else rng.randint(1990, 2004),
                   rng.randint(1, 12), rng.randint(1, 28))
        people.append(dict(id=idx, code=f"TZ-{idx - 1:03d}", pos=pos, store=store, role=role, first=given, last=last,
                           female=female, mail=mail, personal=_ascii(f"{given}.{surname}"), join=join, status="ACTIVE",
                           resign=None, salary=int(rng.uniform(lo, hi) * 10) * 100_000, dob=dob,
                           identity=f"079{dob.year // 1000 - 1}{dob.year % 100:02d}{idx:06d}", phone=f"09{idx + 10000000:08d}",
                           bank=rng.choice(BANKS), account=f"19{idx + 3000000000:010d}", tax=str(8345672188 + idx),
                           shift=4 if store is None else (1 if idx % 2 else 2)))
    for p in people:
        p["username"] = p["code"].replace("-", "").lower()
    return people


def _ascii(value):
    import unicodedata
    value = value.replace("đ", "d").replace("Đ", "D")
    return "".join(c for c in unicodedata.normalize("NFD", value) if unicodedata.category(c) != "Mn").lower()


def manager_on(people, store, day):
    return next((p for p in people if p["join"] <= day <= (p["resign"] or day)
                 and assignment_on(p, day) == (store, "STORE_MGR")), None)


def assignment_on(p, day):
    change = p.get("change")
    if change and day >= change["day"]:
        return change["store"], change["position"]
    return p["store"], p["pos"]


def department_for(store, position):
    return 5 if store is not None else (1 if position in ("DIRECTOR", "ADMIN_SYS") else 2)


def apply_story(people):
    """Gán ngày diễn ra các tình huống nhân sự trên toàn bộ giai đoạn demo."""
    by_store = lambda store, pos: [p for p in people if p["store"] == store and p["pos"] == pos and not p.get("legacy")]
    legacy = {p["code"]: p for p in people}
    for code in ("TZ-006", "TZ-007"):
        legacy[code]["join"] = STORES[3]
    for offset, store in enumerate((1, 2, 3, 4)):
        by_store(store, "SALES_STAFF")[-1].update(status="PROBATION", join=CUTOFF - timedelta(days=45 - offset * 9))
    successor = by_store(3, "STORE_MGR")[0]
    successor.update(join=date(2025, 6, 2), pos="SALES_LEAD", role="EMPLOYEE", salary=13_500_000)
    legacy["TZ-005"]["store"] = 2
    story = dict(resigned=[
                     (by_store(2, "TECH_STAFF")[0], date(2025, 11, 28), "Chuyển công tác về quê"),
                     (legacy["TZ-008"], date(2026, 8, 31), "Chuyển nơi sinh sống về Đồng Nai"),
                     (legacy["TZ-007"], date(2026, 10, 15), "Theo học chương trình sau đại học"),
                 ],
                 terminated=[
                     (by_store(1, "CASHIER")[0], date(2025, 10, 31), "Tái cơ cấu quầy thu ngân sau khi hợp nhất ca"),
                     (by_store(4, "TECH_STAFF")[0], date(2026, 9, 18), "Kết thúc phân công sau khi bàn giao khu vực bảo hành"),
                 ],
                 pending=by_store(3, "SALES_STAFF")[0], rejected=by_store(4, "CASHIER")[0])
    for p, last_day, _ in story["resigned"] + story["terminated"]:
        p["resign"] = last_day

    changes = (
        (legacy["TZ-005"], STORES[5], 5, "TECH_STAFF", None, "Điều chuyển kỹ thuật viên khai trương chi nhánh Tân Bình"),
        (by_store(1, "SALES_STAFF")[0], date(2025, 8, 18), 1, "SALES_LEAD", 13_000_000, "Bổ nhiệm trưởng nhóm tư vấn bán hàng"),
        (by_store(2, "SALES_STAFF")[0], date(2026, 3, 16), 3, "SALES_STAFF", None, "Bổ sung tư vấn viên cho chi nhánh Quận 6"),
        (by_store(5, "SALES_STAFF")[0], date(2026, 6, 15), 5, "SALES_LEAD", 13_500_000, "Bổ nhiệm trưởng nhóm sau kỳ đánh giá"),
        (by_store(2, "SALES_STAFF")[1], STORES[6], 6, "SALES_STAFF", None, "Điều chuyển tư vấn viên hỗ trợ khai trương Quận 5"),
        (successor, date(2026, 10, 16), 3, "STORE_MGR", 17_000_000, "Bổ nhiệm cửa hàng trưởng Quận 6 sau bàn giao"),
    )
    for p, day, store, position, salary, reason in changes:
        if salary and day.replace(day=1) == CUTOFF.replace(day=1):
            continue
        if day <= CUTOFF:
            if not p["join"] < day:
                p["join"] = max(STORES[p["store"]], day - timedelta(days=90))
            p["change"] = dict(day=day, store=store, position=position, salary=salary, reason=reason)

    eligible_mothers = [p for p in people if p["female"] and p["store"] in (1, 2, 3)
                        and p["join"] <= date(2025, 7, 1) and p["status"] == "ACTIVE"
                        and not (p["resign"] or p.get("change") or p.get("legacy"))]
    for p, day in zip(eligible_mothers, (date(2025, 8, 11), date(2026, 2, 23), date(2026, 10, 12)), strict=False):
        if day <= CUTOFF:
            p["maternity"] = (day, day + timedelta(days=179))
            if p["maternity"][1] >= CUTOFF:
                p["status"] = "ON_LEAVE"

    for p in (by_store(1, "SALES_STAFF")[1], by_store(2, "SALES_STAFF")[1],
              by_store(3, "SALES_STAFF")[1], by_store(4, "SALES_STAFF")[1]):
        p["absence_demo"] = True
    return story


def split_name(last, first):
    """(họ + đệm, tên) -> (họ, tên đệm + tên): DB lưu last_name = họ, first_name = tên đệm + tên."""
    surname, _, middle = last.partition(" ")
    return surname, f"{middle} {first}".strip()


def seed_people(cur, rng, people, pw_hash):
    emp, users, roles = [], [], []
    for p in people:
        permanent_address, current_address = addresses_for(p["id"])
        last_name, first_name = split_name(p["last"], p["first"])
        emp.append((p["id"], p["code"], first_name, last_name, "FEMALE" if p["female"] else "MALE", p["dob"],
                    p["identity"], date(2021, 4, 12), "Cục Cảnh sát QLHC về TTXH",
                    p["phone"], f"{p['personal']}@gmail.com", f"{p['mail']}@techzone.vn", permanent_address, current_address,
                    p["store"], department_for(p["store"], p["pos"]), POS[p["pos"]],
                    4 if p["pos"] in ("HR_DIR", "HR_STAFF", "ADMIN_SYS", "STORE_MGR", "DIRECTOR") else rng.choice((1, 2, 3)),
                    p["join"], p["status"], p["account"], p["bank"], p["tax"], f"79{p['id'] + 26000000:08d}"))
        users.append((p["id"], p["id"], p["username"], pw_hash, f"{p['mail']}@techzone.vn", p["phone"], True))
        roles.append((p["id"], ROLE[p["role"]]))
    insert(cur, "employees", ["employee_id", "employee_code", "first_name", "last_name", "gender", "dob", "identity_card",
                              "identity_issued_date", "identity_issued_place", "phone", "personal_email", "company_email",
                              "permanent_address", "current_address", "store_id", "department_id", "position_id",
                              "education_level_id", "join_date", "employment_status", "bank_account_number", "bank_name",
                              "tax_code", "insurance_code"], emp)
    insert(cur, "users", ["user_id", "employee_id", "username", "password_hash", "email", "phone", "is_active"], users)
    insert(cur, "user_roles", ["user_id", "role_id"], roles)
    for store in STORES:
        manager = manager_on(people, store, CUTOFF)
        if manager:
            cur.execute("UPDATE stores SET manager_employee_id=%s WHERE store_id=%s", (manager["id"], store))


def seed_contracts(cur, rng, people, hr_user):
    rows, next_id, renewals, per_year = [], 1, 0, {}

    def add(p, ctype, start, end, status, previous=None):
        nonlocal next_id
        per_year[start.year] = per_year.get(start.year, 0) + 1
        p["ctype"] = ctype
        dept = department_for(p["store"], p["pos"])
        rows.append((next_id, f"HD-{start.year}-{per_year[start.year]:04d}", p["id"], ctype, start, end, p["salary"], p["salary"], 100,
                     40 if p["pos"] == "DIRECTOR" else 48, status, start - timedelta(days=2), hr_user, previous, POS[p["pos"]], dept,
                     vn(start, time(8)), hr_user))
        next_id += 1
        p.setdefault("contracts", []).append((next_id - 1, start, end))
        return next_id - 1

    for p in people:
        join = p["join"]
        if p["status"] == "PROBATION":
            p["contract"] = add(p, "PROBATION", join, join + timedelta(days=89), "ACTIVE")
        elif join >= date(2025, 8, 1):
            p["contract"] = add(p, "FIXED_2_YEAR", join, add_years(join, 2) - timedelta(days=1), "ACTIVE")
        elif renewals < 12 and p["store"] and not p.get("change") and not p["resign"] and add_years(join, 1) <= CUTOFF:
            renewals += 1
            first_end = add_years(join, 1) - timedelta(days=1)
            old = add(p, "FIXED_1_YEAR", join, first_end, "EXPIRED")
            start = first_end + timedelta(days=1)
            p["contract"] = add(p, "FIXED_3_YEAR", start, add_years(start, 3) - timedelta(days=1), "ACTIVE", old)
        else:
            p["contract"] = add(p, "INDEFINITE", join, None, "ACTIVE")
    insert(cur, "contracts", ["contract_id", "contract_number", "employee_id", "contract_type", "start_date", "end_date",
                              "basic_salary", "insurance_salary", "salary_percentage", "working_hours_per_week", "status",
                              "signed_date", "created_by", "previous_contract_id", "position_id", "department_id",
                              "activated_at", "activated_by"], rows)


def seed_changes(cur, people, by_role):
    hr = by_role["HR_DIR"]["id"]
    director = by_role["DIRECTOR"]["id"]
    deals = sorted((p for p in people if p.get("change")), key=lambda p: p["change"]["day"])
    for number, p in enumerate(deals, 1):
        change = p["change"]
        day, new_store, new_pos, salary = (change[key] for key in ("day", "store", "position", "salary"))
        promoted = p["pos"] != new_pos
        kind = "PROMOTION" if promoted else "TRANSFER"
        effective = month_end(day.strftime("%Y-%m")) + timedelta(days=1) if promoted else day
        requested_at = vn(day - timedelta(days=7), time(9))
        reviewed_at = requested_at + timedelta(days=2)
        signed_at = reviewed_at + timedelta(days=1)
        applied_at = vn(day, time(8))
        old_dept = department_for(p["store"], p["pos"])
        new_dept = department_for(new_store, new_pos)
        contract = next(cid for cid, start, end in p["contracts"] if start <= effective <= (end or effective))
        decision = f"QD-{day.year}-{number:04d}"
        insert(cur, "promotion_requests",
               ["request_id", "employee_id", "contract_id", "request_type", "old_position_id", "new_position_id",
                "old_department_id", "new_department_id", "old_store_id", "new_store_id", "old_basic_salary",
                "new_basic_salary", "new_insurance_salary", "effective_date", "appointment_date", "decision_number",
                "reason", "status", "requested_by", "requested_at", "reviewed_by", "reviewed_at", "applied_at"],
               [(number, p["id"], contract, kind, POS[p["pos"]], POS[new_pos], old_dept, new_dept, p["store"],
                 new_store, p["salary"], salary or p["salary"], salary, effective, day if promoted else None,
                 decision, change["reason"], "APPLIED", hr, requested_at, director, reviewed_at, applied_at)])
        insert(cur, "contract_amendments",
               ["amendment_id", "amendment_number", "contract_id", "promotion_request_id", "position_id", "store_id",
                "basic_salary", "insurance_salary", "effective_date", "status", "created_by", "created_at"],
               [(number, f"PL-{effective.year}-{number:04d}", contract, number, POS[new_pos] if promoted else None,
                 new_store if new_store != p["store"] else None, salary, salary, effective, "DRAFT", director, reviewed_at)])
        cur.execute("""UPDATE contract_amendments
                       SET status='ACTIVE', file_url=%s, signed_date=%s, activated_by=%s, activated_at=%s
                       WHERE amendment_id=%s""",
                    (f"/api/v1/contracts/amendments/{number}/pdf", signed_at.date(), director, signed_at, number))
        insert(cur, "position_histories",
               ["employee_id", "old_position_id", "new_position_id", "old_store_id", "new_store_id", "old_department_id",
                "new_department_id", "decision_number", "effective_date", "reason", "created_at", "promotion_request_id"],
               [(p["id"], POS[p["pos"]], POS[new_pos], p["store"], new_store, old_dept, new_dept,
                 decision, day, change["reason"], applied_at, number)])
        cur.execute("UPDATE employees SET store_id=%s,position_id=%s,department_id=%s WHERE employee_id=%s",
                    (new_store, POS[new_pos], new_dept, p["id"]))
        if new_pos == "STORE_MGR":
            cur.execute("UPDATE user_roles SET role_id=%s WHERE user_id=%s AND role_id=%s",
                        (ROLE["STORE_MANAGER"], p["id"], ROLE["EMPLOYEE"]))


def worker_days(p):
    """Ngày có lịch làm việc, kể cả ngày nghỉ phép để lưu trạng thái chấm công."""
    start = max(PERIOD_START, p["join"])
    end = min(SCHEDULE_END, p["resign"] or SCHEDULE_END)
    return [d for d in weekdays_between(start, end) if d.weekday() != 6 and d not in HOLIDAYS]


def seed_schedules(cur, people, hr_user):
    """Trả về {(employee_id, ngày): schedule}. Giám đốc không chấm công nên không có lịch."""
    rules, rows, schedules, next_id = [], [], {}, 1
    for p in people:
        if p["pos"] == "DIRECTOR":
            continue
        store = p["store"] or 1
        rule_start = max(PERIOD_START, p["join"])
        note = "Phân ca nhân viên thử việc" if p["status"] == "PROBATION" else "Phân ca nhân viên chính thức"
        change = p.get("change")
        assignments = [(rule_start, store, p["resign"])]
        if change and change["store"] != p["store"]:
            assignments = [(rule_start, store, change["day"] - timedelta(days=1)),
                           (change["day"], change["store"], p["resign"])]
        rule_ids = {}
        for start, assigned_store, end in assignments:
            rule_ids[assigned_store] = len(rules) + 1
            rules.append((rule_ids[assigned_store], p["id"], assigned_store, p["shift"], start, note, hr_user,
                          vn(start, time(8)) - timedelta(days=3), vn(end, time(21)) if end else None,
                          "1,2,3,4,5,6", end))
        for day in worker_days(p):
            assigned_store = assignment_on(p, day)[0] or 1
            start_t, end_t, _, _, _ = SHIFTS[p["shift"]]
            sch = dict(schedule_id=next_id, shift_id=p["shift"], store_id=assigned_store,
                       starts_at=vn(day, start_t).isoformat(), ends_at=vn(day, end_t).isoformat(), candidate_count=1)
            schedules[(p["id"], day)] = sch
            rows.append((next_id, p["id"], assigned_store, p["shift"], day, note,
                         vn(day, start_t), vn(day, end_t), rule_ids[assigned_store]))
            next_id += 1
    insert(cur, "fixed_schedule_rules", ["rule_id", "employee_id", "store_id", "shift_id", "start_date", "notes", "created_by",
                                         "created_at", "stopped_at", "weekdays", "end_date"], rules)
    insert(cur, "work_schedules", ["schedule_id", "employee_id", "store_id", "shift_id", "work_date", "notes", "starts_at",
                                   "ends_at", "fixed_rule_id"], rows)
    return schedules, next_id


def seed_leaves(cur, rng, people, by_role, schedules):
    """Tạo đơn theo lịch làm việc và trả về trạng thái công của những ngày được duyệt."""
    hr, director = by_role["HR_DIR"], by_role["DIRECTOR"]
    staff = [p for p in people if p["store"] and p["pos"] != "STORE_MGR"]
    used, rows, leave_days, used_annual = set(), [], {}, {}
    attendance_states = {1: "ANNUAL_LEAVE", 2: "SICK_LEAVE", 3: "MATERNITY_LEAVE", 4: "ANNUAL_LEAVE", 5: "UNPAID_LEAVE"}

    def pick_range(p, lo, hi, length):
        earliest = max(lo, p["join"] + timedelta(days=30))
        eligible = [d for d in weekdays_between(earliest, hi)
                    if (p["id"], d) in schedules and (p["id"], d) not in used]
        dates = set(eligible)
        windows = [list(weekdays_between(start, start + timedelta(days=length - 1))) for start in eligible]
        choices = [days for days in windows if all(day in dates for day in days)]
        return rng.choice(choices) if choices else None

    def add(p, ltype, days, status, reject=None):
        created = min(vn(days[0], time(9)) - timedelta(days=rng.randint(3, 7)), AS_OF - timedelta(days=3))
        approved = created + timedelta(hours=rng.randint(3, 20))
        hr_at = approved + timedelta(hours=rng.randint(3, 24))
        is_office_lead = p["role"] in ("HR_MANAGER", "ADMIN")
        store, position = assignment_on(p, days[0])
        manager = manager_on(people, store, days[0]) if store and position != "STORE_MGR" else None
        mgr = manager["id"] if manager else None
        store_at = approved if mgr and status in ("STORE_APPROVED", "HR_APPROVED") else None
        final_hr = hr["id"] if status == "HR_APPROVED" and not is_office_lead else None
        final_dir = director["id"] if status == "HR_APPROVED" and is_office_lead else None
        rid = len(rows) + 1
        rows.append((rid, p["id"], ltype, days[0], days[-1], float(len(days)), rng.choice(LEAVE_REASONS[ltype]),
                     PROOF_URL if ltype in (2, 3) else None, status,
                     mgr if store_at else None, store_at, "Đồng ý, đã sắp xếp người thay ca" if store_at else None,
                     final_hr, hr_at if final_hr else None, reject,
                     (mgr or hr["id"]) if reject else None, approved if reject else None, final_dir,
                     hr_at if final_dir else None, created))
        for day in days:
            key = p["id"], day
            used.add(key)
            if status == "HR_APPROVED" and key in schedules:
                leave_days[key] = attendance_states[ltype], f"Đơn nghỉ đã duyệt #{rid}"

    for p in people:
        if p.get("maternity"):
            add(p, 3, list(weekdays_between(*p["maternity"])), "HR_APPROVED")
    for period in (*finished_periods(), CUTOFF.strftime("%Y-%m")):
        start = date.fromisoformat(period + "-01")
        end = min(month_end(period), CUTOFF)
        for p in rng.sample(staff, 12):
            ltype = rng.choices((1, 2, 4, 5), (65, 12, 8, 15))[0]
            days = pick_range(p, start, end, rng.randint(1, 3))
            if not days:
                continue
            key = p["id"], start.year
            if ltype == 1:
                annual = used_annual.get(key, 0) + len(days)
                if annual > 9:
                    continue
                used_annual[key] = annual
            add(p, ltype, days, "HR_APPROVED")
    for p in (hr, by_role["ADMIN_SYS"], manager_on(people, 1, CUTOFF)):
        days = pick_range(p, date(2026, 6, 1), min(CUTOFF, date(2026, 8, 31)), 2)
        if days:
            add(p, 1, days, "HR_APPROVED")
    for p, status in zip(rng.sample(staff, 12), ("PENDING", "STORE_APPROVED", "REJECTED") * 4):
        days = pick_range(p, CUTOFF + timedelta(days=3), SCHEDULE_END, 1)
        if days:
            add(p, 1, days, status, "Không đủ nhân sự thay ca" if status == "REJECTED" else None)
    insert(cur, "leave_requests", ["request_id", "employee_id", "leave_type_id", "start_date", "end_date", "total_days", "reason", "attachment_url", "status",
                                   "store_manager_id", "store_approved_at", "store_manager_note", "hr_approver_id", "hr_approved_at",
                                   "rejection_reason", "rejected_by_id", "rejected_at", "director_approver_id",
                                   "director_approved_at", "created_at"], rows)
    return leave_days, len(rows)


def context(sch, shift_id):
    start, end, hours, pause, name = SHIFTS[shift_id]
    return dict(version=1, schedule_status="MATCHED", planned=sch,
                actual=dict(shift_id=shift_id, shift_name=name, start_time=start.isoformat(),
                            end_time=end.isoformat(), work_hours=hours, break_minutes=pause))


def attendance_row(aid, p, day, sch, rng, leave):
    store, shift = sch["store_id"], sch["shift_id"]
    start_t, end_t, _, _, _ = SHIFTS[shift]
    ctx = context(sch, shift)
    base = dict(id=aid, emp=p["id"], store=store, shift=shift, day=day, cin=None, cout=None, late=0, early=0, ot=0.0,
                hours=0.0, status="NORMAL", notes=None, ctx=ctx)
    if leave:
        return dict(base, status=leave[0], notes=leave[1])
    roll = rng.random()
    if p.get("absence_demo") and roll < 0.015:
        return dict(base, status="ABSENT", notes="Vắng không phép")
    cin = vn(day, start_t) - timedelta(minutes=rng.randint(1, 14))
    cout = vn(day, end_t) + timedelta(minutes=rng.randint(0, 8))
    late = early = 0
    status = "NORMAL"
    if roll < 0.04:      # trễ trong ân hạn
        late = rng.randint(1, 15)
        cin = vn(day, start_t) + timedelta(minutes=late)
    elif roll < 0.07:    # trễ quá ân hạn, bị phạt
        late = rng.randint(16, 70)
        cin = vn(day, start_t) + timedelta(minutes=late)
        status = "LATE"
    elif roll < 0.09:    # về sớm
        early = rng.randint(10, 60)
        cout = vn(day, end_t) - timedelta(minutes=early)
        status = "EARLY"
    elif roll < 0.095:   # vừa muộn vừa sớm
        late, early = rng.randint(16, 40), rng.randint(10, 40)
        cin = vn(day, start_t) + timedelta(minutes=late)
        cout = vn(day, end_t) - timedelta(minutes=early)
        status = "LATE_AND_EARLY"
    elif roll < 0.105:   # quên check-out: lượt mở chặn mọi lần check-in sau; TZ-DOC-08: HR xác minh, CHT không được sửa
        return dict(base, cin=cin, cout=vn(day, end_t), hours=round((vn(day, end_t) - cin).total_seconds() / 3600, 2),
                    notes="Quên check-out, HR đã xác minh phiên bất thường")
    cout = min(cout, AS_OF)
    worked = (cout - cin).total_seconds() / 3600
    return dict(base, cin=cin, cout=cout, late=late, early=early, hours=round(worked, 2), status=status)


def seed_attendance(cur, rng, people, schedules, leave_days):
    rows, att_id, index = [], 1, {}
    for p in people:
        for day in worker_days(p):
            sch = schedules.get((p["id"], day))
            if sch is None or day > CUTOFF:
                continue
            leave = leave_days.get((p["id"], day))
            if day == CUTOFF and AS_OF < datetime.fromisoformat(sch["starts_at"] if leave else sch["ends_at"]):
                continue
            row = attendance_row(att_id, p, day, sch, rng, leave)
            rows.append(row)
            index[(p["id"], day)] = row
            att_id += 1
    return rows, index, att_id


def flush_attendance(cur, rows):
    insert(cur, "attendances", ["attendance_id", "employee_id", "store_id", "shift_id", "work_date", "check_in_time",
                                "check_out_time", "late_minutes", "early_minutes", "overtime_hours", "actual_work_hours",
                                "status", "notes", "attendance_context"],
           [(r["id"], r["emp"], r["store"], r["shift"], r["day"], r["cin"], r["cout"], r["late"], r["early"], r["ot"],
             r["hours"], r["status"], r["notes"], Json(r["ctx"])) for r in rows])


def seed_overtime(cur, rng, people, by_role, schedules, att_rows, att_index, next_sched, next_att):
    hr_user = by_role["HR_DIR"]["id"]
    morning = [p for p in people if p["store"] and p["shift"] == 1 and p["pos"] != "STORE_MGR"
               and p["status"] == "ACTIVE" and not (p["resign"] or p.get("change") or p.get("maternity"))]
    extra_sched, requests, events, recon, recon_events = [], [], [], [], []
    taken = set()

    def overtime_window(day, hours):
        start = vn(day, SHIFTS[1][1])
        return start, start + timedelta(hours=hours)

    def normal_day(p, lo, hi):
        for _ in range(200):
            day = lo + timedelta(days=rng.randint(0, (hi - lo).days))
            row = att_index.get((p["id"], day))
            if row and row["status"] == "NORMAL" and row["cout"] and row["late"] == 0 \
                    and (p["id"], day) not in taken and manager_on(people, row["store"], day):
                taken.add((p["id"], day))
                return day, row
        return None, None

    def extra_day(p, day):
        """Trực Chủ nhật / ngày lễ: thêm lịch + chấm công rồi tăng ca sau ca."""
        nonlocal next_sched, next_att
        start_t, end_t, hours, _, _ = SHIFTS[1]
        sch = dict(schedule_id=next_sched, shift_id=1, store_id=p["store"], starts_at=vn(day, start_t).isoformat(),
                   ends_at=vn(day, end_t).isoformat(), candidate_count=1)
        extra_sched.append((next_sched, p["id"], p["store"], 1, day, "Trực theo kế hoạch cao điểm", vn(day, start_t), vn(day, end_t)))
        next_sched += 1
        row = dict(id=next_att, emp=p["id"], store=p["store"], shift=1, day=day, cin=vn(day, time(7, 55)),
                   cout=vn(day, end_t), late=0, early=0, ot=0.0, hours=hours, status="NORMAL", notes=None, ctx=context(sch, 1))
        next_att += 1
        att_rows.append(row)
        taken.add((p["id"], day))
        return row

    def add_request(p, day, hours, status, row=None, recon_status=None, reason_extra=None):
        rid = len(requests) + 1
        start, end = overtime_window(day, hours)
        created = min(start - timedelta(days=2), AS_OF - timedelta(hours=12))
        manager_user = manager_on(people, p["store"], day)["id"]
        confirmed = created + timedelta(hours=3)
        reviewed = created + timedelta(hours=8)
        has_review = status in ("APPROVED", "REJECTED")
        self_registered = status in ("PENDING_HR", "APPROVED", "REJECTED") and rng.random() < 0.5
        creator = p["id"] if self_registered else manager_user
        requests.append((rid, p["id"], p["store"], day, start, end, rng.choice(OT_REASONS), creator, status,
                         confirmed if status in ("PENDING_HR", "APPROVED", "REJECTED") else None,
                         confirmed if status in ("PENDING_HR", "APPROVED", "REJECTED", "EMPLOYEE_DECLINED") else None,
                         hr_user if has_review else None, reviewed if has_review else None,
                         "Không đủ ngân sách tăng ca tháng này" if status == "REJECTED" else None,
                         manager_user if status == "CANCELLED" else None, confirmed if status == "CANCELLED" else None, created))
        flow = [("CREATE", None, "DRAFT", creator, created),
                ("SUBMIT", "DRAFT", "PENDING_HR" if self_registered else "PENDING_EMPLOYEE_CONFIRMATION", creator,
                 created + timedelta(minutes=5))]
        if status in ("PENDING_HR", "APPROVED", "REJECTED") and not self_registered:
            flow.append(("EMPLOYEE_CONFIRM", "PENDING_EMPLOYEE_CONFIRMATION", "PENDING_HR", p["id"], confirmed))
        if status == "APPROVED":
            flow.append(("APPROVE", "PENDING_HR", "APPROVED", hr_user, reviewed))
        if status == "REJECTED":
            flow.append(("REJECT", "PENDING_HR", "REJECTED", hr_user, reviewed))
        if status == "EMPLOYEE_DECLINED":
            flow.append(("EMPLOYEE_DECLINE", "PENDING_EMPLOYEE_CONFIRMATION", "EMPLOYEE_DECLINED", p["id"], confirmed))
        if status == "CANCELLED":
            flow.append(("CANCEL", "PENDING_EMPLOYEE_CONFIRMATION", "CANCELLED", manager_user, confirmed))
        events.extend((rid, actor, action, frm, to, at) for action, frm, to, actor, at in flow)
        if row is None:
            return
        row["cout"] = end
        row["status"] = "OVERTIME"
        row["hours"] = round((end - row["cin"]).total_seconds() / 3600, 2)
        micro = int(hours * 3_600_000_000)
        interval = [dict(starts_at=start.astimezone(timezone.utc).isoformat(), ends_at=end.astimezone(timezone.utc).isoformat())]
        issues = []
        if recon_status == "NEEDS_REVIEW":
            row["ctx"] = dict(row["ctx"], schedule_status="SHIFT_MISMATCH")
            row["notes"] = "Chấm công lệch ca so với lịch phân công"
            micro, interval, issues = 0, [], ["SCHEDULE_SNAPSHOT_MISSING_OR_MISMATCH"]
        decided = recon_status in ("VERIFIED", "REJECTED")
        review_at = end + timedelta(days=2)
        recon.append(dict(rid=rid, emp=p["id"], store=p["store"], status=recon_status, version=2 if decided else 1, proposed=micro,
                          verified=micro if recon_status == "VERIFIED" else None, intervals=interval, att=[row["id"]], issues=issues,
                          reviewed_by=hr_user if decided else None, reviewed_at=review_at if decided else None,
                          reason="Không có xác nhận của cửa hàng trưởng" if recon_status == "REJECTED" else None,
                          calc=end + timedelta(days=1)))

    for period in finished_periods():
        start = date.fromisoformat(period + "-01")
        end = month_end(period) - timedelta(days=3)
        team = [p for p in morning if p["join"] <= start]
        for p in rng.sample(team, min(len(team), 5)):
            day, row = normal_day(p, start, end)
            if row:
                add_request(p, day, rng.choice((1, 1.5, 2, 2, 3)), "APPROVED", row, "VERIFIED")
    for day in (date(2025, 4, 27), date(2025, 9, 2), date(2026, 9, 2), date(2026, 10, 25)):
        if day <= CUTOFF - timedelta(days=3) and (day in HOLIDAYS or day.weekday() == 6):
            team = [p for p in morning if p["join"] < day and manager_on(people, p["store"], day)]
            p = rng.choice(team)
            add_request(p, day, 2, "APPROVED", extra_day(p, day), "VERIFIED")
    aug_oct = (date(2026, 8, 3), date(2026, 10, 30))
    nov = (date(2026, 11, 2), date(2026, 11, 3))
    for recon_status, lo_hi, count in (("PENDING_RECONCILIATION", nov, 3), ("NEEDS_REVIEW", (date(2026, 10, 19), date(2026, 10, 30)), 2),
                                       ("REJECTED", aug_oct, 2)):
        for _ in range(count):
            p = rng.choice(morning)
            day, row = normal_day(p, *lo_hi)
            if row:
                add_request(p, day, 2, "APPROVED", row, recon_status)
    for status, count in (("REJECTED", 3), ("EMPLOYEE_DECLINED", 2), ("CANCELLED", 2)):
        for _ in range(count):
            p = rng.choice(morning)
            day, row = normal_day(p, *aug_oct)
            if day:
                add_request(p, day, 2, status)
    for status, count in (("PENDING_HR", 3), ("PENDING_EMPLOYEE_CONFIRMATION", 2)):  # đề xuất cho ngày sắp tới
        for offset in range(count):
            day = CUTOFF + timedelta(days=3 + offset * 2)
            team = [p for p in morning if (p["id"], day) in schedules and manager_on(people, p["store"], day)]
            if team:
                add_request(rng.choice(team), day, 2, status)

    insert(cur, "work_schedules", ["schedule_id", "employee_id", "store_id", "shift_id", "work_date", "notes", "starts_at", "ends_at"], extra_sched)
    flush_attendance(cur, att_rows)
    insert(cur, "overtime_requests", ["request_id", "employee_id", "store_id", "work_date", "starts_at", "ends_at", "reason", "created_by",
                                      "status", "employee_confirmed_at", "employee_responded_at", "reviewed_by", "reviewed_at",
                                      "rejection_reason", "cancelled_by", "cancelled_at", "created_at"], requests)
    insert(cur, "overtime_request_events", ["request_id", "actor_id", "action", "from_status", "to_status", "created_at"], events)
    for r in recon:
        cur.execute("""INSERT INTO overtime_reconciliations (request_id,employee_id,store_id,status,version,source_signature,
            proposed_microseconds,verified_microseconds,eligible_intervals,attendance_ids,review_issues,reviewed_by,reviewed_at,
            decision_reason,calculated_at,created_at,updated_at) VALUES (%s,%s,%s,%s,%s,'pending',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (r["rid"], r["emp"], r["store"], r["status"], r["version"], r["proposed"], r["verified"], Json(r["intervals"]),
                     Json(r["att"]), Json(r["issues"]), r["reviewed_by"], r["reviewed_at"], r["reason"], r["calc"], r["calc"],
                     r["reviewed_at"] or r["calc"]))
    return recon, len(requests)


def finalize_reconciliations(cur, recon, hr_user):
    # Chữ ký băm cả overtime_hours/updated_at của chấm công; trigger sync đã đổi chúng nên phải tính sau cùng,
    # và tắt trigger khi ghi chữ ký để nó không đổi tiếp. Sai chữ ký thì đơn đã duyệt tự rơi về NEEDS_REVIEW.
    cur.execute("ALTER TABLE overtime_reconciliations DISABLE TRIGGER trg_sync_ot_reconciliation_to_approvals")
    cur.execute("UPDATE overtime_reconciliations SET source_signature=public.ot_reconciliation_source_signature(request_id)")
    cur.execute("ALTER TABLE overtime_reconciliations ENABLE TRIGGER trg_sync_ot_reconciliation_to_approvals")
    rows = []
    for r in recon:
        first = "NEEDS_REVIEW" if r["status"] == "NEEDS_REVIEW" else "PENDING_RECONCILIATION"
        payload = dict(status=first, version=1, proposed_microseconds=r["proposed"], verified_microseconds=None,
                       attendance_ids=r["att"], review_issues=r["issues"])
        rows.append((r["rid"], hr_user, "PREVIEW", None, first, 1, None, Json(payload), r["calc"]))
        if r["status"] in ("VERIFIED", "REJECTED"):
            action = "VERIFY" if r["status"] == "VERIFIED" else "REJECT"
            final = dict(payload, status=r["status"], version=2, verified_microseconds=r["verified"])
            rows.append((r["rid"], hr_user, action, first, r["status"], 2, r["reason"], Json(final), r["reviewed_at"]))
    insert(cur, "overtime_reconciliation_events", ["request_id", "actor_id", "action", "from_status", "to_status", "version",
                                                   "reason", "new_values", "created_at"], rows)


def seed_projects(cur, rng, people):
    added = (
        ("PRJ-Q6-OPEN-2025", "Triển khai điểm bán TechZone Quận 6", "2025-01-15", "2025-03-31", 350_000_000,
         "Lắp đặt quầy, kiểm thử POS và huấn luyện đội ngũ cửa hàng mới"),
        ("PRJ-INVENTORY-2025", "Chuẩn hóa tồn kho và luân chuyển thiết bị", "2025-05-01", "2025-07-18", 140_000_000,
         "Đối soát tồn kho giữa các chi nhánh và cập nhật quy trình bàn giao"),
        ("PRJ-BTS-2025", "Chiến dịch Tựu trường 2025", "2025-08-12", "2025-10-10", 250_000_000,
         "Chương trình laptop và phụ kiện cho học sinh, sinh viên"),
        ("PRJ-SALES-TRAINING", "Chương trình Đào tạo Kỹ năng Tư vấn Bán hàng 2026", "2026-08-10", "2026-12-15", 150_000_000,
         "Nâng cao kỹ năng tư vấn cho đội ngũ bán hàng toàn chuỗi"),
        ("PRJ-BTS-2026", "Chiến dịch Back to School 2026", "2026-06-01", "2026-07-31", 300_000_000,
         "Chương trình ưu đãi laptop cho học sinh, sinh viên"),
        ("PRJ-BLACKFRIDAY-2026", "Chiến dịch Black Friday & Cuối năm 2026", "2026-11-16", "2027-01-15", 500_000_000,
         "Khuyến mãi Black Friday và cao điểm mua sắm cuối năm"),
    )
    codes = [project[0] for project in added]
    execute_values(cur, """
        INSERT INTO projects (project_code, project_name, start_date, end_date, budget, status, description) VALUES %s
        ON CONFLICT (project_code) DO UPDATE SET project_name=EXCLUDED.project_name, start_date=EXCLUDED.start_date,
            end_date=EXCLUDED.end_date, budget=EXCLUDED.budget, status=EXCLUDED.status, description=EXCLUDED.description
    """, [(code, name, start, end, budget,
           "COMPLETED" if date.fromisoformat(end) < CUTOFF else "IN_PROGRESS" if date.fromisoformat(start) <= CUTOFF else "PLANNING",
           description) for code, name, start, end, budget, description in added])
    cur.execute("""SELECT project_id, project_code FROM projects
                   WHERE project_code=ANY(%s) ORDER BY project_code""", (codes,))
    added_ids = [pid for pid, _ in cur.fetchall()]
    standard = (("PROJECT_LEAD", 1_500_000), ("CORE_MEMBER", 1_200_000), ("MEMBER", 500_000))
    execute_values(cur, """
        INSERT INTO project_role_allowances (project_id, role_code, allowance_amount, notes) VALUES %s
        ON CONFLICT (project_id, role_code) DO NOTHING
    """, [(pid, role, amount, "Định mức theo TZ-DOC-03") for pid in added_ids for role, amount in standard])
    cur.execute("""UPDATE projects SET status='COMPLETED'
                   WHERE project_id IN (1, 2, 3) AND end_date < %s AND status='IN_PROGRESS'""", (CUTOFF,))
    cur.execute("""SELECT p.project_id, p.start_date, p.end_date, p.status, a.role_code, a.allowance_amount
                   FROM projects p JOIN project_role_allowances a USING (project_id)
                   WHERE p.project_id=ANY(%s) AND p.status IN ('COMPLETED','IN_PROGRESS')
                   ORDER BY p.start_date, p.project_id, a.role_code""", (added_ids + [1, 2, 3],))
    rows, assigned = [], {}
    for pid, start, end, status, role, amount in cur.fetchall():
        team = [p for p in people if p["join"] <= start and (p["resign"] or start) >= start
                and p.get("maternity") is None and p["id"] not in assigned.setdefault(pid, set())]
        if role in ("PROJECT_LEAD", "CORE_MEMBER", "KEY_MEMBER"):
            team = [p for p in team if assignment_on(p, start)[1] in ("STORE_MGR", "SALES_LEAD", "HR_STAFF")]
        elif role == "TECH_LEAD":
            team = [p for p in team if assignment_on(p, start)[1] == "TECH_STAFF"]
        else:
            team = [p for p in team if assignment_on(p, start)[0] is not None]
        for p in rng.sample(team, min(len(team), 4 if role == "MEMBER" else 1)):
            planned_end = end if status == "COMPLETED" else None
            if p["resign"] and (planned_end is None or p["resign"] < planned_end):
                planned_end = p["resign"]
            rows.append((pid, p["id"], role, amount, start, planned_end, planned_end is None))
            assigned[pid].add(p["id"])
    insert(cur, "project_members", ["project_id", "employee_id", "project_role", "project_allowance",
                                   "joined_date", "left_date", "is_active"], rows)
    return len(rows)


def seed_sales(cur, rng, people):
    rows = []
    for period in finished_periods():
        start, end = date.fromisoformat(period + "-01"), month_end(period)
        for p in people:
            store, pos = assignment_on(p, end)
            if pos not in ("SALES_STAFF", "SALES_LEAD") or p["join"] > end or (p["resign"] or end) < start:
                continue
            maternity = p.get("maternity")
            worked = sum(1 for day in weekdays_between(max(start, p["join"]), min(end, p["resign"] or end))
                         if maternity is None or not maternity[0] <= day <= maternity[1])
            if worked == 0:
                continue
            target = rng.choice((280, 300, 320) if pos == "SALES_LEAD" else (200, 220)) * 1_000_000
            total = target * rng.uniform(0.7, 1.35) * worked / ((end - start).days + 1)
            phone = total * rng.uniform(0.45, 0.6)
            laptop = total * rng.uniform(0.25, 0.35)
            rows.append((p["id"], store, period, round(phone, -3), round(laptop, -3),
                         round(total - phone - laptop, -3), target))
    insert(cur, "employee_sales", ["employee_id", "store_id", "salary_period", "phone_revenue", "laptop_revenue",
                                   "accessory_revenue", "target_kpi"], rows)
    return len(rows)


def run_payroll(cur, hr_user, people):
    periods = list(finished_periods())
    insert(cur, "payroll_period_bonuses", ["salary_period", "bonus_code", "bonus_name", "calculation_type", "base_amount",
                                           "applies_to", "created_by"],
           [(period, "HOLIDAY_BONUS", "Thưởng Lễ Quốc khánh 2/9", "COEFFICIENT", 1_000_000, "ALL", hr_user)
            for period in periods if period.endswith("-09")])
    transfers = [p for p in people if p.get("change") and p["change"]["store"] != p["store"]]
    for period in periods:
        end = month_end(period)
        cur.execute("CALL public.sp_calculate_monthly_commission(%s)", (period,))
        cur.execute("CALL public.sp_generate_monthly_payroll(%s,%s,NULL)", (period, hr_user))
        for p in transfers:
            # Thủ tục lấy chi nhánh hiện tại. Phiếu lịch sử dùng chi nhánh tại kỳ tính.
            store, _ = assignment_on(p, end)
            cur.execute("UPDATE payrolls SET store_id=%s WHERE salary_period=%s AND employee_id=%s",
                        (store, period, p["id"]))
        calculated_at = min(vn(end + timedelta(days=2), time(9)), AS_OF)
        cur.execute("INSERT INTO payroll_calculation_runs(salary_period,calculated_at) VALUES (%s,%s)",
                    (period, calculated_at))
        status = "CONFIRMED" if period == periods[-1] else "PAID"
        pay_day = end + timedelta(days=5) if status == "PAID" else None
        cur.execute("UPDATE payrolls SET payment_status=%s,payment_date=%s,approved_by=%s WHERE salary_period=%s",
                    (status, pay_day, hr_user, period))


def notice_days(p):
    return {"INDEFINITE": 45, "PROBATION": 3}.get(p["ctype"], 30)


def finish_people(cur, story, by_role):
    hr_user = by_role["HR_DIR"]["id"]
    rows = []
    for cases, reason_code, status in (
        (story["resigned"], "EMPLOYEE_RESIGNATION", "RESIGNED"),
        (story["terminated"], "EMPLOYER_TERMINATION", "TERMINATED"),
    ):
        for number, (p, last_day, reason) in enumerate(cases, 1):
            if status == "RESIGNED":
                submitted = last_day - timedelta(days=notice_days(p))
                rows.append((p["id"], p["contract"], submitted, last_day, reason, "APPROVED", None, last_day,
                             p["id"], hr_user, vn(submitted + timedelta(days=4), time(10)), vn(submitted, time(9))))
            cur.execute("UPDATE employees SET employment_status=%s,resignation_date=%s WHERE employee_id=%s",
                        (status, last_day, p["id"]))
            cur.execute("UPDATE users SET is_active=FALSE WHERE employee_id=%s", (p["id"],))
            saved_reason = f"[{reason_code}] [Số QĐ: QD-TV-{last_day.year}-{number:04d}] {reason}"
            cur.execute("""UPDATE contracts SET status='TERMINATED',termination_date=%s,termination_reason=%s,terminated_by=%s
                           WHERE contract_id=%s""", (last_day, saved_reason, hr_user, p["contract"]))
    p = story["pending"]
    submitted = CUTOFF - timedelta(days=2)
    rows.append((p["id"], p["contract"], submitted, submitted + timedelta(days=notice_days(p)), "Có định hướng nghề nghiệp mới",
                 "PENDING", None, None, p["id"], None, None, vn(submitted, time(9))))
    p = story["rejected"]
    submitted = CUTOFF - timedelta(days=15)
    rows.append((p["id"], p["contract"], submitted, submitted + timedelta(days=8), "Lý do cá nhân", "REJECTED",
                 "Chưa đảm bảo thời hạn báo trước theo hợp đồng", None, p["id"], hr_user,
                 vn(submitted + timedelta(days=2), time(9)), vn(submitted, time(9))))
    insert(cur, "resignation_requests", ["employee_id", "contract_id", "submitted_date", "requested_last_working_date", "reason",
                                         "status", "rejection_reason", "approved_last_working_date", "created_by", "approved_by",
                                         "approved_at", "created_at"], rows)


def seed_audit(cur, people, by_role):
    hr = by_role["HR_DIR"]["id"]
    cur.execute("""SELECT salary_period,calculated_at FROM payroll_calculation_runs ORDER BY salary_period""")
    rows = [(hr, "CALCULATE_PAYROLL", "payrolls", period, Json({"salary_period": period}), "127.0.0.1", at)
            for period, at in cur.fetchall()]
    for p in people:
        if PERIOD_START <= p["join"] <= CUTOFF:
            rows.append((hr, "EMPLOYEE_CREATED", "employee", str(p["id"]), Json({"join_date": str(p["join"])}),
                         "127.0.0.1", min(vn(p["join"], time(9)), AS_OF)))
        if p["resign"]:
            rows.append((hr, "CONTRACT_TERMINATED", "contract", str(p["contract"]),
                         Json({"termination_date": str(p["resign"])}), "127.0.0.1", vn(p["resign"], time(10))))
        if change := p.get("change"):
            action = "EMPLOYEE_TRANSFERRED" if p["pos"] == change["position"] else "EMPLOYEE_PROMOTED"
            rows.append((hr, action, "employee", str(p["id"]), Json({"effective_date": str(change["day"])}),
                         "127.0.0.1", vn(change["day"], time(8))))
    insert(cur, "audit_logs", ["user_id", "action", "entity_name", "entity_id", "new_values", "ip_address", "created_at"], rows)


def reset_sequences(cur, tables):
    cur.execute("""
        SELECT s.relname, t.relname, a.attname FROM pg_class s
        JOIN pg_depend d ON d.objid=s.oid AND d.deptype IN ('a','i') JOIN pg_class t ON t.oid=d.refobjid
        JOIN pg_attribute a ON a.attrelid=t.oid AND a.attnum=d.refobjsubid
        WHERE s.relkind='S' AND s.relnamespace='public'::regnamespace AND t.relname=ANY(%s)
        ORDER BY s.relname
    """, (sorted(tables),))
    for seq, table, column in cur.fetchall():
        relation = sql.Identifier("public", seq)
        cur.execute(sql.SQL("SELECT COALESCE(MAX({}), 0) + 1 FROM {}").format(
            sql.Identifier(column), sql.Identifier("public", table)))
        next_id = cur.fetchone()[0]
        if table not in WIPE and table not in APPEND_ONLY:
            cur.execute(sql.SQL("SELECT last_value + is_called::int FROM {}").format(relation))
            next_id = max(next_id, cur.fetchone()[0])
        # RESTART giúp rollback cả các lần gọi nextval tiếp theo.
        cur.execute(sql.SQL("ALTER SEQUENCE {} RESTART WITH {}").format(relation, sql.Literal(next_id)))


def self_check(cur, people):
    periods = list(finished_periods())
    attendance_periods = periods + [CUTOFF.strftime("%Y-%m")]
    checks = {
        "Đủ nhân viên, tài khoản và đúng trạng thái khóa": (
            """SELECT (SELECT count(*) FROM employees)=%s AND (SELECT count(*) FROM users)=%s
               AND NOT EXISTS (SELECT 1 FROM employees e JOIN users u USING(employee_id)
                    WHERE u.is_active <> (e.resignation_date IS NULL))""", (len(people), len(people))),
        "Đủ bảng công từng tháng": (
            "SELECT array_agg(DISTINCT to_char(work_date,'YYYY-MM') ORDER BY to_char(work_date,'YYYY-MM'))=%s FROM attendances",
            (attendance_periods,)),
        "Lịch phân ca và phiên chấm công khớp giờ trong danh mục ca": (
            """SELECT NOT EXISTS (
                SELECT 1 FROM work_schedules s JOIN work_shifts sh USING (shift_id)
                WHERE (s.starts_at::time, s.ends_at::time) IS DISTINCT FROM (sh.start_time, sh.end_time)
            ) AND NOT EXISTS (
                SELECT 1 FROM attendances a JOIN work_shifts sh USING (shift_id)
                WHERE ((a.attendance_context->'actual'->>'start_time')::time,
                       (a.attendance_context->'actual'->>'end_time')::time,
                       (a.attendance_context->'actual'->>'work_hours')::numeric,
                       (a.attendance_context->'actual'->>'break_minutes')::integer)
                    IS DISTINCT FROM (sh.start_time, sh.end_time, sh.work_hours, COALESCE(sh.break_minutes, 0))
            )""",),
        "Đủ công cho ca đã hoàn tất, công đúng chi nhánh và lịch ca": (
            """SELECT NOT EXISTS (
                SELECT 1 FROM work_schedules s LEFT JOIN attendances a USING (employee_id,work_date)
                WHERE s.ends_at <= %s AND (a.attendance_id IS NULL OR (a.store_id,a.shift_id)<>(s.store_id,s.shift_id)))""",
            (AS_OF,)),
        "Không có công ngoài thời gian làm việc": (
            """SELECT NOT EXISTS (SELECT 1 FROM attendances a JOIN employees e USING(employee_id)
                WHERE a.work_date < greatest(e.join_date,%s) OR a.work_date > %s
                      OR a.work_date > e.resignation_date OR a.check_in_time > %s OR a.check_out_time > %s)""",
            (PERIOD_START, CUTOFF, AS_OF, AS_OF)),
        "Có đủ vắng không phép, nghỉ phép và nghỉ thai sản": (
            """SELECT count(DISTINCT status)=3
               FROM attendances WHERE status IN ('ABSENT','ANNUAL_LEAVE','MATERNITY_LEAVE')""",),
        "Có 3 đợt thai sản, gồm đang nghỉ và đã trở lại": (
            """SELECT count(*)=3 AND count(*) FILTER (WHERE e.employment_status='ON_LEAVE')=1
               FROM leave_requests l JOIN employees e USING(employee_id)
               WHERE l.leave_type_id=3 AND l.status='HR_APPROVED' AND l.total_days=180""",),
        "Nhân viên thôi việc và chấm dứt hợp đồng có phiếu kỳ cuối": (
            """SELECT NOT EXISTS (SELECT 1 FROM employees e WHERE e.resignation_date IS NOT NULL
                  AND NOT EXISTS (SELECT 1 FROM payrolls p WHERE p.employee_id=e.employee_id
                                  AND p.salary_period=to_char(e.resignation_date,'YYYY-MM')))
               AND count(*) FILTER (WHERE employment_status='RESIGNED')=3
               AND count(*) FILTER (WHERE employment_status='TERMINATED')=2 FROM employees""",),
        "Có hợp đồng gia hạn liền mạch và nhân sự mới": (
            """SELECT (SELECT count(*) FROM contracts c JOIN contracts old ON old.contract_id=c.previous_contract_id
                       WHERE old.employee_id=c.employee_id AND old.status='EXPIRED' AND c.start_date=old.end_date+1) >= 5
               AND (SELECT count(*) FROM employees WHERE join_date >= %s) >= 4""", (CUTOFF-timedelta(days=60),)),
        "Có 3 thăng chức, 3 điều chuyển và phụ lục đang hiệu lực": (
            """SELECT count(*) FILTER (WHERE r.request_type='PROMOTION')=3 AND count(*) FILTER (WHERE r.request_type='TRANSFER')=3
               FROM promotion_requests r JOIN contract_amendments a ON a.promotion_request_id=r.request_id
               JOIN position_histories h ON h.promotion_request_id=r.request_id
               WHERE r.status='APPLIED' AND a.status='ACTIVE'""",),
        "Hợp đồng đang hiệu lực, đúng khung lương chức vụ": (
            """SELECT NOT EXISTS (
                SELECT 1 FROM employees e WHERE e.employment_status IN ('ACTIVE','ON_LEAVE','PROBATION') AND
                 (SELECT count(*) FROM contracts c WHERE c.employee_id=e.employee_id AND c.status='ACTIVE'
                  AND c.start_date<=%s AND COALESCE(c.end_date,%s)>=%s)<>1)
               AND NOT EXISTS (SELECT 1 FROM contracts c JOIN positions pos USING(position_id)
                       WHERE c.basic_salary NOT BETWEEN pos.base_salary_min AND pos.base_salary_max)
               AND NOT EXISTS (SELECT 1 FROM contract_amendments a JOIN positions pos USING(position_id)
                       WHERE a.basic_salary NOT BETWEEN pos.base_salary_min AND pos.base_salary_max)""",
            (CUTOFF, CUTOFF, CUTOFF)),
        "Đủ kỳ lương đã chốt, kỳ hiện tại để trống": (
            """SELECT array_agg(DISTINCT salary_period ORDER BY salary_period)=%s::varchar[]
               AND bool_and(CASE WHEN salary_period=%s THEN payment_status='CONFIRMED'
                                 ELSE payment_status='PAID' AND payment_date IS NOT NULL END) FROM payrolls""",
            (periods, periods[-1])),
        "Đúng số phiếu theo nhân sự đủ điều kiện từng kỳ": (
            """SELECT NOT EXISTS (
                SELECT 1 FROM unnest(%s::text[]) AS m(period) CROSS JOIN employees e
                CROSS JOIN LATERAL (
                    SELECT (m.period||'-01')::date AS lo, ((m.period||'-01')::date+interval '1 month - 1 day')::date AS hi
                ) d
                LEFT JOIN payrolls p ON p.salary_period=m.period AND p.employee_id=e.employee_id
                LEFT JOIN LATERAL fn_payroll_contract(e.employee_id,d.lo,d.hi) c ON true
                WHERE fn_payroll_employee_eligible(e.employee_id,d.lo,d.hi) <> (p.payroll_id IS NOT NULL)
                   OR (p.payroll_id IS NOT NULL AND (c.basic_salary IS DISTINCT FROM p.contract_salary
                       OR p.standard_working_days <> fn_payroll_standard_days(m.period::varchar))))""", (periods,)),
        "Quỹ Gross, bảo hiểm và Net khớp từng phiếu": (
            """SELECT NOT EXISTS (SELECT 1 FROM payrolls
                  WHERE gross_income <> total_earnings+total_allowances+total_bonuses
                     OR net_salary <> gross_income-total_deductions OR net_salary<0
                     OR total_insurance<0 OR total_insurance>total_deductions)""",),
        "Phụ cấp dự án và tăng ca đã đối soát có trong lương": (
            """SELECT (SELECT count(*) FROM projects WHERE start_date BETWEEN '2025-01-01' AND '2025-12-31')>=3
                  AND EXISTS (SELECT 1 FROM payroll_details WHERE item_code='PROJECT_ALLOWANCE')
                  AND EXISTS (SELECT 1 FROM payroll_details WHERE item_code='OVERTIME')
                  AND NOT EXISTS (SELECT 1 FROM overtime_reconciliations
                                  WHERE source_signature<>public.ot_reconciliation_source_signature(request_id))""",),
    }
    failed = []
    for label, query in checks.items():
        cur.execute(*query)
        passed = cur.fetchone()[0]
        print(f"  [{'OK' if passed else 'LỖI'}] {label}", flush=True)
        if not passed:
            failed.append(label)
    if failed:
        raise SystemExit(f"Tự kiểm tra thất bại, rollback: {failed}")
    cur.execute("""SELECT salary_period,count(*),round(sum(gross_income)),round(sum(net_salary))
                   FROM payrolls GROUP BY salary_period ORDER BY salary_period""")
    for period, count, gross, net in cur.fetchall():
        print(f"  {period}: {count:2d} phiếu, gross {gross:>11,.0f} đ, net {net:>11,.0f} đ", flush=True)


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--yes-wipe", action="store_true")
    args = parser.parse_args()
    url = os.environ.get("SEED_DATABASE_URL")
    if not url:
        raise SystemExit("Thiếu SEED_DATABASE_URL.")

    rng = random.Random(2026)
    pw_hash = bcrypt.hashpw(DEMO_PASSWORD.encode(), bcrypt.gensalt()).decode()
    people = build_people(rng)
    story = apply_story(people)
    by_role = {p["pos"]: p for p in people if p["pos"] in ("ADMIN_SYS", "DIRECTOR", "HR_DIR")}
    hr_user = by_role["HR_DIR"]["id"]

    conn = psycopg2.connect(url, connect_timeout=10)
    try:
        with conn.cursor() as cur:
            cur.execute("SET LOCAL lock_timeout='15s'")
            cur.execute("SET LOCAL statement_timeout=0")
            cur.execute("SET LOCAL search_path=public,extensions")
            cur.execute("SET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh'")
            cur.execute("SELECT pg_advisory_xact_lock(hashtext('techzone.seed_clean_data'))")
            print(f"Tạo dữ liệu công từ {PERIOD_START:%d/%m/%Y} đến {AS_OF:%d/%m/%Y %H:%M}.", flush=True)
            wipe(cur)
            seed_calendar(cur)
            seed_people(cur, rng, people, pw_hash)
            seed_contracts(cur, rng, people, hr_user)
            seed_changes(cur, people, by_role)
            schedules, next_sched = seed_schedules(cur, people, hr_user)
            leave_days, leave_count = seed_leaves(cur, rng, people, by_role, schedules)
            att_rows, att_index, next_att = seed_attendance(cur, rng, people, schedules, leave_days)
            recon, ot_count = seed_overtime(cur, rng, people, by_role, schedules, att_rows, att_index, next_sched, next_att)
            members = seed_projects(cur, rng, people)
            sales = seed_sales(cur, rng, people)
            finish_people(cur, story, by_role)
            finalize_reconciliations(cur, recon, hr_user)
            print("Tính lương bằng thủ tục PostgreSQL hiện hành.", flush=True)
            run_payroll(cur, hr_user, people)
            seed_audit(cur, people, by_role)
            reset_sequences(cur, set(WIPE) | set(APPEND_ONLY))
            print(f"Sinh xong: {len(people)} NV, {len(schedules)} lịch, {len(att_rows)} chấm công, {leave_count} đơn nghỉ, "
                  f"{ot_count} đơn OT, {members} thành viên dự án, {sales} dòng doanh số")
            self_check(cur, people)
        if args.yes_wipe:
            conn.commit()
            print("Đã COMMIT.")
        else:
            conn.rollback()
            print("Dry-run: đã ROLLBACK, database không đổi.")
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    main()
