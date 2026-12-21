"""Every record survives an Avro round trip unchanged, using the exact topic schemas."""

import io

import fastavro
import pytest

from qcore.data import Bar, BarInterval, Quote, Side, Trade, Venue
from qlab_services.bus import schemas

T0 = 1_766_313_000_000_000_000
CASES = [
    (
        schemas.TRADE_SCHEMA,
        schemas.trade_to_dict,
        schemas.trade_from_dict,
        Trade(Venue.BINANCE, "BTCUSDT", 5000101, 96412.5, 0.25, Side.SELL, T0, T0 + 1),
    ),
    (
        schemas.QUOTE_SCHEMA,
        schemas.quote_to_dict,
        schemas.quote_from_dict,
        Quote(Venue.BINANCE, "BTCUSDT", 1, 100.0, 3.0, 100.5, 1.0, None, T0),
    ),
    (
        schemas.QUOTE_SCHEMA,
        schemas.quote_to_dict,
        schemas.quote_from_dict,
        Quote(Venue.COINBASE, "BTCUSD", 2, 100.0, 3.0, 100.5, 1.0, T0 - 5, T0),
    ),
    (
        schemas.BAR_SCHEMA,
        schemas.bar_to_dict,
        schemas.bar_from_dict,
        Bar(
            Venue.BINANCE, "BTCUSDT", BarInterval.M1, T0, 100.0, 102.0, 100.0, 101.0, 4.0, 405.0, 3
        ),
    ),
]


@pytest.mark.parametrize("schema, to_dict, from_dict, record", CASES)
def test_avro_round_trip(schema, to_dict, from_dict, record) -> None:
    parsed = fastavro.parse_schema(schema)
    buf = io.BytesIO()
    fastavro.schemaless_writer(buf, parsed, to_dict(record))
    buf.seek(0)
    assert from_dict(fastavro.schemaless_reader(buf, parsed)) == record
