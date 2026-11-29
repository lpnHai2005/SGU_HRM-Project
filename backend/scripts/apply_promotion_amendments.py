"""Áp dụng migration 20261129 (phụ lục hợp đồng + đề xuất thăng chức) lên DB trong .env.

Mặc định CHỈ CHẠY THỬ: chạy toàn bộ migration trong một transaction rồi rollback, in kết quả.
Chỉ ghi thật khi có --apply.

Cách dùng (từ thư mục backend/):
    python scripts/apply_promotion_amendments.py            # chạy thử, không thay đổi DB
    python scripts/apply_promotion_amendments.py --apply    # áp dụng thật
"""
import argparse
import os
import re
import sys

import psycopg2
from dotenv import load_dotenv

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

MIGRATION = "20261129_promotion_requests_and_contract_amendments.sql"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="Ghi thật vào DB (mặc định chỉ chạy thử rồi rollback)")
    args = parser.parse_args()

    env_path = os.path.join(os.path.dirname(__file__), "..", ".env")
    load_dotenv(env_path)
    url = os.getenv("SYNC_DATABASE_URL")
    if not url:
        raise ValueError(f"SYNC_DATABASE_URL not found in {env_path}")

    path = os.path.join(os.path.dirname(__file__), "..", "migrations", MIGRATION)
    with open(path, "r", encoding="utf-8") as f:
        sql = f.read()
    # Script tự quản lý transaction để có thể rollback khi chạy thử
    sql = re.sub(r"(?m)^\s*(BEGIN|COMMIT);\s*$", "", sql)

    conn = psycopg2.connect(url)
    conn.autocommit = False
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('public.contract_amendments')")
            if cur.fetchone()[0] is not None:
                print("Migration đã được áp dụng trước đó (bảng contract_amendments đã tồn tại). Không làm gì.")
                return
            cur.execute("SET LOCAL lock_timeout = '15s'")
            cur.execute(sql)
        if args.apply:
            conn.commit()
            print(f"Đã áp dụng {MIGRATION}.")
        else:
            conn.rollback()
            print(f"Chạy thử {MIGRATION} thành công, đã rollback. Thêm --apply để áp dụng thật.")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    main()
