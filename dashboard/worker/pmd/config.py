"""All settings come from environment variables (.env in the project root for local runs, env_file in Docker)."""
import os
import re
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]          # project root (local) or / (docker, unused)


def _load_env(path: pathlib.Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and v and not os.getenv(k):
            os.environ[k] = v


_load_env(ROOT / ".env")

PG_URL = os.getenv("PG_URL", "").rstrip("/")                 # server url WITHOUT database name
if PG_URL and os.getenv("PG_HOST"):                          # docker-compose: "postgres" on the infra network
    PG_URL = re.sub(r"@[^/@]+$", "@" + os.environ["PG_HOST"].strip(), PG_URL)
PG_DB = os.getenv("PG_DB", "project-and-modification")
SHEET_ID = os.getenv("SHEET_ID", "1QDkqtsd8zgqj-RQxSOQ6YGVWa33THOCGwpYTFP-7u1w")
SECRETS_DIR = pathlib.Path(os.getenv("SECRETS_DIR", pathlib.Path(__file__).resolve().parents[1] / "secrets"))
MIGRATIONS_DIR = pathlib.Path(os.getenv("MIGRATIONS_DIR", ROOT / "db" / "migrations"))
SYNC_INTERVAL_MIN = float(os.getenv("SYNC_INTERVAL_MIN", "2"))
ERP_URL = os.getenv("ERP_URL", "http://192.168.1.190:8090").rstrip("/")
ERP_EVERY_HOURS = float(os.getenv("ERP_EVERY_HOURS", "6"))


def db_url(db: str | None = None) -> str:
    if not PG_URL:
        raise RuntimeError("PG_URL missing (postgresql://user:pass@host:5432, without database name)")
    return f"{PG_URL}/{db or PG_DB}"
