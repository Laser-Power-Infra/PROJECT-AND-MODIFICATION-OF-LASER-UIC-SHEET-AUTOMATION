"""Postgres connection + migrations (db/migrations/NNN_*.sql applied once, in order)."""
import psycopg2
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT

from . import config


def connect():
    return psycopg2.connect(config.db_url(), application_name="pmd-worker")


def ensure_database() -> None:
    admin = psycopg2.connect(config.db_url("postgres"))
    admin.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
    with admin.cursor() as c:
        c.execute("SELECT 1 FROM pg_database WHERE datname = %s", (config.PG_DB,))
        if not c.fetchone():
            c.execute(f'CREATE DATABASE "{config.PG_DB}"')
            print(f"created database {config.PG_DB}")
    admin.close()


def migrate() -> None:
    ensure_database()
    con = connect()
    with con, con.cursor() as c:
        c.execute("CREATE TABLE IF NOT EXISTS public.schema_migrations (name text PRIMARY KEY, applied_at timestamptz DEFAULT now())")
        c.execute("SELECT name FROM public.schema_migrations")
        done = {r[0] for r in c.fetchall()}
    for f in sorted(config.MIGRATIONS_DIR.glob("*.sql")):
        if f.name in done:
            continue
        with con, con.cursor() as c:
            c.execute(f.read_text(encoding="utf-8"))
            c.execute("INSERT INTO public.schema_migrations (name) VALUES (%s)", (f.name,))
        print("migration applied:", f.name)
    views = config.MIGRATIONS_DIR.parent / "views"          # idempotent, re-applied on every start
    for f in sorted(views.glob("*.sql")):
        with con, con.cursor() as c:
            c.execute(f.read_text(encoding="utf-8"))
    con.close()
