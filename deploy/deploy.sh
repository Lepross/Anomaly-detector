#!/usr/bin/env bash
# Деплой детектора на эту же машину: релиз -> симлинк -> рестарт -> healthcheck -> откат.
set -euo pipefail

BASE=/opt/detector
SHA=${CI_COMMIT_SHORT_SHA:?нужна переменная CI_COMMIT_SHORT_SHA}
REL="$BASE/releases/$SHA"
PORT=8000
PREV=$(readlink -f "$BASE/current")

switch_to() {  # атомарное переключение симлинка
    ln -sfn "$1" "$BASE/current.new"
    mv -T "$BASE/current.new" "$BASE/current"
}

healthy() {  # до 90 секунд ждём, что сервис жив и отдаёт СВОЮ метрику
    local out
    for _ in $(seq 1 30); do
        if systemctl is-active --quiet detector \
           && out=$(curl -sf "http://localhost:$PORT/metrics") \
           && grep -q '^anomaly_score{' <<<"$out"; then
            return 0
        fi
        sleep 3
    done
    return 1
}

echo "Релиз: $SHA, предыдущий: $PREV"
mkdir -p "$REL"
rsync -a --exclude __pycache__ detector requirements.txt "$REL/"
chmod -R a+rX "$REL"
"$BASE/venv/bin/pip" install -q -r "$REL/requirements.txt"

switch_to "$REL"
sudo -n systemctl restart detector

if healthy; then
    echo "OK: релиз $SHA работает"
else
    echo "ОШИБКА: healthcheck не пройден, откат на $PREV" >&2
    journalctl -u detector -n 30 --no-pager || true
    switch_to "$PREV"
    sudo -n systemctl restart detector
    if healthy; then echo "Откат выполнен, работает $PREV"; else echo "Откат тоже не помог!" >&2; fi
    exit 1
fi

# храним 5 последних релизов
ls -1dt "$BASE"/releases/* | tail -n +6 | xargs -r rm -rf