#!/usr/bin/env bash
# 山羊青旅 G.O.A.T — 把網站檔案上傳到伺服器（在本機執行）
#
# 用法：
#   deploy/sync.sh root@<伺服器 IP>
# 只上傳網頁需要的檔案；伺服器上多出來的舊檔會被刪除。

set -euo pipefail

HOST="${1:-${DEPLOY_HOST:-}}"
[[ -n "$HOST" ]] || { echo "用法：deploy/sync.sh root@<伺服器 IP>"; exit 1; }

cd "$(dirname "$0")/.."

rsync -az --delete \
  --exclude '.git/' --exclude '.gitignore' --exclude '.claude/' \
  --exclude '.DS_Store' --exclude '.gitkeep' --exclude 'deploy/' --exclude 'backend/' --exclude 'ios/' \
  ./ "$HOST:/srv/ren_goat/"

echo "已上傳到 $HOST:/srv/ren_goat/"
