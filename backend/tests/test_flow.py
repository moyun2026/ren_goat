"""第一階段主流程：建單 → 專屬連結 → 同意須知 → 回報後五碼 → 後台確認 → 確認信。"""
from datetime import timedelta

from app import db, services


def test_full_bank_transfer_flow(env):
    b = env.booking()
    assert b["status"] == "pending"
    assert b["code"].startswith("G")
    token = env.path(b).removeprefix("/b/")
    assert len(token) >= 32 and "token" not in b  # 權杖夠長，且只以連結形式提供

    page = env.guest.get(env.path(b))
    assert page.status_code == 200
    assert "王小明" in page.text and "晨光雙人房" in page.text and "NT$ 2,000" in page.text
    assert "尚未為您保留房間" in page.text and "訂房須知" in page.text
    assert "111-222-333" not in page.text  # 同意須知前不顯示匯款資訊
    assert page.headers["cache-control"] == "no-store"
    assert page.headers["referrer-policy"] == "no-referrer"
    assert "noindex" in page.headers["x-robots-tag"]

    page = env.agree(b)
    assert page.status_code == 200 and "111-222-333" in page.text and "測試戶名" in page.text
    assert env.status(b) == "pending"

    page = env.report(b, bank_last5="54321")
    assert "已收到您的付款回報" in page.text
    detail = env.admin.get(f"/api/admin/bookings/{b['id']}").json()
    assert detail["status"] == "reported" and detail["bank_last5"] == "54321"
    assert detail["agreed_at"] and detail["agreed_notice_id"]
    assert env.mailer.sent == []  # 店家確認前不寄信

    r = env.action(b, "confirm")
    assert r.status_code == 200 and r.json()["status"] == "confirmed"
    assert len(env.mailer.sent) == 1
    mail = env.mailer.sent[0]
    assert mail["To"] == "ming@example.com" and "訂房成功" in mail["Subject"] and b["code"] in mail["Subject"]
    text = mail.get_body(("plain",)).get_content()
    for expected in ("王小明", "2031/05/10", "2031/05/12", "晨光雙人房", "NT$ 2,000", "NT$ 4,400",
                     "最後免費取消時間：2031/05/03 23:59", "取消方法：", b["link"]):
        assert expected in text, expected
    assert "訂房成功" in mail.get_body(("html",)).get_content()

    detail = env.admin.get(f"/api/admin/bookings/{b['id']}").json()
    assert detail["emails"][0]["status"] == "sent"
    assert [e["event"] for e in detail["events"]] == ["created", "agreed", "reported", "confirmed", "email_sent"]

    page = env.guest.get(env.path(b))
    assert "訂房成功" in page.text and "最後免費取消時間" in page.text
    assert env.action(b, "confirm").status_code == 409  # 不可重複確認


def test_linepay_qr_flow(env):
    b = env.booking()
    page = env.agree(b, "linepay_qr")
    assert "linepay-qr-sample.svg" in page.text and "111-222-333" not in page.text
    page = env.report(b, linepay_payer_name="小明", linepay_paid_at="2031-05-01T14:30")
    assert "已收到您的付款回報" in page.text
    detail = env.admin.get(f"/api/admin/bookings/{b['id']}").json()
    assert detail["payment_method"] == "linepay_qr"
    assert detail["linepay_payer_name"] == "小明" and detail["linepay_paid_at"] == "2031-05-01 14:30"
    assert detail["bank_last5"] is None


def test_guest_can_switch_method_after_agreeing(env):
    b = env.booking()
    env.agree(b, "bank_transfer")
    page = env.agree(b, "linepay_qr")
    assert "linepay-qr-sample.svg" in page.text
    detail = env.admin.get(f"/api/admin/bookings/{b['id']}").json()
    assert detail["payment_method"] == "linepay_qr"
    assert [e["event"] for e in detail["events"]].count("agreed") == 1


def test_guest_validation(env):
    b = env.booking()
    # 沒同意須知不能回報
    r = env.report(b, bank_last5="12345")
    assert r.status_code == 400 and "請先同意" in r.text
    # 沒勾同意
    r = env.guest.post(env.path(b) + "/agree", data={"method": "bank_transfer"})
    assert r.status_code == 400 and "請先勾選同意" in r.text
    # 不存在的付款方式
    r = env.guest.post(env.path(b) + "/agree", data={"agree": "yes", "method": "credit_card"})
    assert r.status_code == 400
    env.agree(b)
    for bad in ("1234", "123456", "12a45", ""):
        r = env.report(b, bank_last5=bad)
        assert r.status_code == 400 and "後五碼" in r.text
    assert env.status(b) == "pending"


