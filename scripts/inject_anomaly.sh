#!/usr/bin/env bash
# Искусственная аномалия + запись окна в injections.log ("start end kind", unix time).
# Использование: ./scripts/inject_anomaly.sh <cpu|mem|io> [секунд]
# Зависимость: sudo apt install stress-ng
set -euo pipefail

kind="${1:?usage: $0 <cpu|mem|io> [seconds]}"
dur="${2:-60}"
log="$(cd "$(dirname "$0")/.." && pwd)/injections.log"

start=$(date +%s)
case "$kind" in
  cpu) stress-ng --cpu "$(nproc)" --timeout "${dur}s" ;;
  mem) stress-ng --vm 1 --vm-bytes 60% --vm-keep --timeout "${dur}s" ;;
  io)  stress-ng --hdd 2 --hdd-bytes 1G --timeout "${dur}s" ;;
  *)   echo "unknown kind: $kind" >&2; exit 1 ;;
esac
end=$(date +%s)

echo "$start $end $kind" >> "$log"
echo "записано: $kind $(date -d @$start +%T)-$(date -d @$end +%T)"
