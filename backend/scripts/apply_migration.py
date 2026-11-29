"""Áp dụng một file trong backend/migrations lên DB trong .env. Mặc định CHỈ CHẠY THỬ (rollback).

Cách dùng (từ thư mục backend/):
    python scripts/apply_migration.py 20261130_department_positions            # chạy thử, không đổi DB
    python scripts/apply_migration.py 20261130_department_positions --apply    # áp dụng thật

Chỉ dùng cho migration viết dạng idempotent (CREATE ... IF NOT EXISTS, INSERT ... ON CONFLICT) và có BEGIN/COMMIT.
"""
import argparse
import os
import re
import sys

import psycopg2
from dotenv import load_dotenv

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("name", help="Tên migration, có hoặc không có đuôi .sql")
    parser.add_argument("--apply", action="store_true", help="Ghi thật vào DB (mặc định chỉ chạy thử rồi rollback)")
    args = parser.parse_args()

    base = os.path.join(os.path.dirname(__file__), "..")
    load_dotenv(os.path.join(base, ".env"))
    url = os.getenv("SYNC_DATABASE_URL")
    if not url:
        raise ValueError("SYNC_DATABASE_URL not found in .env")

    name = args.name if args.name.endswith(".sql") else args.name + ".sql"
    path = os.path.join(base, "migrations", name)
    if not os.path.isfile(path):
        raise SystemExit(f"Không tìm thấy {path}")
    with open(path, "r", encoding="utf-8") as f:
        sql = re.sub(r"(?m)^\s*(BEGIN|COMMIT);\s*$", "", f.read())

    conn = psycopg2.connect(url)
    conn.autocommit = False
    try:
        with conn.cursor() as cur:
            cur.execute("SET LOCAL lock_timeout = '15s'")
            cur.execute(sql)
        if args.apply:
            conn.commit()
            print(f"Đã áp dụng {name}.")
        else:
            conn.rollback()
            print(f"Chạy thử {name} thành công, đã rollback. Thêm --apply để áp dụng thật.")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    main()
