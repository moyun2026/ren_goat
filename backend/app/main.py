"""FastAPI 應用程式：後台 API（/api/admin）、客人專屬連結頁（/b/<權杖>）、網頁後台（/admin）。

啟動：uvicorn app.main:create_app --factory
"""
from __future__ import annotations

import sqlite3
import threading
import time
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import parse_qs

from fastapi import APIRouter, BackgroundTasks, Body, Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import db, emails, mailer as mail, security, services
from .config import BACKEND_DIR, Settings
from .services import DomainError

APP_DIR = Path(__file__).resolve().parent
COOKIE_NAME = "goat_session"
CSRF_HEADER_VALUE = "goat-admin"
LOGIN_WINDOW_SECONDS = 600
LOGIN_MAX_FAILURES = 8

templates = Jinja2Templates(directory=APP_DIR / "templates")
templates.env.filters["money"] = emails.fmt_money
templates.env.filters["date_zh"] = emails.fmt_date
templates.env.filters["datetime_tw"] = emails.fmt_datetime


# ── 相依項目 ─────────────────────────────────────────

def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_conn(request: Request) -> Iterator[sqlite3.Connection]:
    conn = db.connect(request.app.state.settings.db_path)
    try:
        yield conn
    finally:
        conn.close()


def current_staff(request: Request, conn: sqlite3.Connection = Depends(get_conn)) -> sqlite3.Row:
    token, via_cookie = None, False
    authorization = request.headers.get("authorization", "")
    if authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    elif request.cookies.get(COOKIE_NAME):
        token, via_cookie = request.cookies[COOKIE_NAME], True
    if not token:
        raise HTTPException(401, "請先登入")
    # 用 cookie 登入的寫入請求必須帶自訂標頭：跨站表單無法加上它，藉此擋掉 CSRF。
    if via_cookie and request.method not in ("GET", "HEAD", "OPTIONS"):
        if request.headers.get("x-requested-with") != CSRF_HEADER_VALUE:
            raise HTTPException(403, "缺少 X-Requested-With 標頭")
    row = conn.execute(
        "SELECT s.id, s.username, s.display_name, ss.id AS session_id FROM staff_sessions ss"
        " JOIN staff s ON s.id = ss.staff_id"
        " WHERE ss.token_hash = :h AND ss.expires_at > :now AND s.is_active = 1",
        {"h": security.hash_token(token), "now": services.now_ts()},
    ).fetchone()
    if row is None:
        raise HTTPException(401, "登入已失效，請重新登入")
    return row


async def form_data(request: Request) -> dict[str, str]:
    body = await request.body()
    if len(body) > 10_000:
        raise HTTPException(413, "內容過長")
    parsed = parse_qs(body.decode("utf-8", errors="replace"), keep_blank_values=True)
    return {key: values[-1] for key, values in parsed.items()}


# ── 後台 API ─────────────────────────────────────────

admin = APIRouter(prefix="/api/admin")
_login_failures: dict[str, list[float]] = {}


@admin.post("/login")
def login(request: Request, payload: dict = Body(...), conn: sqlite3.Connection = Depends(get_conn)):
    settings: Settings = request.app.state.settings
    username = str(payload.get("username", "")).strip().lower()
    password = str(payload.get("password", ""))
    now = time.monotonic()
    failures = [t for t in _login_failures.get(username, []) if now - t < LOGIN_WINDOW_SECONDS]
    if len(failures) >= LOGIN_MAX_FAILURES:
        raise HTTPException(429, "登入失敗次數過多，請稍後再試")
    row = conn.execute(
        "SELECT id, username, display_name, password_hash FROM staff WHERE username = :u AND is_active = 1",
        {"u": username},
    ).fetchone()
    if row is None or not security.verify_password(password, row["password_hash"]):
        _login_failures[username] = failures + [now]
        raise HTTPException(401, "帳號或密碼錯誤")
    _login_failures.pop(username, None)
    token = security.new_session_token()
    created = services.utcnow()
    with db.tx(conn):
        conn.execute("DELETE FROM staff_sessions WHERE expires_at <= :now", {"now": services.ts(created)})
        conn.execute(
            "INSERT INTO staff_sessions (staff_id, token_hash, created_at, expires_at) VALUES (:s, :h, :c, :e)",
            {
                "s": row["id"],
                "h": security.hash_token(token),
                "c": services.ts(created),
                "e": services.ts(created + timedelta(days=settings.session_days)),
            },
        )
    response = JSONResponse(
        {"token": token, "staff": {"id": row["id"], "username": row["username"], "display_name": row["display_name"]}}
    )
    response.set_cookie(
        COOKIE_NAME, token, max_age=settings.session_days * 86400, httponly=True, samesite="strict",
        secure=settings.cookie_secure, path="/",
    )
    return response


