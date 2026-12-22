#!/usr/bin/env bash
# 山羊青旅 G.O.A.T — 伺服器一次性安裝（Ubuntu 24.04，以 root 執行）
#
# 用法（在伺服器上）：
#   DOMAIN=example.com bash setup-server.sh
#   DOMAIN=example.com BACKEND_PORT=8100 bash setup-server.sh   # 後端上線後重跑，開啟後端反向代理
#
# DOMAIN 填裸網域（不含 www）。主要網址是 https://www.DOMAIN，裸網域 301 轉過去。
# 執行前 DNS 的 A 記錄（@ 與 www）要先指到這台機器，Caddy 才申請得到憑證。
#
# 做的事：
#   - 裝 Caddy、sqlite3、ufw（22/80/443）、自動安全更新，時區設為 Asia/Taipei
#   - 建立系統帳號 goat（之後跑後端用，不能登入）
#   - 目錄：
#       /srv/ren_goat          官網靜態檔（deploy/sync.sh 上傳到這裡）
#       /opt/ren_goat          後端程式預留位置
#       /var/lib/ren_goat      SQLite 資料庫（goat:goat 750，不在網站根目錄下）
#       /var/backups/ren_goat  每日備份（root 700，保留 14 天）
#   - 每日 04:10 用 sqlite3 .backup 備份 /var/lib/ren_goat/*.db（資料庫還不存在時略過）
#   - 寫入 Caddyfile；有給 BACKEND_PORT 時把 /api/*、/b/*、/admin 反向代理到
#     127.0.0.1:BACKEND_PORT；全站 header 用 ? 前綴，後端自己帶的標頭不會被蓋掉
# 重跑是安全的：不會動到既有的網站檔案、資料庫與備份；Caddyfile 會重新產生。

set -euo pipefail

SITE_DIR=/srv/ren_goat
APP_DIR=/opt/ren_goat
DATA_DIR=/var/lib/ren_goat
BACKUP_DIR=/var/backups/ren_goat
APP_USER=goat

if [[ $EUID -ne 0 ]]; then echo "請以 root 執行"; exit 1; fi
if [[ -z "${DOMAIN:-}" ]]; then
  if [[ -t 0 ]]; then read -rp "裸網域（例如 example.com，不含 www）: " DOMAIN
  else echo "請以環境變數提供 DOMAIN，例如：DOMAIN=example.com bash setup-server.sh"; exit 1; fi
fi
DOMAIN="${DOMAIN#www.}"
[[ -n "$DOMAIN" ]] || { echo "DOMAIN 不可為空"; exit 1; }
BACKEND_PORT="${BACKEND_PORT:-}"
if [[ -n "$BACKEND_PORT" && ! "$BACKEND_PORT" =~ ^[0-9]+$ ]]; then echo "BACKEND_PORT 必須是數字"; exit 1; fi

say() { printf '\n\033[1;33m▶ %s\033[0m\n' "$*"; }

say "更新系統並安裝 Caddy、sqlite3、防火牆、自動安全更新"
export DEBIAN_FRONTEND=noninteractive
apt-get -o DPkg::Lock::Timeout=300 update -qq
apt-get -o DPkg::Lock::Timeout=300 install -y -qq caddy sqlite3 ufw unattended-upgrades rsync cron >/dev/null
dpkg-reconfigure -f noninteractive unattended-upgrades >/dev/null 2>&1 || true
timedatectl set-timezone Asia/Taipei

say "設定防火牆（22 / 80 / 443）"
ufw allow 22/tcp >/dev/null
ufw allow 80/tcp >/dev/null
ufw allow 443 >/dev/null
ufw --force enable >/dev/null

say "建立帳號 $APP_USER 與目錄"
id "$APP_USER" >/dev/null 2>&1 || useradd --system --home-dir "$APP_DIR" --shell /usr/sbin/nologin "$APP_USER"
mkdir -p "$SITE_DIR"
install -d -o "$APP_USER" -g "$APP_USER" -m 750 "$APP_DIR" "$DATA_DIR"
install -d -o root -g root -m 700 "$BACKUP_DIR"

say "安裝每日 SQLite 備份（04:10，保留 14 天）"
cat > /usr/local/bin/ren_goat-backup <<EOF
#!/usr/bin/env bash
# 用 sqlite3 .backup 取得一致的快照（不要直接 cp，寫入中的檔案會壞）
set -euo pipefail
shopt -s nullglob
stamp=\$(date +%Y%m%d-%H%M%S)
for db in $DATA_DIR/*.db; do
  out="$BACKUP_DIR/\$(basename "\$db" .db)-\$stamp.db"
  sqlite3 "\$db" ".timeout 10000" ".backup '\$out'"
  [[ \$(sqlite3 "\$out" "PRAGMA integrity_check;") == ok ]] || { echo "備份檢查失敗：\$out" >&2; exit 1; }
  gzip "\$out"
done
find $BACKUP_DIR -name '*.db.gz' -mtime +14 -delete
EOF
chmod 755 /usr/local/bin/ren_goat-backup
cat > /etc/cron.d/ren_goat-backup <<'EOF'
10 4 * * * root /usr/local/bin/ren_goat-backup
EOF

say "寫入 /etc/caddy/Caddyfile（www.$DOMAIN 為主，$DOMAIN 轉址）"
API_BLOCK=""
if [[ -n "$BACKEND_PORT" ]]; then
  API_BLOCK="
	@backend path /api/* /b/* /admin
	handle @backend {
		reverse_proxy 127.0.0.1:$BACKEND_PORT
	}
"
fi
cat > /etc/caddy/Caddyfile <<EOF
www.$DOMAIN {
	encode zstd gzip
	header {
		?X-Content-Type-Options nosniff
		?Referrer-Policy strict-origin-when-cross-origin
	}
$API_BLOCK
	handle {
		root * $SITE_DIR
		# HTML/CSS/JS 每次都向伺服器重新驗證（沒變回 304），避免新 HTML 配到舊 CSS；
		# 圖片檔名不帶版本號，只快取 1 小時。只作用在官網靜態檔，不影響後端路徑。
		@images path /images/*
		@pages not path /images/*
		header @images Cache-Control "public, max-age=3600"
		header @pages Cache-Control no-cache
		file_server
	}
}

$DOMAIN {
	redir https://www.$DOMAIN{uri} permanent
}
EOF
caddy validate --config /etc/caddy/Caddyfile >/dev/null
systemctl enable caddy >/dev/null
systemctl reload caddy || systemctl restart caddy

say "完成。接著在本機執行 deploy/sync.sh 上傳網站檔案。"
[[ -n "$BACKEND_PORT" ]] || echo "（後端反向代理尚未開啟；後端上線後以 BACKEND_PORT=<埠號> 重跑本腳本）"
