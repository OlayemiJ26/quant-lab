#!/usr/bin/env bash
# One-shot health report for the server: paste its output when something looks wrong.
# Prints names, counts, dates and log lines only, never .env values or keys.
#   infra/server/diagnose.sh
cd "$(dirname "$0")/../.."
api=http://127.0.0.1:8000
day_ago=$(date -u -d '24 hours ago' +%Y-%m-%dT%H:00:00Z)
day_ago_end=$(date -u -d '23 hours ago' +%Y-%m-%dT%H:00:00Z)
two_weeks=$(date -u -d '14 days ago' +%Y-%m-%d)
today=$(date -u +%Y-%m-%d)
py() { python3 -c "$1" "${@:2}" 2>&1; }

echo "== code";            git log --oneline -1
echo "== services";        infra/server/stack.sh ps
echo "== memory";          free -h | head -2
echo "== restarts";        for c in redpanda ingest kdb-rdb kdb-handler; do
  docker inspect -f "$c: restarts={{.RestartCount}} started={{.State.StartedAt}} oom={{.State.OOMKilled}}" "quant-lab-$c-1"; done
echo "== kernel out-of-memory kills (last 7 days)"
  sudo journalctl -k --since "7 days ago" --no-pager 2>/dev/null | grep -iE 'out of memory|oom-kill|killed process' | tail -5 || true
echo "== kdb-handler: reload and warnings"
  docker logs quant-lab-kdb-handler-1 2>&1 | grep -v httpx2 | grep -iE 'reload|rewound|cannot tell|restarted|fail|error|warn' | tail -8
echo "== RDB (memory, today)"
  curl -s $api/v1/ops | py 'import json,sys; k=json.load(sys.stdin).get("kdb",{}); print("rows", k.get("rows"), "| today", k.get("today"), "| latency", k.get("latency"), "|", k.get("error",""))'
echo "== HDB (disk): days and tables"
  docker exec quant-lab-kdb-hdb-1 sh -c 'for d in /data/hdb/2*; do [ -d "$d" ] && echo "$(basename $d): $(ls $d | tr "\n" " ")"; done' 2>&1 | tail -8
echo "== bars 24 h ago (read from the HDB): $day_ago"
  curl -s "$api/v1/history/bars?symbol=BTCUSDT&interval=1m&start=$day_ago&end=$day_ago_end" | py 'import json,sys; d=json.load(sys.stdin); print(len(d.get("bars",[])), "bars", d.get("detail",""))'
echo "== live quotes"
  curl -s $api/v1/live/quotes | py 'import json,sys; d=json.load(sys.stdin); q=d.get("quotes",[]); print(len(q), "symbols", [(x["symbol"], x["age_ms"]) for x in q[:3]], d.get("detail",""))'
echo "== daily series: prints since $two_weeks"
  for s in UST10Y SOFR SONIA EURUSD.ECB; do
    curl -s "$api/v1/history/daily?series=$s&start=$two_weeks&end=$today" | py 'import json,sys; d=json.load(sys.stdin); o=d.get("observations",[]); print(sys.argv[1], len(o), "prints, latest", o[-1]["obs_date"] if o else "-", d.get("detail",""))' "$s"
  done
echo "== loaders (last runs)"
  docker logs quant-lab-loaders-1 2>&1 | grep -v httpx2 | tail -6 | cut -c1-220