@admin.post("/logout")
def logout(staff: sqlite3.Row = Depends(current_staff), conn: sqlite3.Connection = Depends(get_conn)):
    with db.tx(conn):
        conn.execute("DELETE FROM staff_sessions WHERE id = :id", {"id": staff["session_id"]})
    response = JSONResponse({"ok": True})
    response.delete_cookie(COOKIE_NAME, path="/")
    return response


@admin.get("/me")
def me(staff: sqlite3.Row = Depends(current_staff)):
    return {"id": staff["id"], "username": staff["username"], "display_name": staff["display_name"]}


@admin.get("/room-types")
def room_types(staff=Depends(current_staff), conn=Depends(get_conn)):
    return services.list_room_types(conn)


@admin.post("/room-types", status_code=201)
def room_type_create(payload: dict = Body(...), staff=Depends(current_staff), conn=Depends(get_conn)):
    return services.create_room_type(conn, payload)


@admin.patch("/room-types/{room_type_id}")
def room_type_update(room_type_id: int, payload: dict = Body(...), staff=Depends(current_staff), conn=Depends(get_conn)):
    return services.update_room_type(conn, room_type_id, payload)


@admin.get("/settings")
def settings_get(staff=Depends(current_staff), conn=Depends(get_conn)):
    return services.get_settings(conn)


@admin.put("/settings")
def settings_put(payload: dict = Body(...), staff=Depends(current_staff), conn=Depends(get_conn)):
    return services.update_settings(conn, payload)


@admin.get("/notice")
def notice_get(staff=Depends(current_staff), conn=Depends(get_conn)):
    return dict(services.current_notice(conn))


@admin.put("/notice")
def notice_put(payload: dict = Body(...), staff=Depends(current_staff), conn=Depends(get_conn)):
    return dict(services.set_notice(conn, staff["id"], str(payload.get("body", ""))))


@admin.get("/bookings")
def bookings_list(
    status: str | None = None, q: str | None = None, staff=Depends(current_staff), conn=Depends(get_conn),
    settings: Settings = Depends(get_settings),
):
    return services.list_bookings(conn, settings.base_url, status, q)


@admin.post("/bookings", status_code=201)
def bookings_create(
    payload: dict = Body(...), staff=Depends(current_staff), conn=Depends(get_conn),
    settings: Settings = Depends(get_settings),
):
    return services.create_booking(conn, staff["id"], payload, settings.base_url)


@admin.get("/bookings/{booking_id}")
def bookings_get(booking_id: int, staff=Depends(current_staff), conn=Depends(get_conn), settings: Settings = Depends(get_settings)):
    return services.booking_detail(conn, booking_id, settings.base_url)


@admin.patch("/bookings/{booking_id}")
def bookings_update(
    booking_id: int, payload: dict = Body(...), staff=Depends(current_staff), conn=Depends(get_conn),
    settings: Settings = Depends(get_settings),
):
    services.update_booking(conn, staff["id"], booking_id, payload)
    return services.booking_detail(conn, booking_id, settings.base_url)


def _deliver(request: Request) -> None:
    state = request.app.state
    mail.deliver_pending(state.settings.db_path, state.settings, state.mailer)


