"""Record replay snapshots from the running API, for the free Vercel copy of the dashboard.

    python3 tools/export_replay.py --hours 24 --every-minutes 15   # on the server

Writes web/public/replay/: the Rates and FX views per curve and pair (rates/, fx/), the
Credit and Equities and vol pages at their default inputs (credit/, equities/, vol/), one
snapshot file per time (the same JSON /v1/snapshot returns
for that as_of), the Data and ops figures at export time, and manifest.json listing them.
The Vercel build reads these files instead of an API (NEXT_PUBLIC_STATIC=1). Times are
whole quarter hours at least REPLAY_MIN_AGE (10 minutes) in the past, as the API requires.
"""

from __future__ import annotations

import argparse
import json
import platform
import urllib.parse
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

RATES_CURVES = ("UST", "SONIA", "EURAAA")
FX_PAIRS = ("EURUSD", "GBPUSD", "EURGBP")
# Built from the Bank of England's yield-curve spreadsheets, which may not be republished
# without the Bank's permission (data/SOURCES.md): left out of the public copy unless
# --include-boe is given, once permission is granted.
BOE_DERIVED = {"SONIA", "GBPUSD", "EURGBP", "swap"}


def get(base: str, path: str) -> dict[str, Any]:
    with urllib.request.urlopen(base + path, timeout=60) as resp:
        body: dict[str, Any] = json.loads(resp.read())
        return body


def file_name(iso: str) -> str:
    """'2026-12-23T14:00:00Z' -> 'snap-2026-12-23T14-00-00Z.json' (no colons in file names)."""
    return "snap-" + iso.replace(":", "-") + ".json"


def times(now: datetime, hours: float, every_minutes: int) -> list[datetime]:
    latest = now - timedelta(minutes=11)
    latest = latest.replace(second=0, microsecond=0)
    latest -= timedelta(minutes=latest.minute % every_minutes)
    n = int(hours * 60 // every_minutes)
    return [latest - timedelta(minutes=every_minutes * i) for i in range(n, -1, -1)]


def export_rates(api: str, out: Path, as_of: str, include_boe: bool) -> None:
    """One Rates view per curve and one FX view per pair, as of ``as_of``."""
    last = urllib.parse.quote(as_of)
    for sub, key, names in (("rates", "curve", RATES_CURVES), ("fx", "pair", FX_PAIRS)):
        (out / sub).mkdir(exist_ok=True)
        for old in (out / sub).glob("*.json"):
            old.unlink()
        for name in names:
            if name in BOE_DERIVED and not include_boe:
                continue
            try:
                body = get(api, f"/v1/{sub}?{key}={name}&as_of={last}")
            except Exception as err:
                print(f"  skip {sub} {name}: {err}")
                continue
            if sub == "fx" and not include_boe:  # the carry table lists every pair
                body["carry"] = [r for r in body["carry"] if r["pair"] not in BOE_DERIVED]
            (out / sub / f"{name}.json").write_text(json.dumps(body, separators=(",", ":")))
            print(f"  {sub}/{name}.json")
    if include_boe:
        swap = get(api, f"/v1/rates/swap?as_of={last}")
        (out / "rates" / "swap.json").write_text(json.dumps(swap, separators=(",", ":")))


PRICER_DEFAULTS = (
    "style=european&model=bs&method=mc&right=call&expiry=1&barrier_kind=down-and-out"
    "&fixings=12&paths=100000"
)


def export_phase3(api: str, out: Path, as_of: str) -> None:
    """Credit, Equities and vol at their default inputs, as of ``as_of``. The equities view
    holds figures derived from the Ken French files (statistics, growth of 1, correlations),
    never the files' own returns."""
    last = urllib.parse.quote(as_of)
    files = {
        "credit/view.json": f"/v1/credit?as_of={last}",
        "equities/1Y.json": f"/v1/equities?window=1Y&as_of={last}",
        "equities/3Y.json": f"/v1/equities?window=3Y&as_of={last}",
        "equities/ALL.json": f"/v1/equities?window=ALL&as_of={last}",
        "vol/surface.json": f"/v1/vol/surface?as_of={last}",
        "vol/price.json": f"/v1/vol/price?{PRICER_DEFAULTS}&as_of={last}",
    }
    for name, path in files.items():
        try:
            body = get(api, path)
        except Exception as err:
            print(f"  skip {name}: {err}")
            continue
        (out / name).parent.mkdir(exist_ok=True)
        (out / name).write_text(json.dumps(body, separators=(",", ":")))
        print(f"  {name}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--api", default="http://127.0.0.1:8000")
    p.add_argument("--hours", type=float, default=24)
    p.add_argument("--every-minutes", type=int, default=15)
    p.add_argument("--out", default="web/public/replay")
    p.add_argument(
        "--include-boe",
        action="store_true",
        help="also record SONIA, the sterling pairs and the swap pricer",
    )
    p.add_argument(
        "--rates-only",
        metavar="AS_OF",
        help="record only the Rates, FX, Credit and Equities views as of this ISO time; "
        "keep the snapshots",
    )
    a = p.parse_args()

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    if a.rates_only:
        export_rates(a.api, out, a.rates_only, a.include_boe)
        export_phase3(a.api, out, a.rates_only)
        return
    for old in out.glob("snap-*.json"):
        old.unlink()
    now = datetime.now(UTC)
    kept = []
    for t in times(now, a.hours, a.every_minutes):
        iso = t.strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            snap = get(a.api, "/v1/snapshot?as_of=" + urllib.parse.quote(iso))
        except Exception as err:  # reported; the time is left out of the manifest
            print(f"  skip {iso}: {err}")
            continue
        if not any(r.get("last") is not None for r in snap["crypto"]):
            print(f"  skip {iso}: no prices yet")
            continue
        (out / file_name(iso)).write_text(json.dumps(snap, separators=(",", ":")))
        kept.append(iso)
    # Rates and FX: each curve and pair once, at the latest recorded time.
    if kept:
        export_rates(a.api, out, kept[-1], a.include_boe)
        export_phase3(a.api, out, kept[-1])
    ops = get(a.api, "/v1/ops")
    ops["recorded_at"] = now.isoformat()
    (out / "ops.json").write_text(json.dumps(ops, separators=(",", ":")))
    manifest = {
        "recorded_at": now.isoformat(),
        "host": platform.node(),
        "times": kept,
        "every_minutes": a.every_minutes,
        "files": {t: file_name(t) for t in kept},
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1))
    print(f"wrote {len(kept)} snapshots, ops.json and manifest.json to {out}")


if __name__ == "__main__":
    main()
