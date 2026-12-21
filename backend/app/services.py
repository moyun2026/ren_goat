"""訂房的商業邏輯：建單、客人同意與回報、先付先贏、店家確認、逾期。

所有寫入都在 db.tx() 內完成，交易內不呼叫任何外部 API；寄信只寫入 email_outbox。
"""
from __future__ import annotations

import re
import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from . import emails, security
from .db import tx

TAIPEI = ZoneInfo("Asia/Taipei")
HOLDING = ("reported", "confirmed")  # 佔用房間的狀態
PAYMENT_METHODS = ("bank_transfer", "linepay_qr")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

STATUS_LABELS = {
    "pending": "待付款",
    "reported": "已回報待對帳",
    "confirmed": "已確認",
    "closed": "已關閉付款",
    "expired": "逾期",
    "cancelled": "已取消",
}

DEFAULT_SETTINGS = {
    "bank_name": "",
    "bank_branch": "",
    "bank_account": "",
    "bank_holder": "",
    "linepay_qr_url": "",
    "cancel_method": "如需取消或更改訂房，請透過 LINE 官方帳號 @719wssto 告知訂單編號與姓名。",
    "contact_line": "@719wssto",
    "link_valid_hours": "72",
    "free_cancel_days": "7",
}

DEFAULT_NOTICE = """入住與退房
入住時間為 15:00 後，退房時間為 11:00 前。（範例）

訂金與付款
請於專屬連結有效期限內支付訂金，餘款於入住當日付清。完成付款回報後才會為您保留房間。（範例）

取消與更改
入住日七天前取消可全額退還訂金，詳細規定請洽詢。（範例）

住宿規範
全館禁菸，晚間 22:00 後請降低音量。（範例）
"""


class DomainError(Exception):
    """可直接顯示給使用者的錯誤。status 是對應的 HTTP 狀態碼。"""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


# ── 時間 ─────────────────────────────────────────────

def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def ts(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def now_ts() -> str:
    return ts(utcnow())


def parse_ts(value: str) -> datetime:
    """接受 ISO 8601；沒有時區的視為台北時間。"""
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        raise DomainError("時間格式不正確")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=TAIPEI)
    return dt


def parse_date(value: str, label: str) -> date:
    try:
        return date.fromisoformat(value)
    except (ValueError, TypeError):
        raise DomainError(f"{label}格式不正確")


# ── 設定與須知 ───────────────────────────────────────

def get_settings(conn: sqlite3.Connection) -> dict[str, str]:
    result = dict(DEFAULT_SETTINGS)
    for row in conn.execute("SELECT key, value FROM settings"):
        if row["key"] in result:
            result[row["key"]] = row["value"]
    return result


def update_settings(conn: sqlite3.Connection, changes: dict[str, str]) -> dict[str, str]:
    clean: dict[str, str] = {}
    for key, value in changes.items():
        if key not in DEFAULT_SETTINGS:
            raise DomainError(f"未知的設定：{key}")
        value = str(value).strip()
        if key in ("link_valid_hours", "free_cancel_days"):
            if not value.isdigit() or not (0 < int(value) <= 24 * 365):
                raise DomainError("時數與天數必須是正整數")
        if key == "linepay_qr_url" and value and not (
            value.startswith("https://") or (value.startswith("/") and not value.startswith("//"))
        ):
            raise DomainError("LINE Pay 收款碼圖片網址必須以 https:// 或 / 開頭")
        clean[key] = value
    now = now_ts()
    with tx(conn):
        for key, value in clean.items():
            updated = conn.execute(
                "UPDATE settings SET value = :v, updated_at = :now WHERE key = :k", {"k": key, "v": value, "now": now}
            ).rowcount
            if not updated:
                conn.execute(
                    "INSERT INTO settings (key, value, updated_at) VALUES (:k, :v, :now)",
                    {"k": key, "v": value, "now": now},
                )
    return get_settings(conn)


def available_methods(settings: dict[str, str]) -> list[str]:
    methods = []
    if settings["bank_account"]:
        methods.append("bank_transfer")
    if settings["linepay_qr_url"]:
        methods.append("linepay_qr")
    return methods


