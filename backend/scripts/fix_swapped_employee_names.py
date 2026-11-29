"""Đảo lại first_name/last_name cho nhân viên bị lưu ngược họ/tên.

Bối cảnh: modal Thêm/Sửa nhân viên (EmployeeListPage) từng gắn ô "Họ" vào first_name
và ô "Tên" vào last_name, trong khi quy ước DB là:
    last_name  = Họ (+ đệm)   [từ migration 20261201: last_name = Họ, first_name = Tên đệm + Tên]
    first_name = Tên
    full_name  = last_name || ' ' || first_name   (generated column)
=> Nhập Họ "Nguyễn", Tên "Văn A" bị lưu thành "Văn A Nguyễn".

Script KHÔNG tự đoán và sửa hàng loạt. Mặc định chỉ chạy thử (dry-run):
  - Liệt kê các nhân viên "nghi bị ngược": first_name bắt đầu bằng một họ phổ biến
    còn last_name thì không.
  - Với các mã được chỉ định, in tên trước/sau khi đảo.
Chỉ ghi DB khi có --apply, và chỉ cho các mã truyền vào --codes.

Cách dùng (từ thư mục backend/):
    python scripts/fix_swapped_employee_names.py                       # liệt kê nghi vấn
    python scripts/fix_swapped_employee_names.py --codes TZ-031 TZ-032 # xem trước
    python scripts/fix_swapped_employee_names.py --codes TZ-031 TZ-032 --apply
"""
import argparse
import json
import os
import sys
import unicodedata

import psycopg2
from dotenv import load_dotenv

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

# Các họ phổ biến của người Việt (dùng để gợi ý nghi vấn, không dùng để tự sửa)
COMMON_SURNAMES = {
    "nguyen", "tran", "le", "pham", "hoang", "huynh", "phan", "vu", "vo", "dang",
    "bui", "do", "ho", "ngo", "duong", "ly", "truong", "dinh", "doan", "lam",
    "mai", "trinh", "luong", "cao", "ta", "ha", "quach", "thai", "chau", "luu",
    "ton", "tang", "kieu", "trieu", "la", "giang", "lai", "van", "khuc", "au",
}


def strip_accents(value: str) -> str:
    value = unicodedata.normalize("NFD", value or "")
    value = "".join(ch for ch in value if unicodedata.category(ch) != "Mn")
    return value.replace("đ", "d").replace("Đ", "D").lower()


def first_word(value: str) -> str:
    parts = strip_accents(value).split()
    return parts[0] if parts else ""


def looks_swapped(first_name: str, last_name: str) -> bool:
    return first_word(first_name) in COMMON_SURNAMES and first_word(last_name) not in COMMON_SURNAMES


def connect():
    env_path = os.path.join(os.path.dirname(__file__), "..", ".env")
    load_dotenv(env_path)
    url = os.getenv("SYNC_DATABASE_URL")
    if not url:
        raise ValueError(f"SYNC_DATABASE_URL not found in {env_path}")
    return psycopg2.connect(url)


def list_suspects(cur):
    cur.execute("""
        SELECT employee_id, employee_code, first_name, last_name, full_name
        FROM employees ORDER BY employee_id
    """)
    suspects = [r for r in cur.fetchall() if looks_swapped(r[2], r[3])]
    if not suspects:
        print("Không thấy nhân viên nào nghi bị ngược họ/tên.")
        return
    print(f"Nhân viên nghi bị ngược họ/tên ({len(suspects)}):")
    print(f"  {'ID':>5}  {'Mã':<10} {'Hiện tại':<32} -> Sau khi đảo")
    for emp_id, code, first, last, full in suspects:
        # Sau khi đảo: full_name mới = first_name cũ (Họ) + last_name cũ (Tên)
        print(f"  {emp_id:>5}  {code:<10} {full or '':<32} -> {first} {last}")
    codes = " ".join(r[1] for r in suspects)
    print("\nKiểm tra lại từng người rồi chạy:")
    print(f"  python scripts/fix_swapped_employee_names.py --codes {codes} --apply")


def swap(cur, codes, apply):
    cur.execute("""
        SELECT employee_id, employee_code, first_name, last_name, full_name
        FROM employees WHERE employee_code = ANY(%s) ORDER BY employee_id
    """, (codes,))
    rows = cur.fetchall()
    missing = sorted(set(codes) - {r[1] for r in rows})
    if missing:
        print(f"Không tìm thấy mã: {', '.join(missing)}")
    if not rows:
        return

    print(("ĐANG CẬP NHẬT" if apply else "XEM TRƯỚC (chưa ghi DB, thêm --apply để ghi)") + ":")
    for emp_id, code, first, last, full in rows:
        # Đảo: last_name mới = first_name cũ (Họ), first_name mới = last_name cũ (Tên)
        new_first, new_last = last, first
        print(f"  {code:<10} {full or '':<32} -> {new_last} {new_first}")
        if not apply:
            continue
        cur.execute(
            "UPDATE employees SET first_name = %s, last_name = %s WHERE employee_id = %s",
            (new_first, new_last, emp_id),
        )
        cur.execute("""
            INSERT INTO audit_logs (user_id, action, entity_name, entity_id, old_values, new_values, ip_address)
            VALUES (NULL, 'FIX_SWAPPED_NAME', 'employees', %s, %s::jsonb, %s::jsonb, 'script')
        """, (
            str(emp_id),
            json.dumps({"first_name": first, "last_name": last, "full_name": full}, ensure_ascii=False),
            json.dumps({"first_name": new_first, "last_name": new_last,
                        "full_name": f"{new_last} {new_first}"}, ensure_ascii=False),
        ))
    if apply:
        print(f"Đã đảo họ/tên cho {len(rows)} nhân viên.")


def main():
    parser = argparse.ArgumentParser(description="Đảo lại first_name/last_name bị lưu ngược")
    parser.add_argument("--codes", nargs="+", help="Mã nhân viên cần đảo, VD: TZ-031 TZ-DIR")
    parser.add_argument("--apply", action="store_true", help="Ghi thay đổi vào DB (mặc định chỉ xem trước)")
    args = parser.parse_args()

    if args.apply and not args.codes:
        parser.error("--apply cần đi kèm --codes")

    conn = connect()
    try:
        with conn.cursor() as cur:
            if args.codes:
                swap(cur, args.codes, args.apply)
            else:
                list_suspects(cur)
        if args.apply:
            conn.commit()
        else:
            conn.rollback()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    main()
