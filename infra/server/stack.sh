#!/usr/bin/env bash
# Runs Docker Compose on the server with the right files, so commands stay short:
#   infra/server/stack.sh up        build and start everything, in the background
#   infra/server/stack.sh ps        what is running, and whether it is healthy
#   infra/server/stack.sh logs api  follow one service's log (Ctrl+C to stop following)
#   infra/server/stack.sh restart kdb-rdb   restart one service
#   infra/server/stack.sh reload-today      refill kdb with today's data from Kafka
#   infra/server/stack.sh backfill 2026-12-24 2026-12-26   rebuild lost days of bars in kdb
#   infra/server/stack.sh down      stop everything (data is kept)
#   infra/server/stack.sh check     .env has the keys needed (prints names, never values)
set -euo pipefail
cd "$(dirname "$0")/../.."
[ -f .env ] || { echo "no .env in $(pwd): copy it here first"; exit 1; }
compose=(docker compose --env-file .env -f infra/compose.yaml -f infra/compose.server.yaml
         --profile kdb)
case "${1:-ps}" in
  up)    "${compose[@]}" up -d --build --remove-orphans ;;
  ps)    "${compose[@]}" ps --format 'table {{.Service}}\t{{.Status}}' ;;
  logs)  shift; "${compose[@]}" logs -f --tail 50 "$@" ;;
  restart) shift; "${compose[@]}" restart "$@" ;;
  reload-today)
    # Feed handler stopped first, so nothing reaches the fresh RDB before it rewinds to
    # midnight UTC on start (ADR 0009). Prices keep flowing into Kafka meanwhile.
    "${compose[@]}" stop kdb-handler
    "${compose[@]}" restart kdb-rdb
    sleep 5
    "${compose[@]}" start kdb-handler
    echo "kdb-handler is reloading today; check with:"
    echo "  docker logs quant-lab-kdb-handler-1 2>&1 | grep -E 'reloading|rewound'" ;;
  backfill)
    # Reads the archived bars from S3 and writes those days to kdb's disk (HDB).
    shift; "${compose[@]}" exec -T api python -m qlab_services.backfill "$@" ;;
  down)  "${compose[@]}" down ;;
  check)
    for k in KDB_LICENSE_B64 FRED_API_KEY S3_ACCESS_KEY S3_SECRET_KEY STREAM_PAIRS COINBASE_PRODUCTS; do
      if grep -qE "^${k}=[^[:space:]#]+" .env; then echo "  set      $k"; else echo "  MISSING  $k"; fi
    done ;;
  *) echo "usage: $0 up|ps|logs [service]|restart service|reload-today|backfill day...|down|check"; exit 1 ;;
esac
