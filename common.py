"""Shared paths, config, state and secrets."""
import json
import os
import re
import pathlib

ROOT = pathlib.Path(__file__).parent


def _load_env(path):
    """Minimal .env reader (KEY=VALUE, # comments). Real environment variables win (Docker env_file sets them)."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip().strip('"').strip("'")
        if k.strip() and v and not os.getenv(k.strip()):
            os.environ[k.strip()] = v


_load_env(ROOT / ".env")
SECRETS = pathlib.Path(os.getenv("SECRETS_DIR", ROOT / "secrets"))
STATE = pathlib.Path(os.getenv("STATE_DIR", ROOT / "state"))
STATE.mkdir(parents=True, exist_ok=True)


def load_config():
    return json.loads((ROOT / "config.json").read_text(encoding="utf-8"))


def evolution_key():
    """EVOLUTION_API_KEY env (Docker) -> fallback ../notification-service/.env (this PC)."""
    if os.getenv("EVOLUTION_API_KEY"):
        return os.environ["EVOLUTION_API_KEY"].strip()
    env = ROOT.parent / "notification-service" / ".env"
    for line in env.read_text().splitlines():
        if line.startswith("EVOLUTION_API_KEY="):
            return line.split("=", 1)[1].strip().strip('"')
    raise RuntimeError("EVOLUTION_API_KEY missing")


def ai_key():
    """secrets/key.txt (or ANTHROPIC_API_KEY / GEMINI_API_KEY env). A key starting sk-ant- means Claude, else Gemini."""
    for k in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY"):
        if os.getenv(k):
            return os.environ[k].strip()
    return (SECRETS / "key.txt").read_text().strip()


def with_pg_host(u):
    """PG_HOST (set by docker-compose: "postgres" on the infra network) replaces the host:port of the URL."""
    h = os.getenv("PG_HOST", "").strip()
    return re.sub(r"@[^/@]+$", "@" + h, u) if u and h else u


def pg_url():
    """Postgres server URL without db name: PG_URL in .env, else secrets/pg_url.txt; '' if neither."""
    if os.getenv("PG_URL"):
        return with_pg_host(os.environ["PG_URL"].strip().rstrip("/"))
    p = SECRETS / "pg_url.txt"
    return with_pg_host(p.read_text().strip().rstrip("/")) if p.exists() else ""


def pg_db():
    """The one database for the bot and the dashboard."""
    return os.getenv("PG_DB", "project-and-modification")


def people_from_env():
    """APPROVER_L1_NAME/_NUMBER, APPROVER_L2_..., MD_..., ALERT_NUMBERS (comma separated) from .env."""
    out = {}
    for key, pre in (("approver_l1", "APPROVER_L1"), ("approver_l2", "APPROVER_L2"), ("md", "MD")):
        d = {f: os.environ[f"{pre}_{f.upper()}"].strip() for f in ("name", "number", "jid") if os.getenv(f"{pre}_{f.upper()}")}
        if d:
            out[key] = d
    if os.getenv("ALERT_NUMBERS"):
        out["alert_numbers"] = [n.strip() for n in os.environ["ALERT_NUMBERS"].split(",") if n.strip()]
    return out


def gemini_key():
    if os.getenv("GEMINI_API_KEY"):
        return os.environ["GEMINI_API_KEY"].strip()
    return (SECRETS / "key.txt").read_text().strip()


def read_state(name, default):
    p = STATE / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def write_state(name, data):
    p = STATE / name
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)