def current_notice(conn: sqlite3.Connection) -> sqlite3.Row:
    row = conn.execute("SELECT id, body, created_at FROM notices ORDER BY id DESC LIMIT 1").fetchone()
    if row is None:
        with tx(conn):
            conn.execute(
                "INSERT INTO notices (body, created_at) VALUES (:b, :now)", {"b": DEFAULT_NOTICE, "now": now_ts()}
            )
        row = conn.execute("SELECT id, body, created_at FROM notices ORDER BY id DESC LIMIT 1").fetchone()
    return row


def set_notice(conn: sqlite3.Connection, staff_id: int, body: str) -> sqlite3.Row:
    body = body.strip()
    if not body:
        raise DomainError("訂房須知不可空白")
    with tx(conn):
        conn.execute(
            "INSERT INTO notices (body, created_by, created_at) VALUES (:b, :s, :now)",
            {"b": body + "\n", "s": staff_id, "now": now_ts()},
        )
    return current_notice(conn)


def parse_notice(body: str) -> list[dict[str, str]]:
    """須知文字以空行分段，每段第一行是標題、其餘是內文。"""
    items = []
    for block in re.split(r"\n\s*\n", body.strip()):
        lines = [line.strip() for line in block.strip().splitlines() if line.strip()]
        if lines:
            items.append({"title": lines[0], "text": "\n".join(lines[1:])})
    return items


# ── 房型 ─────────────────────────────────────────────

def list_room_types(conn: sqlite3.Connection, include_inactive: bool = True) -> list[dict]:
    sql = "SELECT * FROM room_types"
    if not include_inactive:
        sql += " WHERE is_active = 1"
    return [dict(r) for r in conn.execute(sql + " ORDER BY sort_order, id")]


def _clean_room_type(data: dict[str, Any], partial: bool) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    if "name" in data or not partial:
        name = str(data.get("name", "")).strip()
        if not name or len(name) > 40:
            raise DomainError("房型名稱必填，最多 40 字")
        clean["name"] = name
    for key, minimum, default in (("capacity", 1, None), ("base_price", 0, 0), ("quantity", 1, 1), ("sort_order", 0, 0)):
        if key in data and data[key] is not None:
            value = data[key]
            if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
                raise DomainError(f"{key} 必須是不小於 {minimum} 的整數")
            clean[key] = value
        elif not partial:
            if default is None:
                raise DomainError(f"缺少 {key}")
            clean[key] = default
    if "is_active" in data and data["is_active"] is not None:
        clean["is_active"] = 1 if data["is_active"] else 0
    return clean


def create_room_type(conn: sqlite3.Connection, data: dict[str, Any]) -> dict:
    clean = _clean_room_type(data, partial=False)
    clean.setdefault("is_active", 1)
    clean["created_at"] = now_ts()
    try:
        with tx(conn):
            cur = conn.execute(
                "INSERT INTO room_types (name, capacity, base_price, quantity, is_active, sort_order, created_at)"
                " VALUES (:name, :capacity, :base_price, :quantity, :is_active, :sort_order, :created_at)",
                clean,
            )
    except sqlite3.IntegrityError:
        raise DomainError("已有同名的房型", 409)
    return dict(conn.execute("SELECT * FROM room_types WHERE id = :id", {"id": cur.lastrowid}).fetchone())


def update_room_type(conn: sqlite3.Connection, room_type_id: int, data: dict[str, Any]) -> dict:
    clean = _clean_room_type(data, partial=True)
    if conn.execute("SELECT 1 FROM room_types WHERE id = :id", {"id": room_type_id}).fetchone() is None:
        raise DomainError("找不到房型", 404)
    if clean:
        assignments = ", ".join(f"{k} = :{k}" for k in clean)  # 欄位名來自白名單
        try:
            with tx(conn):
                conn.execute(f"UPDATE room_types SET {assignments} WHERE id = :id", {**clean, "id": room_type_id})
        except sqlite3.IntegrityError:
            raise DomainError("已有同名的房型", 409)
    return dict(conn.execute("SELECT * FROM room_types WHERE id = :id", {"id": room_type_id}).fetchone())


