"""Can this machine reach every outside source Quant Lab needs? Run it first on a new server.

    python3 tools/connectivity_check.py

Standard library only, so it runs on a fresh server before anything is installed. Each check
makes one request (or opens and closes one WebSocket) and reports what came back. HTTP 451 means
the source refuses this server's location. It sends no keys, so FRED is checked for reachability
only. Exit code 0 when every required source answered.
"""

from __future__ import annotations

import base64
import os
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlsplit

UA = "quant-lab-connectivity-check/1.0"


@dataclass
class Check:
    name: str
    url: str
    required: bool = True
    ok_codes: tuple[int, ...] = (200,)


CHECKS = [
    Check(
        "Binance live stream (WebSocket)",
        "wss://data-stream.binance.vision/stream?streams=btcusdt@trade",
        ok_codes=(101,),
    ),
    Check("Binance market data (REST)", "https://data-api.binance.vision/api/v3/time"),
    Check(
        "Binance archive files",
        "https://data.binance.vision/data/spot/daily/klines/BTCUSDT/1m/"
        "BTCUSDT-1m-2025-12-01.zip.CHECKSUM",
    ),
    Check(
        "Coinbase live stream (WebSocket)", "wss://ws-feed.exchange.coinbase.com", ok_codes=(101,)
    ),
    # Without a key FRED answers 400 ("api_key is not set"): reachable, which is all we test.
    Check(
        "FRED (reachability only)",
        "https://api.stlouisfed.org/fred/series/observations?series_id=DGS10",
        ok_codes=(200, 400),
    ),
    Check(
        "ECB data portal",
        "https://data-api.ecb.europa.eu/service/data/EXR/D.USD.EUR.SP00.A"
        "?lastNObservations=1&format=csvdata",
    ),
    Check(
        "Bank of England database",
        "https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp?csv.x=yes"
        "&Datefrom=01/Dec/2025&Dateto=05/Dec/2025&SeriesCodes=IUDSOIA&CSVF=TN&UsingCodes=Y",
        ok_codes=(200,),
    ),
    Check("GitHub (code)", "https://github.com/OlayemiJ26/quant-lab"),
    # The registry answers 401 to anonymous requests: reachable.
    Check("Docker Hub (images)", "https://registry-1.docker.io/v2/", ok_codes=(200, 401)),
    Check(
        "KX downloads (KDB-X installer)",
        "https://portal.dl.kx.com/assets/raw/kdb-x/install_kdb/~latest~/install_kdb.sh",
    ),
    Check("Python packages", "https://pypi.org/simple/pyarrow/"),
    Check("Node packages", "https://registry.npmjs.org/next"),
]


def http_status(url: str, timeout_s: float) -> int:
    req = urllib.request.Request(url, headers={"User-Agent": UA}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            resp.read(256)
            return int(resp.status)
    except urllib.error.HTTPError as err:
        return int(err.code)


def websocket_status(url: str, timeout_s: float) -> int:
    """Open a WebSocket handshake by hand and return the HTTP status (101 = accepted)."""
    parts = urlsplit(url)
    secure = parts.scheme == "wss"
    port = parts.port or (443 if secure else 80)
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    key = base64.b64encode(os.urandom(16)).decode()
    raw = socket.create_connection((parts.hostname, port), timeout=timeout_s)
    sock = (
        ssl.create_default_context().wrap_socket(raw, server_hostname=parts.hostname)
        if secure
        else raw
    )
    try:
        sock.sendall(
            f"GET {path} HTTP/1.1\r\nHost: {parts.hostname}\r\nUpgrade: websocket\r\n"
            f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n"
            f"User-Agent: {UA}\r\n\r\n".encode()
        )
        head = b""
        while b"\r\n" not in head:
            chunk = sock.recv(1024)
            if not chunk:
                raise ConnectionError("closed before answering")
            head += chunk
        return int(head.split(b"\r\n", 1)[0].split()[1])
    finally:
        sock.close()


def run(check: Check, timeout_s: float = 20.0) -> tuple[bool, str]:
    start = time.monotonic()
    try:
        if check.url.startswith(("ws://", "wss://")):
            code = websocket_status(check.url, timeout_s)
        else:
            code = http_status(check.url, timeout_s)
    except Exception as err:  # reported, not raised
        return False, f"no answer: {type(err).__name__}: {err}"
    took = f"{(time.monotonic() - start) * 1000:.0f} ms"
    if code in check.ok_codes:
        return True, f"OK (HTTP {code}, {took})"
    if code == 451:
        return False, f"BLOCKED for this location (HTTP 451, {took})"
    return False, f"unexpected HTTP {code} ({took})"


def main() -> int:
    host = socket.gethostname()
    print(f"Quant Lab connectivity check from {host}\n")
    failed_required = 0
    for check in CHECKS:
        ok, detail = run(check)
        mark = "PASS" if ok else ("FAIL" if check.required else "warn")
        failed_required += (not ok) and check.required
        print(f"  {mark}  {check.name:<36} {detail}")
    print(
        "\nAll required sources reachable."
        if not failed_required
        else f"\n{failed_required} required source(s) not reachable: see FAIL lines."
    )
    return 0 if not failed_required else 1


if __name__ == "__main__":
    sys.exit(main())
