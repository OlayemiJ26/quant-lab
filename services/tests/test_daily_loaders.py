import json
from datetime import UTC, date, datetime
from pathlib import Path

from qcore.data import DailyObservation
from qlab_services.loaders import sources
from qlab_services.loaders.service import load_once
from qlab_services.loaders.tracker import ChangeTracker

SAMPLES = Path(__file__).parents[2] / "data" / "samples"
LOADED = 1_766_400_000_000_000_000


def test_ecb_real_sample() -> None:
    obs = sources.parse_ecb((SAMPLES / "ecb/exr_2025-12-01_03.csv").read_text(), LOADED)
    assert obs[0] == DailyObservation("EURGBP.ECB", date(2025, 12, 1), 0.8778, "ecb", LOADED)
    assert [o.series_id for o in obs] == ["EURGBP.ECB"] * 3 + ["EURJPY.ECB"]
    assert obs[3].value == 180.28


def test_boe_real_sample() -> None:
    obs = sources.parse_boe((SAMPLES / "boe/sonia_2025-12-01_05.csv").read_text(), LOADED)
    assert len(obs) == 5
    assert obs[0] == DailyObservation("SONIA", date(2025, 12, 1), 3.9702, "boe", LOADED)


def test_fred_skips_missing_values() -> None:
    # Shaped like FRED's documented response (values invented); a real sample is captured
    # once the FRED_API_KEY secret exists.
    body = json.dumps(
        {
            "observations": [
                {
                    "realtime_start": "2025-12-22",
                    "realtime_end": "2025-12-22",
                    "date": "2025-12-01",
                    "value": "4.09",
                },
                {
                    "realtime_start": "2025-12-22",
                    "realtime_end": "2025-12-22",
                    "date": "2025-12-25",
                    "value": ".",
                },
            ]
        }
    )
    assert sources.parse_fred(body, "DGS10", LOADED) == [
        DailyObservation("UST10Y", date(2025, 12, 1), 4.09, "fred", LOADED)
    ]


def test_request_urls() -> None:
    r = sources.boe_request(date(2025, 12, 1), date(2025, 12, 5))
    assert "Datefrom=01/Dec/2025&Dateto=05/Dec/2025" in r.url and "User-Agent" in r.headers
    assert (
        "D.USD+GBP+JPY+CHF.EUR.SP00.A"
        in sources.ecb_request(date(2025, 12, 1), date(2025, 12, 5)).url
    )


def test_tracker_sends_first_prints_and_revisions_only() -> None:
    t = ChangeTracker()
    a = DailyObservation("SOFR", date(2025, 12, 1), 3.66, "fred", LOADED)
    same = DailyObservation("SOFR", date(2025, 12, 1), 3.66, "fred", LOADED + 1)
    revised = DailyObservation("SOFR", date(2025, 12, 1), 3.65, "fred", LOADED + 2)
    assert t.changed([a]) == [a]
    assert t.changed([same]) == []  # polled again, unchanged: not resent
    assert t.changed([revised]) == [revised]
    assert (t.first_prints, t.revisions) == (1, 1)


def test_tracker_primed_from_the_topic_does_not_resend() -> None:
    t = ChangeTracker()
    t.remember(DailyObservation("SONIA", date(2025, 12, 1), 3.9702, "boe", LOADED))
    assert (
        t.changed([DailyObservation("SONIA", date(2025, 12, 1), 3.9702, "boe", LOADED + 9)]) == []
    )


def test_one_failing_source_does_not_stop_the_others() -> None:
    def fetcher(req: sources.Request) -> str:
        if req.source == "ecb":
            raise TimeoutError("ecb slow")
        return (SAMPLES / "boe/sonia_2025-12-01_05.csv").read_text()

    obs, errors = load_once(fetcher, None, datetime(2025, 12, 6, 12, tzinfo=UTC))
    assert {o.series_id for o in obs} == {"SONIA"}
    assert set(errors) == {"ecb", "fred"}  # fred: no key
    assert all(
        o.published_ts_ns == int(datetime(2025, 12, 6, 12, tzinfo=UTC).timestamp() * 1e9)
        for o in obs
    )


def test_rows_by_source() -> None:
    from qlab_services.loaders.service import rows_by_source

    obs = [
        DailyObservation("SONIA", date(2025, 12, 1), 3.9, "boe", 1_764_633_600 * 10**9),
        DailyObservation("EURUSD.ECB", date(2025, 12, 1), 1.1, "ecb", 1_764_633_600 * 10**9),
        DailyObservation("SONIA", date(2025, 12, 2), 3.9, "boe", 1_764_720_000 * 10**9),
    ]
    assert rows_by_source(obs) == {"boe": 2, "ecb": 1}