# ── 訂單：共用 ───────────────────────────────────────

def _event(conn, booking_id: int, actor: str, event: str, detail: str = "", staff_id: int | None = None) -> None:
    conn.execute(
        "INSERT INTO booking_events (booking_id, actor_type, staff_id, event, detail, created_at)"
        " VALUES (:b, :a, :s, :e, :d, :now)",
        {"b": booking_id, "a": actor, "s": staff_id, "e": event, "d": detail, "now": now_ts()},
    )


def expire_due(conn: sqlite3.Connection) -> None:
    """把過了期限仍待付款的訂單標成逾期。必須在交易內呼叫。"""
    now = now_ts()
    due = conn.execute(
        "SELECT id FROM bookings WHERE status = 'pending' AND expires_at <= :now", {"now": now}
    ).fetchall()
    for row in due:
        conn.execute(
            "UPDATE bookings SET status = 'expired', updated_at = :now WHERE id = :id", {"now": now, "id": row["id"]}
        )
        _event(conn, row["id"], "system", "expired", "專屬連結已過有效期限")


def sweep_expired(conn: sqlite3.Connection) -> None:
    if conn.execute(
        "SELECT 1 FROM bookings WHERE status = 'pending' AND expires_at <= :now LIMIT 1", {"now": now_ts()}
    ).fetchone():
        with tx(conn):
            expire_due(conn)


def remaining_capacity(conn, room_type_id: int, check_in: str, check_out: str, exclude_id: int | None = None) -> int:
    """指定房型在 [check_in, check_out) 每一晚中，最少還剩幾間（只計已回報與已確認的訂單）。"""
    quantity = conn.execute("SELECT quantity FROM room_types WHERE id = :id", {"id": room_type_id}).fetchone()["quantity"]
    holders = conn.execute(
        "SELECT check_in, check_out, room_count FROM bookings"
        " WHERE room_type_id = :rt AND status IN ('reported', 'confirmed')"
        " AND check_in < :co AND check_out > :ci AND id <> :ex",
        {"rt": room_type_id, "ci": check_in, "co": check_out, "ex": exclude_id if exclude_id is not None else -1},
    ).fetchall()
    worst = 0
    night = date.fromisoformat(check_in)
    last = date.fromisoformat(check_out)
    while night < last:
        key = night.isoformat()
        used = sum(h["room_count"] for h in holders if h["check_in"] <= key < h["check_out"])
        worst = max(worst, used)
        night += timedelta(days=1)
    return quantity - worst


def _close_losers(conn, winner: sqlite3.Row) -> list[int]:
    """winner 剛佔用房間後，把同房型、日期重疊且已放不下的待付款訂單關閉。"""
    closed = []
    others = conn.execute(
        "SELECT id, check_in, check_out, room_count FROM bookings"
        " WHERE room_type_id = :rt AND status = 'pending' AND id <> :id"
        " AND check_in < :co AND check_out > :ci",
        {"rt": winner["room_type_id"], "id": winner["id"], "ci": winner["check_in"], "co": winner["check_out"]},
    ).fetchall()
    for other in others:
        if remaining_capacity(conn, winner["room_type_id"], other["check_in"], other["check_out"], other["id"]) < other[
            "room_count"
        ]:
            conn.execute(
                "UPDATE bookings SET status = 'closed', close_reason = 'taken', updated_at = :now WHERE id = :id",
                {"now": now_ts(), "id": other["id"]},
            )
            _event(conn, other["id"], "system", "closed", f"同房型同日期已由訂單 {winner['code']} 先完成付款回報")
            closed.append(other["id"])
    return closed


