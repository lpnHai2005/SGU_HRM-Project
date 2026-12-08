import argparse
from getpass import getpass
import os
from pathlib import Path
import re
import subprocess


REPO_ROOT = Path(__file__).resolve().parents[2]
BACKUP = REPO_ROOT / "database" / "techzone_hrm_backup_20261207171954.sql"
INIT_SQL = Path(__file__).with_name("init_local_db.sql")
REQUIRE_EMPTY_DATABASE = b"""
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_catalog.pg_tables WHERE schemaname = 'public') THEN
        RAISE EXCEPTION 'The local database already contains tables. Use a new database.';
    END IF;
END $$;
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Restore the bundled SQL backup to local PostgreSQL.")
    parser.add_argument("mode", choices=("docker", "native"))
    mode = parser.parse_args().mode

    dump, replacements = re.subn(
        rb"(?m)^CREATE SCHEMA public;(?=\r?$)",
        b"CREATE SCHEMA IF NOT EXISTS public;",
        BACKUP.read_bytes(),
    )
    if replacements != 1:
        raise SystemExit(f"Unexpected SQL format: {BACKUP.name}")

    env = os.environ.copy()
    setup = REQUIRE_EMPTY_DATABASE
    if mode == "docker":
        command = ["docker", "compose", "--env-file", "backend/.env", "exec", "-T", "db", "psql"]
    else:
        command = ["psql", "--host=127.0.0.1", "--port=5432"]
        env["PGPASSWORD"] = env.get("PGPASSWORD") or getpass("Local password for postgres: ")
        setup += INIT_SQL.read_bytes() + b"\n"

    command += [
        "--username=postgres", "--dbname=techzone_hrm", "--no-password", "--no-psqlrc",
        "--quiet", "--set=ON_ERROR_STOP=on", "--single-transaction", "--file=-",
    ]
    try:
        subprocess.run(
            command, input=setup + dump, stdout=subprocess.DEVNULL, cwd=REPO_ROOT, env=env, check=True,
        )
    except FileNotFoundError:
        raise SystemExit(f"Add {command[0]} to PATH and try again.") from None
    except subprocess.CalledProcessError as exc:
        raise SystemExit(f"Local restore failed (exit status {exc.returncode}).") from None

    print(f"Restored {BACKUP.name} into local PostgreSQL (techzone_hrm).")


if __name__ == "__main__":
    main()
