import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import db, security, services
from app.config import Settings
from app.mailer import MemoryMailer
from app.main import _login_failures, create_app

PASSWORD = "correct-horse-battery"


def make_settings(tmp_path: Path) -> Settings:
    return Settings(
        db_path=tmp_path / "test.db", base_url="http://testserver", cookie_secure=False, session_days=30,
        mail_backend="console", mail_from="goat@example.com", mail_from_name="山羊青旅 G.O.A.T",
        gmail_client_id="", gmail_client_secret="", gmail_refresh_token="",
    )


class Env:
    """測試用的整套環境：後台（已登入，Bearer）、客人（沒有任何登入資訊）、寄信匣。"""

    def __init__(self, tmp_path):
        self.settings = make_settings(tmp_path)
        self.mailer = MemoryMailer()
        self.app = create_app(self.settings, self.mailer)
        db.init_db(self.settings.db_path)
        conn = db.connect(self.settings.db_path)
        with db.tx(conn):
            conn.execute(
                "INSERT INTO staff (username, display_name, password_hash, created_at) VALUES ('amy', 'Amy', :p, :now)",
                {"p": security.hash_password(PASSWORD), "now": services.now_ts()},
            )
        conn.close()
        self.admin = TestClient(self.app)
        self.guest = TestClient(self.app, follow_redirects=True)

    def login(self):
        r = self.admin.post("/api/admin/login", json={"username": "amy", "password": PASSWORD})
        assert r.status_code == 200, r.text
        self.admin.cookies.clear()  # 測試一律用 Bearer，cookie 另有專門的測試
        self.admin.headers["Authorization"] = f"Bearer {r.json()['token']}"

    def setup_hotel(self, quantity=1):
        r = self.admin.post("/api/admin/room-types", json={"name": "晨光雙人房", "capacity": 2, "base_price": 3200, "quantity": quantity})
        assert r.status_code == 201, r.text
        self.room_id = r.json()["id"]
        r = self.admin.put("/api/admin/settings", json={
            "bank_name": "測試銀行", "bank_account": "111-222-333", "bank_holder": "測試戶名",
            "linepay_qr_url": "/api/static/linepay-qr-sample.svg",
        })
        assert r.status_code == 200, r.text

    def booking(self, **overrides):
        payload = {
            "guest_name": "王小明", "guest_phone": "0912345678", "guest_email": "ming@example.com",
            "check_in": "2031-05-10", "check_out": "2031-05-12", "room_type_id": self.room_id,
            "guest_count": 2, "total_amount": 6400, "deposit_amount": 2000, **overrides,
        }
        r = self.admin.post("/api/admin/bookings", json=payload)
        assert r.status_code == 201, r.text
        return r.json()

    @staticmethod
    def path(booking):
        return re.sub(r"^https?://[^/]+", "", booking["link"])

    def agree(self, booking, method="bank_transfer"):
        return self.guest.post(self.path(booking) + "/agree", data={"agree": "yes", "method": method})

    def report(self, booking, **form):
        return self.guest.post(self.path(booking) + "/report", data=form or {"bank_last5": "12345"})

    def status(self, booking):
        return self.admin.get(f"/api/admin/bookings/{booking['id']}").json()["status"]

    def action(self, booking, action, **payload):
        return self.admin.post(f"/api/admin/bookings/{booking['id']}/{action}", json=payload)


@pytest.fixture
def env(tmp_path):
    _login_failures.clear()
    e = Env(tmp_path)
    with e.admin, e.guest:
        e.login()
        e.setup_hotel()
        yield e
