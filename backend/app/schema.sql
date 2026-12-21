-- 山羊青旅訂房後台資料表。
-- 時間一律存 UTC 的 ISO 8601 文字（YYYY-MM-DDTHH:MM:SSZ），日期存 YYYY-MM-DD，金額為新台幣整數。
-- 查詢只用標準 SQL；搬到 PostgreSQL 時需改寫的只有本檔（STRICT、INTEGER PRIMARY KEY）。

CREATE TABLE IF NOT EXISTS staff (
  id INTEGER PRIMARY KEY,
  username TEXT NOT NULL UNIQUE,
  display_name TEXT NOT NULL,
  password_hash TEXT NOT NULL,
  is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
  created_at TEXT NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS staff_sessions (
  id INTEGER PRIMARY KEY,
  staff_id INTEGER NOT NULL REFERENCES staff(id),
  token_hash TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS room_types (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  capacity INTEGER NOT NULL CHECK (capacity >= 1),
  base_price INTEGER NOT NULL DEFAULT 0 CHECK (base_price >= 0),
  quantity INTEGER NOT NULL DEFAULT 1 CHECK (quantity >= 1),
  is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
  sort_order INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
) STRICT;

-- 訂房須知的每一次修改都是新的一列，最新一列生效；訂單記下客人同意的是哪一列。
CREATE TABLE IF NOT EXISTS notices (
  id INTEGER PRIMARY KEY,
  body TEXT NOT NULL,
  created_by INTEGER REFERENCES staff(id),
  created_at TEXT NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  updated_at TEXT NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS bookings (
  id INTEGER PRIMARY KEY,
  code TEXT NOT NULL UNIQUE,
  token TEXT NOT NULL UNIQUE,
  guest_name TEXT NOT NULL,
  guest_phone TEXT NOT NULL DEFAULT '',
  guest_email TEXT NOT NULL,
  check_in TEXT NOT NULL,
  check_out TEXT NOT NULL,
  room_type_id INTEGER NOT NULL REFERENCES room_types(id),
  room_count INTEGER NOT NULL DEFAULT 1 CHECK (room_count >= 1),
  guest_count INTEGER NOT NULL DEFAULT 1 CHECK (guest_count >= 1),
  total_amount INTEGER NOT NULL CHECK (total_amount >= 0),
  deposit_amount INTEGER NOT NULL CHECK (deposit_amount >= 0),
  guest_note TEXT NOT NULL DEFAULT '',
  internal_note TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL CHECK (status IN ('pending', 'reported', 'confirmed', 'closed', 'expired', 'cancelled')),
  close_reason TEXT CHECK (close_reason IN ('taken', 'staff')),
  expires_at TEXT NOT NULL,
  free_cancel_until TEXT,
  agreed_at TEXT,
  agreed_notice_id INTEGER REFERENCES notices(id),
  payment_method TEXT CHECK (payment_method IN ('bank_transfer', 'linepay_qr')),
  bank_last5 TEXT,
  linepay_payer_name TEXT,
  linepay_paid_at TEXT,
  reported_at TEXT,
  confirmed_at TEXT,
  confirmed_by INTEGER REFERENCES staff(id),
  cancelled_at TEXT,
  created_by INTEGER NOT NULL REFERENCES staff(id),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  CHECK (check_out > check_in),
  CHECK (deposit_amount <= total_amount)
) STRICT;

CREATE INDEX IF NOT EXISTS bookings_status_idx ON bookings (status, expires_at);
CREATE INDEX IF NOT EXISTS bookings_room_dates_idx ON bookings (room_type_id, check_in, check_out);

CREATE TABLE IF NOT EXISTS booking_events (
  id INTEGER PRIMARY KEY,
  booking_id INTEGER NOT NULL REFERENCES bookings(id),
  actor_type TEXT NOT NULL CHECK (actor_type IN ('staff', 'guest', 'system')),
  staff_id INTEGER REFERENCES staff(id),
  event TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
) STRICT;

CREATE INDEX IF NOT EXISTS booking_events_booking_idx ON booking_events (booking_id, id);

-- 寄件匣：交易內只寫入一列，交易結束後才呼叫寄信服務。
CREATE TABLE IF NOT EXISTS email_outbox (
  id INTEGER PRIMARY KEY,
  booking_id INTEGER REFERENCES bookings(id),
  kind TEXT NOT NULL,
  to_email TEXT NOT NULL,
  subject TEXT NOT NULL,
  body_text TEXT NOT NULL,
  body_html TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('pending', 'sending', 'sent', 'failed')),
  attempts INTEGER NOT NULL DEFAULT 0,
  last_error TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  sent_at TEXT
) STRICT;

CREATE INDEX IF NOT EXISTS email_outbox_status_idx ON email_outbox (status, id);
