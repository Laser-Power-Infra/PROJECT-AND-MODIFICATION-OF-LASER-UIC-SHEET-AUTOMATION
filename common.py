"""Shared paths, config, state and secrets."""
import json
import os
import pathlib

ROOT = pathlib.Path(__file__).parent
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
    if os.getenv("ANTHROPIC_API_KEY"):
        return os.environ["ANTHROPIC_API_KEY"].strip()
    if os.getenv("GEMINI_API_KEY"):
        return os.environ["GEMINI_API_KEY"].strip()
    return (SECRETS / "key.txt").read_text().strip()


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
