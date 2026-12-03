#!/usr/bin/env bash
# Выкладка радара на Webdock: ./deploy/radar/deploy.sh user@host
# Код берётся из текущего коммита (git archive), не из рабочей копии.
set -euo pipefail
TARGET="${1:?укажите user@host}"
REV="$(git rev-parse --short HEAD)"
FULL_REV="$(git rev-parse HEAD)"
git archive --format=tar HEAD app scripts snapshots radar_inputs docs/team deploy/radar pyproject.toml \
  | gzip > "/tmp/biosborka-$REV.tgz"
scp -q "/tmp/biosborka-$REV.tgz" "$TARGET:/tmp/"
ssh "$TARGET" "REV=$REV FULL_REV=$FULL_REV bash -s" <<'REMOTE'
set -euo pipefail
id biosborka >/dev/null 2>&1 || sudo useradd --system --home /opt/biosborka --shell /usr/sbin/nologin biosborka
archive="/tmp/biosborka-$REV.tgz"
release="/opt/biosborka/releases/$REV"
shared="/opt/biosborka/shared/snapshots"
staging="$(mktemp -d)"
trap 'rm -rf "$staging"' EXIT
sudo mkdir -p "$release" "$shared" /opt/biosborka/shared/data
sudo tar -xzf "$archive" --exclude='snapshots' -C "$release"
tar -xzf "$archive" -C "$staging" snapshots
echo "$FULL_REV" | sudo tee "$release/REVISION" >/dev/null
# Ревизия, уже доступная по публичной ссылке, сохраняет исходное содержимое.
for src in "$staging"/snapshots/*.json; do
  dst="$shared/${src##*/}"
  if ! sudo test -e "$dst"; then
    tmp="$(sudo mktemp "$shared/.incoming.XXXXXXXX")"
    sudo install -m 0644 "$src" "$tmp"
    if ! sudo ln -T "$tmp" "$dst" && ! sudo test -e "$dst"; then
      sudo rm -f "$tmp"
      exit 1
    fi
    sudo rm -f "$tmp"
  fi
  if ! sudo cmp -s "$src" "$dst"; then
    echo "Сохранена опубликованная версия ${src##*/}. Для данных из git нужен новый номер версии." >&2
  fi
done
sudo ln -sfnT "$shared" "$release/snapshots"
sudo ln -sfn /opt/biosborka/shared/data /opt/biosborka/releases/$REV/data
if [ ! -x /opt/biosborka/venv/bin/uvicorn ]; then
  sudo python3 -m venv /opt/biosborka/venv
  sudo /opt/biosborka/venv/bin/pip install -q "fastapi>=0.115,<1" "uvicorn[standard]>=0.30,<1" "pydantic>=2,<3"
fi
sudo chown -R biosborka:biosborka /opt/biosborka/shared
sudo ln -sfn /opt/biosborka/releases/$REV /opt/biosborka/app
sudo cp /opt/biosborka/app/deploy/radar/biosborka-radar.service /etc/systemd/system/
sudo cp /opt/biosborka/app/deploy/radar/biosborka-radar-daily.service /opt/biosborka/app/deploy/radar/biosborka-radar-daily.timer /opt/biosborka/app/deploy/radar/biosborka-radar-watch.service /opt/biosborka/app/deploy/radar/biosborka-radar-watch.timer /etc/systemd/system/
sudo cp /opt/biosborka/app/deploy/radar/nginx-biosborka.conf /etc/nginx/sites-available/biosborka
sudo ln -sfn /etc/nginx/sites-available/biosborka /etc/nginx/sites-enabled/biosborka
sudo systemctl daemon-reload
sudo systemctl enable --now biosborka-radar
sudo systemctl restart biosborka-radar
sudo systemctl enable --now biosborka-radar-daily.timer biosborka-radar-watch.timer
if sudo nginx -t; then sudo systemctl reload nginx; else sudo rm -f /etc/nginx/sites-enabled/biosborka; echo "nginx -t не прошёл — сайт радара отключён, чужие сайты не затронуты"; exit 1; fi
sudo ufw status | grep -q "50000:50099" || echo "ВНИМАНИЕ: порт 50043 закрыт в ufw"
for i in $(seq 1 20); do curl -fsS http://127.0.0.1:8790/health && break; sleep 1; done
echo; echo "release $REV deployed"
REMOTE
