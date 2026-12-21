"""設定：全部來自環境變數（可放在 backend/.env，不進版控）。"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent


def load_env_file(path: Path) -> None:
    """讀取簡單的 KEY=VALUE 檔；已存在的環境變數優先。"""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        os.environ.setdefault(key.strip(), value)


@dataclass(frozen=True)
class Settings:
    db_path: Path
    base_url: str
    cookie_secure: bool
    session_days: int
    mail_backend: str
    mail_from: str
    mail_from_name: str
    gmail_client_id: str
    gmail_client_secret: str
    gmail_refresh_token: str
    timezone: str = "Asia/Taipei"

    @classmethod
    def from_env(cls) -> "Settings":
        load_env_file(BACKEND_DIR / ".env")
        env = os.environ.get
        db_path = Path(env("GOAT_DB_PATH", "data/goat.db"))
        if not db_path.is_absolute():
            db_path = BACKEND_DIR / db_path
        return cls(
            db_path=db_path,
            base_url=env("GOAT_BASE_URL", "http://localhost:8000").rstrip("/"),
            cookie_secure=env("GOAT_COOKIE_SECURE", "0") == "1",
            session_days=int(env("GOAT_SESSION_DAYS", "30")),
            mail_backend=env("GOAT_MAIL_BACKEND", "console"),
            mail_from=env("GOAT_MAIL_FROM", ""),
            mail_from_name=env("GOAT_MAIL_FROM_NAME", "山羊青旅 G.O.A.T"),
            gmail_client_id=env("GMAIL_CLIENT_ID", ""),
            gmail_client_secret=env("GMAIL_CLIENT_SECRET", ""),
            gmail_refresh_token=env("GMAIL_REFRESH_TOKEN", ""),
        )
