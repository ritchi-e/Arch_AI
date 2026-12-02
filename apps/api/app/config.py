"""API settings (environment driven)."""
from __future__ import annotations

import os
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


class Settings:
    database_url: str = os.environ.get("DATABASE_URL", f"sqlite:///{ROOT / 'archsim.db'}")
    redis_url: str | None = os.environ.get("REDIS_URL")
    secret_key: str = os.environ.get("ARCHSIM_SECRET_KEY") or ""
    token_ttl_s: int = int(os.environ.get("ARCHSIM_TOKEN_TTL_S", 7 * 24 * 3600))
    worker_mode: str = os.environ.get("ARCHSIM_WORKER_MODE", "process")  # process | thread
    max_concurrent_runs: int = int(os.environ.get("ARCHSIM_MAX_CONCURRENT_RUNS", 4))
    cors_origins: list[str] = os.environ.get("ARCHSIM_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")
    assistant_model: str = os.environ.get("ARCHSIM_ASSISTANT_MODEL", "claude-opus-5-5")
    allow_real_execution: bool = os.environ.get("ARCHSIM_ALLOW_REAL_EXECUTION", "1") == "1"
    otlp_endpoint: str | None = os.environ.get("ARCHSIM_OTLP_ENDPOINT") or None  # e.g. http://jaeger:4318
    challenges_dir: Path = ROOT / "challenges"
    web_dist: Path = ROOT / "apps" / "web" / "dist"


settings = Settings()
if not settings.secret_key:
    key_file = ROOT / ".archsim_secret"
    if key_file.exists():
        settings.secret_key = key_file.read_text().strip()
    else:
        settings.secret_key = secrets.token_hex(32)
        try:
            key_file.write_text(settings.secret_key)
            key_file.chmod(0o600)
        except OSError:
            pass
