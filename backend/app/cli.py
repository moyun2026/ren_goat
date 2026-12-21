"""管理指令。

  python -m app.cli init-db
  python -m app.cli create-staff <帳號> <顯示名稱>     # 互動輸入密碼；或設環境變數 GOAT_STAFF_PASSWORD
  python -m app.cli set-password <帳號>
  python -m app.cli seed-demo                           # 範例房型與範例匯款資訊（僅供本機試用）
  python -m app.cli send-pending                        # 補寄寄件匣內未寄出的信
"""
from __future__ import annotations

import argparse
import getpass
import os
import sys

from . import db, mailer, security, services
from .config import Settings


def _read_password() -> str:
    password = os.environ.get("GOAT_STAFF_PASSWORD")
    if password is None:
        password = getpass.getpass("密碼：")
        if getpass.getpass("再輸入一次：") != password:
            sys.exit("兩次輸入不一致")
    if len(password) < 10:
        sys.exit("密碼至少 10 個字元")
    return password


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init-db")
    create = sub.add_parser("create-staff")
    create.add_argument("username")
    create.add_argument("display_name")
    setpw = sub.add_parser("set-password")
    setpw.add_argument("username")
    sub.add_parser("seed-demo")
    sub.add_parser("send-pending")
    args = parser.parse_args(argv)

    settings = Settings.from_env()
    db.init_db(settings.db_path)
    conn = db.connect(settings.db_path)
    try:
        if args.command == "init-db":
            print(f"資料庫已就緒：{settings.db_path}")
        elif args.command == "create-staff":
            username = args.username.strip().lower()
            if conn.execute("SELECT 1 FROM staff WHERE username = :u", {"u": username}).fetchone():
                sys.exit(f"帳號 {username} 已存在")
            password_hash = security.hash_password(_read_password())
            with db.tx(conn):
                conn.execute(
                    "INSERT INTO staff (username, display_name, password_hash, created_at) VALUES (:u, :d, :p, :now)",
                    {"u": username, "d": args.display_name, "p": password_hash, "now": services.now_ts()},
                )
            print(f"已建立帳號 {username}")
        elif args.command == "set-password":
            username = args.username.strip().lower()
            row = conn.execute("SELECT id FROM staff WHERE username = :u", {"u": username}).fetchone()
            if row is None:
                sys.exit(f"找不到帳號 {username}")
            password_hash = security.hash_password(_read_password())
            with db.tx(conn):
                conn.execute("UPDATE staff SET password_hash = :p WHERE id = :id", {"p": password_hash, "id": row["id"]})
                conn.execute("DELETE FROM staff_sessions WHERE staff_id = :id", {"id": row["id"]})  # 強制重新登入
            print(f"已更新 {username} 的密碼")
        elif args.command == "seed-demo":
            if not services.list_room_types(conn):
                for order, (name, capacity, price) in enumerate(
                    [("晨光　雙人房", 2, 3200), ("靜山　雙人房", 2, 3800), ("團圓　四人房", 4, 5200)]
                ):
                    services.create_room_type(
                        conn, {"name": name, "capacity": capacity, "base_price": price, "quantity": 1, "sort_order": order}
                    )
            services.update_settings(
                conn,
                {
                    "bank_name": "範例銀行（000）",
                    "bank_branch": "花蓮分行",
                    "bank_account": "0000-0000-000000",
                    "bank_holder": "範例戶名",
                    "linepay_qr_url": "/api/static/linepay-qr-sample.svg",
                },
            )
            services.current_notice(conn)
            print("已寫入範例房型、範例匯款資訊與範例 LINE Pay 收款碼")
        elif args.command == "send-pending":
            mailer.recover_outbox(settings.db_path)
            count = mailer.deliver_pending(settings.db_path, settings, mailer.make_mailer(settings))
            print(f"已寄出 {count} 封")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
