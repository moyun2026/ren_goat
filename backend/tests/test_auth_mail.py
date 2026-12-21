import base64
import email

import httpx
from fastapi.testclient import TestClient

from app.mailer import GmailApiMailer, build_message
from tests.conftest import PASSWORD


def test_admin_api_requires_login(env):
    anon = TestClient(env.app)
    for method, url in (("get", "/api/admin/bookings"), ("get", "/api/admin/me"), ("get", "/api/admin/settings"),
                        ("post", "/api/admin/bookings"), ("post", "/api/admin/bookings/1/confirm")):
        assert getattr(anon, method)(url).status_code == 401, url
    anon.headers["Authorization"] = "Bearer not-a-real-token"
    assert anon.get("/api/admin/me").status_code == 401


def test_login_logout_and_throttle(env):
    c = TestClient(env.app)
    assert c.post("/api/admin/login", json={"username": "amy", "password": "wrong"}).status_code == 401
    assert c.post("/api/admin/login", json={"username": "nobody", "password": PASSWORD}).status_code == 401
    r = c.post("/api/admin/login", json={"username": "AMY", "password": PASSWORD})
    assert r.status_code == 200
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert c.get("/api/admin/me").json()["username"] == "amy"  # cookie 登入可讀取
    # cookie 登入的寫入請求必須帶 X-Requested-With，否則視為跨站請求
    assert c.post("/api/admin/logout").status_code == 403
    assert c.post("/api/admin/logout", headers={"X-Requested-With": "goat-admin"}).status_code == 200
    assert c.get("/api/admin/me").status_code == 401

    for _ in range(8):
        assert c.post("/api/admin/login", json={"username": "amy", "password": "wrong"}).status_code == 401
    assert c.post("/api/admin/login", json={"username": "amy", "password": PASSWORD}).status_code == 429


def test_email_failure_is_recorded_and_can_be_resent(env):
    b = env.booking()
    env.mailer.fail_with = RuntimeError("寄信服務掛了")
    r = env.action(b, "confirm")
    assert r.status_code == 200 and r.json()["status"] == "confirmed"  # 寄信失敗不影響確認
    detail = env.admin.get(f"/api/admin/bookings/{b['id']}").json()
    assert detail["emails"][0]["status"] == "failed" and "掛了" in detail["emails"][0]["last_error"]
    env.mailer.fail_with = None
    assert env.action(b, "resend-email").status_code == 200
    detail = env.admin.get(f"/api/admin/bookings/{b['id']}").json()  # 信在回應送出後才寄
    assert [e["status"] for e in detail["emails"]] == ["failed", "sent"]
    assert len(env.mailer.sent) == 1
    assert env.action(env.booking(check_in="2031-08-01", check_out="2031-08-02"), "resend-email").status_code == 409


def test_gmail_api_mailer(env):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.host == "oauth2.googleapis.com":
            assert b"grant_type=refresh_token" in request.content and b"refresh_token=rt" in request.content
            return httpx.Response(200, json={"access_token": "at-123"})
        assert request.headers["authorization"] == "Bearer at-123"
        return httpx.Response(200, json={"id": "m1"})

    mailer = GmailApiMailer("cid", "secret", "rt", httpx.Client(transport=httpx.MockTransport(handler)))
    mailer.send(build_message(env.settings, "ming@example.com", "訂房成功", "內文", "<p>內文</p>"))
    assert [c.url.host for c in calls] == ["oauth2.googleapis.com", "gmail.googleapis.com"]
    import json
    raw = json.loads(calls[1].content)["raw"]
    parsed = email.message_from_bytes(base64.urlsafe_b64decode(raw), policy=email.policy.default)
    assert parsed["To"] == "ming@example.com" and parsed["Subject"] == "訂房成功"
    assert "goat@example.com" in parsed["From"]

    failing = GmailApiMailer("cid", "secret", "rt", httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(400, json={"error": "invalid_grant"}))))
    try:
        failing.send(build_message(env.settings, "a@example.com", "s", "t", "<p>t</p>"))
    except RuntimeError as exc:
        assert "invalid_grant" in str(exc) and "secret" not in str(exc)
    else:
        raise AssertionError("應該要失敗")
