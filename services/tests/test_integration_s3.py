"""Archiver buffers writing to a real S3-compatible store (SeaweedFS in CI)."""

import os
import uuid

import pyarrow.parquet as pq
import pytest
from pyarrow import fs

from qcore.data import Side, Trade, Venue
from qlab_services.archiver.buffers import ArchiveBuffers

ENDPOINT = os.environ.get("S3_ENDPOINT_TEST")
pytestmark = pytest.mark.skipif(not ENDPOINT, reason="needs an S3 endpoint (S3_ENDPOINT_TEST)")

S = 10**9
T0 = 1_766_313_000 * S


def test_hour_of_trades_lands_in_s3_and_reads_back() -> None:
    assert ENDPOINT
    scheme, _, host = ENDPOINT.partition("://")
    s3 = fs.S3FileSystem(
        endpoint_override=host,
        scheme=scheme,
        region="us-east-1",
        allow_bucket_creation=True,
        access_key="any",
        secret_key="any",
    )
    bucket = f"it-{uuid.uuid4().hex[:8]}"
    s3.create_dir(bucket)
    b = ArchiveBuffers(s3, bucket)
    trades = [
        Trade(Venue.BINANCE, "BTCUSDT", i, 100.0, 0.5, Side.BUY, T0 + i * S, T0 + i * S)
        for i in range(1_000)
    ]
    for i, t in enumerate(trades):
        b.add("md.trades.v1", t, kafka_partition=2, offset=i)
    b.flush_all()
    path = (
        f"{bucket}/trades/venue=binance/symbol=BTCUSDT/date=2025-12-21/hour=10/"
        "part-02-00000000000000000000.parquet"
    )
    table = pq.read_table(path, filesystem=s3)
    assert table.num_rows == 1_000  # rows in the file == messages archived
    assert table.column("trade_id").to_pylist() == list(range(1_000))
    assert b.safe_offsets() == {("md.trades.v1", 2): 1_000}