def _row(conn, booking_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM bookings WHERE id = :id", {"id": booking_id}).fetchone()
    if row is None:
        raise DomainError("找不到訂單", 404)
    return row


def booking_link(base_url: str, token: str) -> str:
    return f"{base_url}/b/{token}"


def serialize_booking(conn, row: sqlite3.Row, base_url: str) -> dict:
    data = dict(row)
    token = data.pop("token")
    data["link"] = booking_link(base_url, token)
    room = conn.execute("SELECT name FROM room_types WHERE id = :id", {"id": row["room_type_id"]}).fetchone()
    data["room_type_name"] = room["name"]
    data["nights"] = (date.fromisoformat(row["check_out"]) - date.fromisoformat(row["check_in"])).days
    data["status_label"] = STATUS_LABELS[row["status"]]
    data["balance_amount"] = row["total_amount"] - row["deposit_amount"]
    return data


def default_free_cancel_until(check_in: date, days: int) -> str | None:
    """入住日前 days 天的當天 23:59（台北時間）；若已經過了就沒有免費取消期。"""
    deadline = datetime.combine(check_in - timedelta(days=days), time(23, 59), tzinfo=TAIPEI)
    return ts(deadline) if deadline > utcnow() else None


# ── 訂單：店家操作 ───────────────────────────────────

_CORE_FIELDS = (
    "guest_name", "guest_phone", "guest_email", "check_in", "check_out", "room_type_id",
    "room_count", "guest_count", "total_amount", "deposit_amount", "guest_note",
)
_TERMS_FIELDS = ("check_in", "check_out", "room_type_id", "room_count", "total_amount", "deposit_amount")


def _validate_booking(conn, b: dict[str, Any]) -> None:
    b["guest_name"] = str(b["guest_name"]).strip()
    b["guest_phone"] = str(b.get("guest_phone") or "").strip()
    b["guest_email"] = str(b["guest_email"]).strip()
    if not b["guest_name"] or len(b["guest_name"]) > 60:
        raise DomainError("請填寫客人姓名（最多 60 字）")
    if not EMAIL_RE.match(b["guest_email"]) or len(b["guest_email"]) > 254:
        raise DomainError("Email 格式不正確")
    if len(b["guest_phone"]) > 30:
        raise DomainError("電話過長")
    check_in = parse_date(b["check_in"], "入住日期")
    check_out = parse_date(b["check_out"], "退房日期")
    if check_out <= check_in:
        raise DomainError("退房日期必須晚於入住日期")
    if (check_out - check_in).days > 90:
        raise DomainError("單筆訂房最多 90 晚")
    for key, minimum in (("room_count", 1), ("guest_count", 1), ("total_amount", 0), ("deposit_amount", 0)):
        if not isinstance(b[key], int) or isinstance(b[key], bool) or b[key] < minimum:
            raise DomainError(f"{key} 必須是不小於 {minimum} 的整數")
    if b["deposit_amount"] > b["total_amount"]:
        raise DomainError("訂金不可高於總金額")
    room = conn.execute("SELECT is_active FROM room_types WHERE id = :id", {"id": b["room_type_id"]}).fetchone()
    if room is None:
        raise DomainError("找不到房型")
    if not room["is_active"]:
        raise DomainError("此房型已停用")


def create_booking(conn, staff_id: int, data: dict[str, Any], base_url: str) -> dict:
    settings = get_settings(conn)
    b = {
        "guest_phone": "", "room_count": 1, "guest_count": 1, "guest_note": "", "internal_note": "",
        **{k: v for k, v in data.items() if v is not None},
    }
    for key in ("guest_name", "guest_email", "check_in", "check_out", "room_type_id", "total_amount", "deposit_amount"):
        if key not in b:
            raise DomainError(f"缺少欄位：{key}")
    _validate_booking(conn, b)
    now = utcnow()
    if data.get("expires_at"):
        expires = parse_ts(data["expires_at"])
        if expires <= now:
            raise DomainError("連結有效期限必須在未來")
    else:
        expires = now + timedelta(hours=int(settings["link_valid_hours"]))
    if "free_cancel_until" in data:
        free_cancel = ts(parse_ts(data["free_cancel_until"])) if data["free_cancel_until"] else None
    else:
        free_cancel = default_free_cancel_until(date.fromisoformat(b["check_in"]), int(settings["free_cancel_days"]))

    params = {
        **{k: b[k] for k in _CORE_FIELDS},
        "internal_note": str(b["internal_note"]),
        "token": security.new_booking_token(),
        "expires_at": ts(expires),
        "free_cancel_until": free_cancel,
        "staff": staff_id,
        "now": ts(now),
    }
    prefix = "G" + now.astimezone(TAIPEI).strftime("%y%m%d") + "-"
    with tx(conn):
        for _ in range(10):
            code = prefix + security.new_code_suffix()
            if conn.execute("SELECT 1 FROM bookings WHERE code = :c", {"c": code}).fetchone() is None:
                break
        else:  # pragma: no cover - 機率極低
            raise DomainError("無法產生訂單編號，請再試一次", 500)
        cur = conn.execute(
            "INSERT INTO bookings (code, token, guest_name, guest_phone, guest_email, check_in, check_out,"
            " room_type_id, room_count, guest_count, total_amount, deposit_amount, guest_note, internal_note,"
            " status, expires_at, free_cancel_until, created_by, created_at, updated_at)"
            " VALUES (:code, :token, :guest_name, :guest_phone, :guest_email, :check_in, :check_out,"
            " :room_type_id, :room_count, :guest_count, :total_amount, :deposit_amount, :guest_note, :internal_note,"
            " 'pending', :expires_at, :free_cancel_until, :staff, :now, :now)",
            {**params, "code": code},
        )
        booking_id = cur.lastrowid
        _event(conn, booking_id, "staff", "created", "建立訂房並產生專屬連結", staff_id)
    row = _row(conn, booking_id)
    result = serialize_booking(conn, row, base_url)
    result["warnings"] = []
    if remaining_capacity(conn, row["room_type_id"], row["check_in"], row["check_out"], booking_id) < row["room_count"]:
        result["warnings"].append("此房型在所選日期已有已回報或已確認的訂單，房間可能不足。")
    return result


def update_booking(conn, staff_id: int, booking_id: int, changes: dict[str, Any]) -> sqlite3.Row:
    allowed = set(_CORE_FIELDS) | {"internal_note", "expires_at", "free_cancel_until"}
    unknown = set(changes) - allowed
    if unknown:
        raise DomainError(f"不可修改的欄位：{', '.join(sorted(unknown))}")
    with tx(conn):
        expire_due(conn)
        row = _row(conn, booking_id)
        updates: dict[str, Any] = {}
        core = {k: v for k, v in changes.items() if k in _CORE_FIELDS and v is not None}
        if core:
            if row["status"] != "pending":
                raise DomainError("只有待付款的訂單可以修改訂房內容；請先重新開啟或另建一筆", 409)
            merged = {**{k: row[k] for k in _CORE_FIELDS}, **core}
            _validate_booking(conn, merged)
            updates.update({k: merged[k] for k in core})
            if any(merged[k] != row[k] for k in _TERMS_FIELDS) and row["agreed_at"]:
                # 日期、房型或金額變了，客人必須重新同意。
                updates.update({"agreed_at": None, "agreed_notice_id": None})
        if "internal_note" in changes:
            updates["internal_note"] = str(changes["internal_note"] or "")
        if changes.get("expires_at"):
            if row["status"] != "pending":
                raise DomainError("只有待付款的訂單可以調整連結期限", 409)
            expires = parse_ts(changes["expires_at"])
            if expires <= utcnow():
                raise DomainError("連結有效期限必須在未來")
            updates["expires_at"] = ts(expires)
        if "free_cancel_until" in changes:
            value = changes["free_cancel_until"]
            updates["free_cancel_until"] = ts(parse_ts(value)) if value else None
        if updates:
            assignments = ", ".join(f"{k} = :{k}" for k in updates)  # 欄位名來自白名單
            conn.execute(
                f"UPDATE bookings SET {assignments}, updated_at = :now WHERE id = :id",
                {**updates, "now": now_ts(), "id": booking_id},
            )
            _event(conn, booking_id, "staff", "updated", "修改：" + "、".join(sorted(updates)), staff_id)
    return _row(conn, booking_id)


def confirm_booking(conn, staff_id: int, booking_id: int, base_url: str) -> sqlite3.Row:
    """店家確認收到訂金。寫入確認信到寄件匣（交易結束後才寄）。"""
    with tx(conn):
        expire_due(conn)
        row = _row(conn, booking_id)
        if row["status"] not in ("pending", "reported"):
            raise DomainError(f"目前狀態為「{STATUS_LABELS[row['status']]}」，無法確認", 409)
        if row["status"] == "pending" and remaining_capacity(
            conn, row["room_type_id"], row["check_in"], row["check_out"], booking_id
        ) < row["room_count"]:
            raise DomainError("此房型在該日期已被其他訂單佔用，無法確認", 409)
        now = now_ts()
        conn.execute(
            "UPDATE bookings SET status = 'confirmed', confirmed_at = :now, confirmed_by = :s, updated_at = :now"
            " WHERE id = :id",
            {"now": now, "s": staff_id, "id": booking_id},
        )
        _event(conn, booking_id, "staff", "confirmed", "確認收到訂金", staff_id)
        row = _row(conn, booking_id)
        _close_losers(conn, row)
        _queue_confirmation_email(conn, row, base_url)
    return row


def _queue_confirmation_email(conn, row: sqlite3.Row, base_url: str) -> None:
    booking = serialize_booking(conn, row, base_url)
    subject, text, html = emails.render_confirmation(booking, get_settings(conn))
    conn.execute(
        "INSERT INTO email_outbox (booking_id, kind, to_email, subject, body_text, body_html, status, created_at)"
        " VALUES (:b, 'confirmation', :to, :subject, :text, :html, 'pending', :now)",
        {"b": row["id"], "to": row["guest_email"], "subject": subject, "text": text, "html": html, "now": now_ts()},
    )


def resend_confirmation(conn, staff_id: int, booking_id: int, base_url: str) -> None:
    with tx(conn):
        row = _row(conn, booking_id)
        if row["status"] != "confirmed":
            raise DomainError("只有已確認的訂單可以重寄確認信", 409)
        _queue_confirmation_email(conn, row, base_url)
        _event(conn, booking_id, "staff", "email_requeued", "重寄確認信", staff_id)


def reject_report(conn, staff_id: int, booking_id: int, reason: str = "") -> sqlite3.Row:
    """對帳查無款項：退回待付款，客人可重新回報。"""
    with tx(conn):
        row = _row(conn, booking_id)
        if row["status"] != "reported":
            raise DomainError("只有已回報待對帳的訂單可以退回", 409)
        hours = int(get_settings(conn)["link_valid_hours"])
        expires = max(row["expires_at"], ts(utcnow() + timedelta(hours=hours)))
        conn.execute(
            "UPDATE bookings SET status = 'pending', bank_last5 = NULL, linepay_payer_name = NULL,"
            " linepay_paid_at = NULL, reported_at = NULL, expires_at = :exp, updated_at = :now WHERE id = :id",
            {"exp": expires, "now": now_ts(), "id": booking_id},
        )
        _event(conn, booking_id, "staff", "report_rejected", reason.strip() or "對帳未找到款項，退回待付款", staff_id)
    return _row(conn, booking_id)


def close_booking(conn, staff_id: int, booking_id: int, reason: str = "") -> sqlite3.Row:
    """管理員關閉付款（例如房間已在訂房平台被訂走）。"""
    with tx(conn):
        expire_due(conn)
        row = _row(conn, booking_id)
        if row["status"] != "pending":
            raise DomainError(f"目前狀態為「{STATUS_LABELS[row['status']]}」，無法關閉付款", 409)
        conn.execute(
            "UPDATE bookings SET status = 'closed', close_reason = 'staff', updated_at = :now WHERE id = :id",
            {"now": now_ts(), "id": booking_id},
        )
        _event(conn, booking_id, "staff", "closed", reason.strip() or "管理員關閉付款", staff_id)
    return _row(conn, booking_id)


def reopen_booking(conn, staff_id: int, booking_id: int, expires_at: str | None = None) -> sqlite3.Row:
    with tx(conn):
        row = _row(conn, booking_id)
        if row["status"] not in ("closed", "expired"):
            raise DomainError("只有已關閉或逾期的訂單可以重新開啟", 409)
        if remaining_capacity(conn, row["room_type_id"], row["check_in"], row["check_out"], booking_id) < row["room_count"]:
            raise DomainError("此房型在該日期已被其他訂單佔用，無法重新開啟", 409)
        now = utcnow()
        if expires_at:
            expires = parse_ts(expires_at)
            if expires <= now:
                raise DomainError("連結有效期限必須在未來")
        else:
            expires = now + timedelta(hours=int(get_settings(conn)["link_valid_hours"]))
        conn.execute(
            "UPDATE bookings SET status = 'pending', close_reason = NULL, expires_at = :exp, updated_at = :now"
            " WHERE id = :id",
            {"exp": ts(expires), "now": ts(now), "id": booking_id},
        )
        _event(conn, booking_id, "staff", "reopened", "重新開啟付款", staff_id)
    return _row(conn, booking_id)


def cancel_booking(conn, staff_id: int, booking_id: int, reason: str = "") -> sqlite3.Row:
    with tx(conn):
        row = _row(conn, booking_id)
        if row["status"] == "cancelled":
            raise DomainError("訂單已經取消", 409)
        now = now_ts()
        conn.execute(
            "UPDATE bookings SET status = 'cancelled', cancelled_at = :now, updated_at = :now WHERE id = :id",
            {"now": now, "id": booking_id},
        )
        _event(conn, booking_id, "staff", "cancelled", reason.strip() or "取消訂單", staff_id)
    return _row(conn, booking_id)


def list_bookings(conn, base_url: str, status: str | None = None, q: str | None = None) -> list[dict]:
    sweep_expired(conn)
    sql = "SELECT * FROM bookings WHERE 1 = 1"
    params: dict[str, Any] = {}
    if status:
        if status not in STATUS_LABELS:
            raise DomainError("未知的狀態")
        sql += " AND status = :status"
        params["status"] = status
    if q and q.strip():
        sql += " AND (guest_name LIKE :q OR guest_phone LIKE :q OR guest_email LIKE :q OR code LIKE :q)"
        params["q"] = f"%{q.strip()}%"
    sql += " ORDER BY id DESC LIMIT 300"
    return [serialize_booking(conn, row, base_url) for row in conn.execute(sql, params).fetchall()]


def booking_detail(conn, booking_id: int, base_url: str) -> dict:
    sweep_expired(conn)
    row = _row(conn, booking_id)
    data = serialize_booking(conn, row, base_url)
    data["events"] = [
        dict(r)
        for r in conn.execute(
            "SELECT e.id, e.actor_type, e.event, e.detail, e.created_at, s.display_name AS staff_name"
            " FROM booking_events e LEFT JOIN staff s ON s.id = e.staff_id"
            " WHERE e.booking_id = :id ORDER BY e.id",
            {"id": booking_id},
        )
    ]
    data["emails"] = [
        dict(r)
        for r in conn.execute(
            "SELECT id, kind, to_email, subject, status, attempts, last_error, created_at, sent_at"
            " FROM email_outbox WHERE booking_id = :id ORDER BY id",
            {"id": booking_id},
        )
    ]
    # 同房型、日期重疊、仍在進行中的其他訂單，方便店家判斷是否要關閉。
    data["overlapping"] = [
        {"id": r["id"], "code": r["code"], "guest_name": r["guest_name"], "status": r["status"],
         "status_label": STATUS_LABELS[r["status"]], "check_in": r["check_in"], "check_out": r["check_out"]}
        for r in conn.execute(
            "SELECT id, code, guest_name, status, check_in, check_out FROM bookings"
            " WHERE room_type_id = :rt AND id <> :id AND status IN ('pending', 'reported', 'confirmed')"
            " AND check_in < :co AND check_out > :ci ORDER BY id",
            {"rt": row["room_type_id"], "id": booking_id, "ci": row["check_in"], "co": row["check_out"]},
        )
    ]
    return data


# ── 訂單：客人操作 ───────────────────────────────────

def guest_view(conn, token: str) -> sqlite3.Row | None:
    sweep_expired(conn)
    return conn.execute("SELECT * FROM bookings WHERE token = :t", {"t": token}).fetchone()


def _guest_pending(conn, token: str) -> sqlite3.Row:
    """交易內取得仍可操作的訂單；不可操作時丟出 DomainError（頁面會重新顯示目前狀態）。"""
    expire_due(conn)
    row = conn.execute("SELECT * FROM bookings WHERE token = :t", {"t": token}).fetchone()
    if row is None:
        raise DomainError("找不到這筆訂房", 404)
    if row["status"] != "pending":
        raise DomainError("這筆訂房目前無法進行此操作", 409)
    return row


def guest_agree(conn, token: str, agreed: bool, method: str) -> None:
    """客人勾選同意須知並選擇訂金方式。"""
    if not agreed:
        raise DomainError("請先勾選同意訂房須知")
    if method not in available_methods(get_settings(conn)):
        raise DomainError("請選擇訂金支付方式")
    notice = current_notice(conn)
    with tx(conn):
        row = _guest_pending(conn, token)
        updates = {"m": method, "now": now_ts(), "id": row["id"]}
        if row["agreed_at"]:
            conn.execute("UPDATE bookings SET payment_method = :m, updated_at = :now WHERE id = :id", updates)
        else:
            conn.execute(
                "UPDATE bookings SET agreed_at = :now, agreed_notice_id = :n, payment_method = :m, updated_at = :now"
                " WHERE id = :id",
                {**updates, "n": notice["id"]},
            )
            _event(conn, row["id"], "guest", "agreed", f"同意訂房須知（版本 {notice['id']}）")


def guest_report(conn, token: str, form: dict[str, str]) -> str:
    """客人回報已付款。回傳 'reported'，或 'taken'（房間已被先完成回報的人取得）。"""
    with tx(conn):
        row = _guest_pending(conn, token)
        if not row["agreed_at"] or not row["payment_method"]:
            raise DomainError("請先同意訂房須知並選擇訂金方式")
        fields: dict[str, Any] = {"bank_last5": None, "linepay_payer_name": None, "linepay_paid_at": None}
        if row["payment_method"] == "bank_transfer":
            last5 = (form.get("bank_last5") or "").strip()
            if not re.fullmatch(r"[0-9]{5}", last5):
                raise DomainError("請輸入匯款帳號後五碼（5 位數字）")
            fields["bank_last5"] = last5
            detail = f"回報銀行轉帳，帳號後五碼 {last5}"
        else:
            payer = (form.get("linepay_payer_name") or "").strip()
            paid_at = (form.get("linepay_paid_at") or "").strip()
            if not payer or len(payer) > 40:
                raise DomainError("請輸入 LINE Pay 付款人名稱（最多 40 字）")
            try:
                paid_dt = datetime.fromisoformat(paid_at)
            except ValueError:
                raise DomainError("請選擇付款時間")
            fields["linepay_payer_name"] = payer
            fields["linepay_paid_at"] = paid_dt.strftime("%Y-%m-%d %H:%M")
            detail = f"回報 LINE Pay 付款，付款人 {payer}，時間 {fields['linepay_paid_at']}"

        if remaining_capacity(conn, row["room_type_id"], row["check_in"], row["check_out"], row["id"]) < row["room_count"]:
            # 極短時間內另一位客人先送出了：這筆關閉，不算回報成功。
            conn.execute(
                "UPDATE bookings SET status = 'closed', close_reason = 'taken', updated_at = :now WHERE id = :id",
                {"now": now_ts(), "id": row["id"]},
            )
            _event(conn, row["id"], "system", "closed", "送出回報時房間已被其他訂單取得；" + detail)
            return "taken"

        now = now_ts()
        conn.execute(
            "UPDATE bookings SET status = 'reported', reported_at = :now, bank_last5 = :bank_last5,"
            " linepay_payer_name = :linepay_payer_name, linepay_paid_at = :linepay_paid_at, updated_at = :now"
            " WHERE id = :id",
            {**fields, "now": now, "id": row["id"]},
        )
        _event(conn, row["id"], "guest", "reported", detail)
        _close_losers(conn, row)
    return "reported"
