import os
import sys
import psycopg2

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.core.config import settings

sys.stdout.reconfigure(encoding='utf-8')

migration_file = os.path.join(
    os.path.dirname(__file__), "..", "migrations", "20261104_standardize_payroll_shift_hours_and_unpaid_deductions.sql"
)

print(f"Reading migration file: {migration_file}...")
with open(migration_file, "r", encoding="utf-8") as f:
    sql_script = f.read()

print(f"Connecting to PostgreSQL ({settings.DATABASE_MODE})...")
conn = psycopg2.connect(settings.SYNC_DATABASE_URL)
conn.autocommit = True
cur = conn.cursor()

print("Executing migration script...")
cur.execute(sql_script)

print("Migration script executed successfully!")

# Verify columns in payrolls
cur.execute("""
    SELECT column_name, data_type, column_default 
    FROM information_schema.columns 
    WHERE table_name = 'payrolls' AND column_name IN ('daily_standard_hours', 'absent_days')
    ORDER BY column_name;
""")
print("\nVerifying payrolls columns:")
for row in cur.fetchall():
    print(f"  - {row[0]}: {row[1]} (default: {row[2]})")

# Verify functions and procedures
cur.execute("""
    SELECT proname, prokind 
    FROM pg_proc 
    WHERE proname IN ('fn_employee_daily_standard_hours', 'fn_sync_ot_reconciliation_to_approvals', 'sp_generate_monthly_payroll');
""")
print("\nVerifying procedures & functions:")
for row in cur.fetchall():
    kind = "FUNCTION" if row[1] == "f" else "PROCEDURE"
    print(f"  - {row[0]}: {kind}")

cur.close()
conn.close()
print("\nDatabase migration completed & verified!")

