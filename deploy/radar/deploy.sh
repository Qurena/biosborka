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
sudo mkdir -p /opt/biosborka/releases/$REV
sudo tar -xzf /tmp/biosborka-$REV.tgz -C /opt/biosborka/releases/$REV
echo "$FULL_REV" | sudo tee /opt/biosborka/releases/$REV/REVISION >/dev/null
# срезы, построенные на сервере, переживают выкладку; эталонные срезы из git обновляются
sudo mkdir -p /opt/biosborka/shared/snapshots /opt/biosborka/shared/data
sudo cp -f /opt/biosborka/releases/$REV/snapshots/*.json /opt/biosborka/shared/snapshots/
sudo rm -rf /opt/biosborka/releases/$REV/snapshots
sudo ln -sfn /opt/biosborka/shared/snapshots /opt/biosborka/releases/$REV/snapshots
sudo ln -sfn /opt/biosborka/shared/data /opt/biosborka/releases/$REV/data
if [ ! -x /opt/biosborka/venv/bin/uvicorn ]; then
  sudo python3 -m venv /opt/biosborka/venv
  sudo /opt/biosborka/venv/bin/pip install -q "fastapi>=0.115,<1" "uvicorn[standard]>=0.30,<1" "pydantic>=2,<3"
fi
sudo chown -R biosborka:biosborka /opt/biosborka/shared
sudo ln -sfn /opt/biosborka/releases/$REV /opt/biosborka/app
sudo cp /opt/biosborka/app/deploy/radar/biosborka-radar.service /etc/systemd/system/
sudo cp /opt/biosborka/app/deploy/radar/nginx-biosborka.conf /etc/nginx/sites-available/biosborka
sudo ln -sfn /etc/nginx/sites-available/biosborka /etc/nginx/sites-enabled/biosborka
sudo systemctl daemon-reload
sudo systemctl enable --now biosborka-radar
sudo systemctl restart biosborka-radar
if sudo nginx -t; then sudo systemctl reload nginx; else sudo rm -f /etc/nginx/sites-enabled/biosborka; echo "nginx -t не прошёл — сайт радара отключён, чужие сайты не затронуты"; exit 1; fi
sudo ufw status | grep -q "50000:50099" || echo "ВНИМАНИЕ: порт 50043 закрыт в ufw"
for i in $(seq 1 20); do curl -fsS http://127.0.0.1:8790/health && break; sleep 1; done
echo; echo "release $REV deployed"
REMOTE
