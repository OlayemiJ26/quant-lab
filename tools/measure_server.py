"""Sample the running stack and write the measured figures, for results/phase-1/.

    python3 tools/measure_server.py --minutes 30          # on the server, from ~/quant-lab

Standard library only. Every --every seconds it reads the API's /v1/ops (the Data and ops
page's source) and /v1/snapshot, then reports what it saw: exchange-to-kdb latency, message
rates, consumer lag, kdb memory and rows, storage, and how fresh the prices were. Figures
are as measured on this machine during this window; nothing is extrapolated.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def get(base: str, path: str) -> dict[str, Any]:
    with urllib.request.urlopen(base + path, timeout=20) as resp:
        body: dict[str, Any] = json.loads(resp.read())
        return body


def machine() -> dict[str, Any]:
    mem_gb = None
    meminfo = Path("/proc/meminfo")
    if meminfo.exists():
        mem_gb = round(int(meminfo.read_text().split()[1]) / 1024 / 1024, 1)
    cpu = ""
    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.exists():
        for line in cpuinfo.read_text().splitlines():
            if line.startswith("model name"):
                cpu = line.split(":", 1)[1].strip()
                break
    return {
        "host": platform.node(),
        "cpus": os.cpu_count(),
        "cpu_model": cpu,
        "memory_gb": mem_gb,
        "kernel": platform.release(),
    }


def summary(xs: list[float]) -> dict[str, float] | None:
    if not xs:
        return None
    s = sorted(xs)
    return {"min": s[0], "median": statistics.median(s), "max": s[-1], "samples": len(s)}


def sample(base: str) -> dict[str, Any]:
    ops = get(base, "/v1/ops")
    snap = get(base, "/v1/snapshot")
    feeds = ops.get("services", {}).get("ingest", {}).get("details") or {}
    msgs = sum(f.get("msgs_per_s", 0) for f in feeds.values() if isinstance(f, dict))
    lag = {g: v.get("total") for g, v in ops.get("consumer_lag", {}).items()}
    ages = [
        (snap["as_of_ns"] - r["last_bar_end_ns"]) / 1e9
        for r in snap["crypto"]
        if r.get("last_bar_end_ns")
    ]
    kdb = ops.get("kdb", {})
    return {
        "t": time.time(),
        "msgs_per_s": msgs,
        "lag": lag,
        "latency": kdb.get("latency"),
        "mem_heap": kdb.get("memHeap"),
        "mem_cap": kdb.get("memCap"),
        "rows": kdb.get("rows"),
        "storage_bytes": ops.get("storage", {}).get("bytes"),
        "bar_age_s": max(ages) if ages else None,
        "services_ok": sum(
            1 for s in ops.get("services", {}).values() if s.get("status") in ("ok", "stub")
        ),
        "services": len(ops.get("services", {})),
    }


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--api", default="http://127.0.0.1:8000")
    p.add_argument("--minutes", type=float, default=30)
    p.add_argument("--every", type=float, default=10)
    p.add_argument("--out", default="results/phase-1")
    a = p.parse_args()

    start = datetime.now(UTC)
    end = time.time() + a.minutes * 60
    samples = []
    while True:
        try:
            samples.append(sample(a.api))
            s = samples[-1]
            lat = s["latency"] or {}
            print(
                f"{datetime.now(UTC):%H:%M:%S}  msgs/s {s['msgs_per_s']:>6}  "
                f"p95 {(lat.get('p95') or 0) / 1e6:>7.1f} ms  "
                f"services {s['services_ok']}/{s['services']}",
                flush=True,
            )
        except Exception as err:  # a failed sample is reported and counted, not fatal
            print(f"sample failed: {err}", flush=True)
            samples.append({"t": time.time(), "error": str(err)})
        if time.time() + a.every > end:
            break
        time.sleep(a.every)

    ok = [s for s in samples if "error" not in s]
    last = ok[-1] if ok else {}
    lat = [s["latency"] for s in ok if s.get("latency") and s["latency"].get("count")]
    result = {
        "window": {
            "start": start.isoformat(),
            "end": datetime.now(UTC).isoformat(),
            "minutes": a.minutes,
            "samples": len(samples),
            "failed_samples": len(samples) - len(ok),
        },
        "machine": machine(),
        "messages_per_s": summary([s["msgs_per_s"] for s in ok]),
        "exchange_to_kdb_ms": {
            "note": "per sample: percentiles over the RDB's last 10,000 trades",
            "p50": summary([x["p50"] / 1e6 for x in lat if x.get("p50") is not None]),
            "p95": summary([x["p95"] / 1e6 for x in lat if x.get("p95") is not None]),
            "p99": summary([x["p99"] / 1e6 for x in lat if x.get("p99") is not None]),
        },
        "max_consumer_lag": {
            g: max((s["lag"].get(g) or 0) for s in ok) for g in (last.get("lag") or {})
        },
        "price_age_s": summary([s["bar_age_s"] for s in ok if s.get("bar_age_s") is not None]),
        "kdb": {
            "heap_bytes": last.get("mem_heap"),
            "cap_bytes": last.get("mem_cap"),
            "rows": last.get("rows"),
        },
        "storage_bytes": last.get("storage_bytes"),
        "services_healthy_min": min((s["services_ok"] for s in ok), default=None),
    }
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"m8-server-{start:%Y%m%dT%H%MZ}.json"
    path.write_text(json.dumps(result, indent=2))
    print(f"\nwrote {path}")
    print(
        json.dumps(
            {k: result[k] for k in ("messages_per_s", "exchange_to_kdb_ms", "price_age_s")},
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
