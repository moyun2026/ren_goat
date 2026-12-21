#!/usr/bin/env bash
# 把後端部署到主機（可重複執行）。用法：backend/deploy/deploy.sh root@主機
#   - 上傳 backend/ 的程式到 /opt/ren_goat/backend（不含 .venv、data、.env、tests）
#   - 建立 /opt/ren_goat/venv 並安裝 requirements.txt
#   - 第一次執行時建立 /etc/ren_goat/backend.env（root:goat 640）；之後不覆蓋，機密請直接在主機上編輯
#   - 安裝並重啟 systemd 服務 ren_goat-backend（127.0.0.1:8100）
# Caddy 的反向代理由 deploy/setup-server.sh 負責（BACKEND_PORT=8100）。
set -euo pipefail
HOST="${1:?用法：deploy.sh root@主機}"
HERE="$(cd "$(dirname "$0")/.." && pwd)"

rsync -az --delete \
  --exclude '.venv/' --exclude 'data/' --exclude '.env' --exclude 'tests/' \
  --exclude '__pycache__/' --exclude '.pytest_cache/' --exclude '*.pyc' \
  "$HERE/" "$HOST:/opt/ren_goat/backend/"

ssh "$HOST" 'bash -s' <<'REMOTE'
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
dpkg -s python3-venv >/dev/null 2>&1 || { apt-get update -qq; apt-get install -y -qq python3-venv >/dev/null; }
chown -R root:goat /opt/ren_goat/backend
chmod -R u=rwX,g=rX,o= /opt/ren_goat/backend
[[ -x /opt/ren_goat/venv/bin/pip ]] || python3 -m venv /opt/ren_goat/venv
/opt/ren_goat/venv/bin/pip install -q --disable-pip-version-check -r /opt/ren_goat/backend/requirements.txt
chown -R root:goat /opt/ren_goat/venv && chmod -R g=rX,o= /opt/ren_goat/venv
install -d -m 750 -o root -g goat /etc/ren_goat
if [[ ! -f /etc/ren_goat/backend.env ]]; then
  cat > /etc/ren_goat/backend.env <<'ENV'
GOAT_DB_PATH=/var/lib/ren_goat/goat.db
GOAT_BASE_URL=https://www.goathostel.com
GOAT_COOKIE_SECURE=1
# 寄信：設定好 Gmail 的三個金鑰後，把 console 改成 gmail_api 並重啟服務
GOAT_MAIL_BACKEND=console
GOAT_MAIL_FROM_NAME=山羊青旅 G.O.A.T
GOAT_MAIL_FROM=
GMAIL_CLIENT_ID=
GMAIL_CLIENT_SECRET=
GMAIL_REFRESH_TOKEN=
ENV
  chown root:goat /etc/ren_goat/backend.env && chmod 640 /etc/ren_goat/backend.env
fi
install -m 644 /opt/ren_goat/backend/deploy/ren_goat-backend.service /etc/systemd/system/ren_goat-backend.service
systemctl daemon-reload
systemctl enable -q ren_goat-backend
systemctl restart ren_goat-backend
for _ in $(seq 1 20); do
  curl -fsS http://127.0.0.1:8100/api/health >/dev/null 2>&1 && { echo "後端已啟動：$(curl -fsS http://127.0.0.1:8100/api/health)"; exit 0; }
  sleep 0.5
done
echo "後端沒有在時間內回應：" >&2
journalctl -u ren_goat-backend -n 30 --no-pager >&2
exit 1
REMOTE
