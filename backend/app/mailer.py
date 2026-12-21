"""寄信後端與寄件匣投遞。

- console：把信印在終端機（開發用）。
- gmail_api：用 OAuth refresh token 呼叫 Gmail API（HTTPS，不需要 SMTP 埠）。
"""
from __future__ import annotations

import base64
import sys
import threading
from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path
from typing import Protocol

import httpx

from . import db, services
from .config import Settings

MAX_ATTEMPTS = 5
_deliver_lock = threading.Lock()


class Mailer(Protocol):
    def send(self, message: EmailMessage) -> None: ...


class ConsoleMailer:
    def send(self, message: EmailMessage) -> None:
        body = message.get_body(preferencelist=("plain",))
        print(
            "\n".join(
                [
                    "──────── 寄出信件（console 後端，未實際寄送）────────",
                    f"From: {message['From']}",
                    f"To: {message['To']}",
                    f"Subject: {message['Subject']}",
                    "",
                    body.get_content() if body else "",
                    "────────────────────────────────────────────────",
                ]
            ),
            file=sys.stderr,
            flush=True,
        )


class MemoryMailer:
    """測試用：把信留在記憶體。"""

    def __init__(self) -> None:
        self.sent: list[EmailMessage] = []
        self.fail_with: Exception | None = None

    def send(self, message: EmailMessage) -> None:
        if self.fail_with:
            raise self.fail_with
        self.sent.append(message)


class GmailApiMailer:
    TOKEN_URL = "https://oauth2.googleapis.com/token"
    SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"

    def __init__(self, client_id: str, client_secret: str, refresh_token: str, client: httpx.Client | None = None):
        if not (client_id and client_secret and refresh_token):
            raise RuntimeError("gmail_api 需要 GMAIL_CLIENT_ID、GMAIL_CLIENT_SECRET、GMAIL_REFRESH_TOKEN")
        self._credentials = {
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        }
        self._client = client or httpx.Client(timeout=20)

    def send(self, message: EmailMessage) -> None:
        token_response = self._client.post(self.TOKEN_URL, data=self._credentials)
        if token_response.status_code != 200:
            # 不把回應內容整段記下來，避免把憑證相關資訊寫進資料庫。
            error = token_response.json().get("error", "") if token_response.content else ""
            raise RuntimeError(f"Gmail 權杖更新失敗（HTTP {token_response.status_code} {error}）")
        access_token = token_response.json()["access_token"]
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
        response = self._client.post(
            self.SEND_URL, headers={"Authorization": f"Bearer {access_token}"}, json={"raw": raw}
        )
        if response.status_code != 200:
            raise RuntimeError(f"Gmail 寄信失敗（HTTP {response.status_code}）：{response.text[:300]}")


def make_mailer(settings: Settings) -> Mailer:
    if settings.mail_backend == "console":
        return ConsoleMailer()
    if settings.mail_backend == "gmail_api":
        return GmailApiMailer(settings.gmail_client_id, settings.gmail_client_secret, settings.gmail_refresh_token)
    raise RuntimeError(f"未知的 GOAT_MAIL_BACKEND：{settings.mail_backend}")


def build_message(settings: Settings, to_email: str, subject: str, text: str, html: str) -> EmailMessage:
    message = EmailMessage()
    from_addr = settings.mail_from or "no-reply@localhost"
    message["From"] = formataddr((settings.mail_from_name, from_addr))
    message["To"] = to_email
    message["Subject"] = subject
    message.set_content(text)
    message.add_alternative(html, subtype="html")
    return message


def deliver_pending(db_path: Path, settings: Settings, mailer: Mailer) -> int:
    """寄出寄件匣裡待寄的信。每封信：短交易標成寄送中 → 交易外呼叫寄信服務 → 短交易寫回結果。"""
    sent = 0
    with _deliver_lock:
        conn = db.connect(db_path)
        try:
            while True:
                with db.tx(conn):
                    row = conn.execute(
                        "SELECT * FROM email_outbox WHERE status = 'pending' ORDER BY id LIMIT 1"
                    ).fetchone()
                    if row is None:
                        break
                    conn.execute(
                        "UPDATE email_outbox SET status = 'sending', attempts = attempts + 1 WHERE id = :id",
                        {"id": row["id"]},
                    )
                try:
                    mailer.send(build_message(settings, row["to_email"], row["subject"], row["body_text"], row["body_html"]))
                except Exception as exc:  # 寄信服務的任何錯誤都記下來，不讓它中斷其他信
                    attempts = row["attempts"] + 1
                    with db.tx(conn):
                        conn.execute(
                            "UPDATE email_outbox SET status = :st, last_error = :err WHERE id = :id",
                            {"st": "failed", "err": str(exc)[:500], "id": row["id"]},
                        )
                        if row["booking_id"]:
                            services._event(conn, row["booking_id"], "system", "email_failed", f"確認信寄送失敗（第 {attempts} 次）")
                else:
                    with db.tx(conn):
                        conn.execute(
                            "UPDATE email_outbox SET status = 'sent', sent_at = :now, last_error = '' WHERE id = :id",
                            {"now": services.now_ts(), "id": row["id"]},
                        )
                        if row["booking_id"]:
                            services._event(conn, row["booking_id"], "system", "email_sent", f"確認信已寄至 {row['to_email']}")
                    sent += 1
        finally:
            conn.close()
    return sent


def recover_outbox(db_path: Path) -> None:
    """啟動時：上次行程中斷而卡在寄送中的信，以及還沒超過重試上限的失敗信，放回待寄。"""
    conn = db.connect(db_path)
    try:
        with db.tx(conn):
            conn.execute(
                "UPDATE email_outbox SET status = 'pending' WHERE status = 'sending'"
                " OR (status = 'failed' AND attempts < :max)",
                {"max": MAX_ATTEMPTS},
            )
    finally:
        conn.close()