def test_unknown_token_is_404(env):
    r = env.guest.get("/b/" + "x" * 32)
    assert r.status_code == 404 and "找不到這筆訂房資訊" in r.text
    assert env.guest.post("/b/" + "x" * 32 + "/report", data={"bank_last5": "12345"}).status_code == 404


def test_first_to_report_wins_and_other_link_closes(env):
    a = env.booking(guest_name="甲")
    b = env.booking(guest_name="乙", check_in="2031-05-11", check_out="2031-05-13")  # 與甲重疊一晚
    c = env.booking(guest_name="丙", check_in="2031-05-12", check_out="2031-05-14")  # 甲退房日入住，不重疊
    env.agree(a), env.agree(b), env.agree(c)

    env.report(b)
    assert env.status(b) == "reported"
    assert env.status(a) == "closed"
    assert env.status(c) == "closed"  # 丙與乙重疊
    detail = env.admin.get(f"/api/admin/bookings/{a['id']}").json()
    assert detail["close_reason"] == "taken"

    page = env.guest.get(env.path(a))
    assert "已被其他旅客下訂" in page.text and "111-222-333" not in page.text
    r = env.report(a)
    assert r.status_code == 409
    assert env.status(a) == "closed"


def test_adjacent_stays_do_not_conflict(env):
    a = env.booking(check_in="2031-05-10", check_out="2031-05-12")
    c = env.booking(check_in="2031-05-12", check_out="2031-05-14")
    env.agree(a), env.agree(c)
    env.report(a)
    assert env.status(c) == "pending"
    env.report(c)
    assert env.status(c) == "reported"


def test_room_quantity_allows_multiple_holders(env):
    env.admin.patch(f"/api/admin/room-types/{env.room_id}", json={"quantity": 2})
    a, b, c = env.booking(), env.booking(), env.booking()
    for x in (a, b, c):
        env.agree(x)
    env.report(a)
    assert env.status(b) == "pending" and env.status(c) == "pending"
    env.report(b)
    assert env.status(c) == "closed"


def test_booking_created_after_room_taken_gets_warning_and_loses(env):
    a = env.booking()
    env.agree(a), env.report(a)
    late = env.booking()
    assert late["warnings"]
    env.agree(late)
    page = env.report(late)
    assert "已被其他旅客下訂" in page.text
    assert env.status(late) == "closed"
    assert env.action(late, "reopen").status_code == 409  # 房間仍被佔用，不能重開


def test_staff_close_and_reopen(env):
    b = env.booking()
    env.agree(b)
    r = env.action(b, "close", reason="Booking.com 已售出")
    assert r.json()["status"] == "closed" and r.json()["close_reason"] == "staff"
    page = env.guest.get(env.path(b))
    assert "已被其他旅客下訂" in page.text and "請不要再匯款" in page.text
    assert env.report(b).status_code == 409
    assert env.action(b, "reopen").json()["status"] == "pending"
    env.report(b)
    assert env.status(b) == "reported"
    assert env.action(b, "close").status_code == 409  # 已回報的要用退回或取消


def test_link_expires(env, monkeypatch):
    b = env.booking()
    env.agree(b)
    real_now = services.utcnow()
    monkeypatch.setattr(services, "utcnow", lambda: real_now + timedelta(hours=73))
    page = env.guest.get(env.path(b))
    assert "已超過有效期限" in page.text and "111-222-333" not in page.text
    assert env.report(b).status_code == 409
    assert env.status(b) == "expired"
    r = env.action(b, "reopen")
    assert r.json()["status"] == "pending"
    assert env.report(b).status_code == 200 and env.status(b) == "reported"


def test_reported_booking_does_not_expire(env, monkeypatch):
    b = env.booking()
    env.agree(b), env.report(b)
    real_now = services.utcnow()
    monkeypatch.setattr(services, "utcnow", lambda: real_now + timedelta(days=20))  # 登入效期 30 天內
    assert env.status(b) == "reported"


def test_custom_expiry_and_validation(env):
    r = env.admin.post("/api/admin/bookings", json={
        "guest_name": "A", "guest_email": "a@example.com", "check_in": "2031-05-10", "check_out": "2031-05-11",
        "room_type_id": env.room_id, "total_amount": 100, "deposit_amount": 50, "expires_at": "2020-01-01T00:00:00Z",
    })
    assert r.status_code == 400
    b = env.booking(expires_at="2031-01-01T12:00:00+08:00", free_cancel_until=None)
    assert b["expires_at"] == "2031-01-01T04:00:00Z" and b["free_cancel_until"] is None
    for bad in ({"check_out": "2031-05-10"}, {"deposit_amount": 99999}, {"guest_email": "nope"},
                {"room_type_id": 999}, {"guest_name": " "}, {"total_amount": -1}):
        payload = {"guest_name": "A", "guest_email": "a@example.com", "check_in": "2031-05-10",
                   "check_out": "2031-05-11", "room_type_id": env.room_id, "total_amount": 100, "deposit_amount": 50, **bad}
        assert env.admin.post("/api/admin/bookings", json=payload).status_code == 400, bad


