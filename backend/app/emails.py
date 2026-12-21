"""確認信內容。"""
from __future__ import annotations

from datetime import datetime, timezone
from html import escape
from zoneinfo import ZoneInfo

TAIPEI = ZoneInfo("Asia/Taipei")
WEEKDAYS = "一二三四五六日"


def fmt_money(amount: int) -> str:
    return f"NT$ {amount:,}"


def fmt_date(value: str) -> str:
    d = datetime.strptime(value, "%Y-%m-%d")
    return f"{d.year}/{d.month:02d}/{d.day:02d}（{WEEKDAYS[d.weekday()]}）"


def fmt_datetime(value: str | None) -> str:
    """UTC 的 ISO 字串 → 台北時間。"""
    if not value:
        return ""
    dt = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone(TAIPEI)
    return dt.strftime("%Y/%m/%d %H:%M")


def render_confirmation(booking: dict, settings: dict[str, str]) -> tuple[str, str, str]:
    subject = f"【山羊青旅 G.O.A.T】訂房成功確認（訂單編號 {booking['code']}）"
    if booking["free_cancel_until"]:
        cancel_deadline = f"{fmt_datetime(booking['free_cancel_until'])}（台灣時間）前"
        cancel_line = f"最後免費取消時間：{cancel_deadline}"
    else:
        cancel_line = "最後免費取消時間：此訂單已超過免費取消期限"
    rows = [
        ("訂單編號", booking["code"]),
        ("訂房人", booking["guest_name"]),
        ("入住日期", f"{fmt_date(booking['check_in'])} 15:00 後"),
        ("退房日期", f"{fmt_date(booking['check_out'])} 11:00 前"),
        ("晚數", f"{booking['nights']} 晚"),
        ("房型", f"{booking['room_type_name']} × {booking['room_count']}"),
        ("入住人數", f"{booking['guest_count']} 人"),
        ("總金額", fmt_money(booking["total_amount"])),
        ("已收訂金", fmt_money(booking["deposit_amount"])),
        ("入住時應付餘款", fmt_money(booking["balance_amount"])),
    ]
    if booking["guest_note"]:
        rows.append(("備註", booking["guest_note"]))

    text = "\n".join(
        [
            f"{booking['guest_name']} 您好：",
            "",
            "我們已收到您的訂金，訂房成功！以下是您的訂房資訊：",
            "",
            *[f"{label}：{value}" for label, value in rows],
            "",
            cancel_line,
            f"取消方法：{settings['cancel_method']}",
            "",
            f"訂房資訊頁面：{booking['link']}",
            "",
            "期待您的到來。",
            "山羊青旅 G.O.A.T",
        ]
    )

    table = "".join(
        f'<tr><td style="padding:6px 16px 6px 0;color:#5b5b5b;white-space:nowrap;vertical-align:top">{escape(label)}</td>'
        f'<td style="padding:6px 0">{escape(str(value))}</td></tr>'
        for label, value in rows
    )
    html = (
        '<div style="max-width:560px;margin:0 auto;font-family:\'Songti TC\',\'Noto Serif TC\',serif;'
        'color:#001a09;line-height:1.8">'
        '<div style="background:#392613;color:#f4f2ec;padding:18px 24px;font-size:20px;letter-spacing:.2em">'
        "山羊青旅 G.O.A.T</div>"
        '<div style="padding:24px">'
        f"<p>{escape(booking['guest_name'])} 您好：</p>"
        "<p>我們已收到您的訂金，<strong>訂房成功</strong>！以下是您的訂房資訊：</p>"
        f'<table style="border-collapse:collapse;margin:12px 0">{table}</table>'
        f'<p style="background:#f0eee8;padding:12px 16px;margin:16px 0"><strong>{escape(cancel_line)}</strong><br>'
        f"取消方法：{escape(settings['cancel_method'])}</p>"
        f'<p><a href="{escape(booking["link"])}" style="color:#392613">查看訂房資訊頁面</a></p>'
        "<p>期待您的到來。<br>山羊青旅 G.O.A.T</p>"
        "</div></div>"
    )
    return subject, text, html