@admin.post("/bookings/{booking_id}/{action}")
def bookings_action(
    booking_id: int, action: str, request: Request, background: BackgroundTasks,
    payload: dict[str, Any] = Body(default={}), staff=Depends(current_staff), conn=Depends(get_conn),
    settings: Settings = Depends(get_settings),
):
    reason = str(payload.get("reason") or "")
    if action == "confirm":
        services.confirm_booking(conn, staff["id"], booking_id, settings.base_url)
        background.add_task(_deliver, request)  # 交易已結束，回應後才寄信
    elif action == "reject-report":
        services.reject_report(conn, staff["id"], booking_id, reason)
    elif action == "close":
        services.close_booking(conn, staff["id"], booking_id, reason)
    elif action == "reopen":
        services.reopen_booking(conn, staff["id"], booking_id, payload.get("expires_at"))
    elif action == "cancel":
        services.cancel_booking(conn, staff["id"], booking_id, reason)
    elif action == "resend-email":
        services.resend_confirmation(conn, staff["id"], booking_id, settings.base_url)
        background.add_task(_deliver, request)
    else:
        raise HTTPException(404, "未知的操作")
    return services.booking_detail(conn, booking_id, settings.base_url)


# ── 客人專屬連結頁 ───────────────────────────────────

guest = APIRouter()


def _render_guest(request: Request, conn: sqlite3.Connection, token: str, error: str = "", status_code: int = 200):
    row = services.guest_view(conn, token)
    if row is None:
        return templates.TemplateResponse(request, "not_found.html", {}, status_code=404)
    settings_map = services.get_settings(conn)
    if row["agreed_notice_id"]:
        notice = conn.execute("SELECT id, body FROM notices WHERE id = :id", {"id": row["agreed_notice_id"]}).fetchone()
    else:
        notice = services.current_notice(conn)
    context = {
        "b": services.serialize_booking(conn, row, request.app.state.settings.base_url),
        "token": token,
        "s": settings_map,
        "methods": services.available_methods(settings_map),
        "notice_items": services.parse_notice(notice["body"]),
        "error": error,
    }
    return templates.TemplateResponse(request, "booking.html", context, status_code=status_code)


@guest.get("/b/{token}", response_class=HTMLResponse)
def guest_page(token: str, request: Request, conn: sqlite3.Connection = Depends(get_conn)):
    return _render_guest(request, conn, token)


@guest.post("/b/{token}/agree")
def guest_agree(token: str, request: Request, form: dict = Depends(form_data), conn: sqlite3.Connection = Depends(get_conn)):
    try:
        services.guest_agree(conn, token, form.get("agree") == "yes", form.get("method", ""))
    except DomainError as exc:
        return _render_guest(request, conn, token, exc.message, exc.status)
    return RedirectResponse(f"/b/{token}", status_code=303)


@guest.post("/b/{token}/report")
def guest_report(token: str, request: Request, form: dict = Depends(form_data), conn: sqlite3.Connection = Depends(get_conn)):
    try:
        services.guest_report(conn, token, form)
    except DomainError as exc:
        return _render_guest(request, conn, token, exc.message, exc.status)
    return RedirectResponse(f"/b/{token}", status_code=303)


# ── 應用程式 ─────────────────────────────────────────

def create_app(settings: Settings | None = None, mailer: mail.Mailer | None = None) -> FastAPI:
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db.init_db(settings.db_path)
        mail.recover_outbox(settings.db_path)
        # 補寄上次沒寄出的信；放到背景執行緒，不拖慢啟動。
        threading.Thread(
            target=mail.deliver_pending, args=(settings.db_path, settings, app.state.mailer), daemon=True
        ).start()
        yield

    app = FastAPI(title="山羊青旅訂房後台", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.mailer = mailer or mail.make_mailer(settings)

    @app.exception_handler(DomainError)
    async def domain_error_handler(request: Request, exc: DomainError):
        return JSONResponse({"detail": exc.message}, status_code=exc.status)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"  # 專屬連結含權杖，不外流到其他網站
        path = request.url.path
        if path.startswith(("/b/", "/api/admin", "/admin")):
            response.headers["Cache-Control"] = "no-store"
            response.headers["X-Robots-Tag"] = "noindex, nofollow"
        return response

    @app.get("/api/health")
    def health():
        return {"ok": True}

    @app.get("/admin", include_in_schema=False)
    def admin_page():
        return FileResponse(APP_DIR / "static" / "admin.html")

    app.include_router(admin)
    app.include_router(guest)
    app.mount("/api/static", StaticFiles(directory=APP_DIR / "static"), name="static")
    # 本機開發時由後端提供官網的 logo；正式機上 /images 由 Caddy 直接提供。
    site_images = BACKEND_DIR.parent / "images"
    if site_images.is_dir():
        app.mount("/images", StaticFiles(directory=site_images), name="images")
    return app