def test_reject_report_returns_to_pending(env):
    b = env.booking()
    env.agree(b), env.report(b)
    r = env.action(b, "reject-report", reason="查無此筆匯款")
    data = r.json()
    assert data["status"] == "pending" and data["bank_last5"] is None and data["reported_at"] is None
    page = env.guest.get(env.path(b))
    assert "111-222-333" in page.text  # 客人可以重新回報
    env.report(b, bank_last5="99999")
    assert env.status(b) == "reported"


def test_confirm_without_report_and_cancel(env):
    a, b = env.booking(), env.booking()
    r = env.action(a, "confirm")  # 例如客人現場付現
    assert r.json()["status"] == "confirmed" and len(env.mailer.sent) == 1
    assert env.status(b) == "closed"
    assert env.action(a, "cancel", reason="客人來電取消").json()["status"] == "cancelled"
    assert "這筆訂房已取消" in env.guest.get(env.path(a)).text
    assert env.action(a, "cancel").status_code == 409
    # 取消後房間釋出，另一筆可以重新開啟
    assert env.action(b, "reopen").json()["status"] == "pending"


def test_changing_terms_requires_new_agreement(env):
    b = env.booking()
    env.agree(b)
    r = env.admin.patch(f"/api/admin/bookings/{b['id']}", json={"internal_note": "熟客"})
    assert r.json()["agreed_at"] and r.json()["internal_note"] == "熟客"
    r = env.admin.patch(f"/api/admin/bookings/{b['id']}", json={"deposit_amount": 3000})
    assert r.json()["agreed_at"] is None and r.json()["deposit_amount"] == 3000
    assert env.report(b).status_code == 400
    env.agree(b), env.report(b)
    r = env.admin.patch(f"/api/admin/bookings/{b['id']}", json={"deposit_amount": 1})
    assert r.status_code == 409  # 已回報後不可改金額
    assert env.admin.patch(f"/api/admin/bookings/{b['id']}", json={"status": "confirmed"}).status_code == 400


def test_notice_versions(env):
    b = env.booking()
    old = env.admin.get("/api/admin/notice").json()
    env.agree(b)
    new = env.admin.put("/api/admin/notice", json={"body": "新規定\n全館禁止攜帶寵物。"}).json()
    assert new["id"] != old["id"]
    # 已同意的客人看到的仍是當時同意的版本；新訂單看到新版本
    assert "全館禁止攜帶寵物" not in env.guest.get(env.path(b)).text
    assert "全館禁止攜帶寵物" in env.guest.get(env.path(env.booking(check_in="2031-06-01", check_out="2031-06-02"))).text


def test_list_filter_and_search(env):
    a = env.booking(guest_name="林大華")
    env.booking(guest_name="陳小美", check_in="2031-07-01", check_out="2031-07-02")
    env.agree(a), env.report(a)
    assert len(env.admin.get("/api/admin/bookings").json()) == 2
    reported = env.admin.get("/api/admin/bookings", params={"status": "reported"}).json()
    assert [x["guest_name"] for x in reported] == ["林大華"]
    assert [x["guest_name"] for x in env.admin.get("/api/admin/bookings", params={"q": "小美"}).json()] == ["陳小美"]
    assert env.admin.get("/api/admin/bookings", params={"status": "bogus"}).status_code == 400


def test_guest_page_escapes_html(env):
    b = env.booking(guest_name="<script>alert(1)</script>", guest_note="<b>x</b>")
    page = env.guest.get(env.path(b))
    assert "<script>alert(1)</script>" not in page.text and "&lt;script&gt;" in page.text
    env.action(b, "confirm")
    assert "<script>" not in env.mailer.sent[0].get_body(("html",)).get_content()


def test_sqlite_pragmas_and_strict(env):
    conn = db.connect(env.settings.db_path)
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    tables = conn.execute("SELECT name, strict FROM pragma_table_list WHERE schema = 'main' AND type = 'table' AND name NOT LIKE 'sqlite_%'").fetchall()
    assert len(tables) == 8 and all(t["strict"] == 1 for t in tables)
    conn.close()
