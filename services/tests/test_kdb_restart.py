"""After an RDB restart the handler reloads today from Kafka (ADR 0009)."""

from datetime import UTC, datetime

from qlab_services.bus.topics import BARS_1M, DAILY, TRADES
from qlab_services.kdb_handler.service import rdb_restarted, replay_from_midnight_s, rewind_plan

NOW = datetime(2026, 12, 22, 19, 40, 30, tzinfo=UTC)


def test_empty_rdb_replays_from_midnight() -> None:
    stats = {"rows": {"trade": 0, "quote": 0, "bar1s": 0, "bar1m": 0, "daily": 0}}
    assert replay_from_midnight_s(stats, NOW) == 19 * 3600 + 40 * 60 + 30


def test_rdb_with_rows_continues_from_committed_offsets() -> None:
    stats = {"rows": {"trade": 0, "quote": 5, "bar1s": 0, "bar1m": 0, "daily": 0}}
    assert replay_from_midnight_s(stats, NOW) is None


def test_unknown_rdb_state_does_not_replay() -> None:
    assert replay_from_midnight_s({}, NOW) is None
    assert replay_from_midnight_s({"error": "connection refused"}, NOW) is None


def test_restart_is_seen_by_a_new_start_time() -> None:
    first = {"started": 100}
    assert not rdb_restarted(first, {"started": 100})
    assert rdb_restarted(first, {"started": 200})
    assert not rdb_restarted(first, {"error": "connection refused"})  # down, not restarted


def test_a_start_time_appearing_counts_as_a_restart() -> None:
    # Seen on the first server deploy: the new handler met the old RDB, without the field.
    old_rdb = {"rows": {"trade": 5}}
    assert rdb_restarted(old_rdb, {"started": 200})
    assert rdb_restarted({}, {"started": 200})  # RDB unreachable at start, then up
    assert not rdb_restarted(old_rdb, {"rows": {"trade": 9}})


def test_older_rdbs_report_row_counts_as_a_plain_list() -> None:
    # What the server's RDB actually sent: no table names, just counts.
    assert replay_from_midnight_s({"rows": [0, 0, 0, 0, 0]}, NOW) == 19 * 3600 + 40 * 60 + 30
    assert replay_from_midnight_s({"rows": [0, 12, 0, 0, 0]}, NOW) is None
    assert replay_from_midnight_s({"rows": "[0, 0]"}, NOW) is None  # unreadable: no reload


def test_reload_plan_reads_all_daily_prints_and_today_for_the_rest() -> None:
    plan = rewind_plan(3600.0, [TRADES.name, BARS_1M.name, DAILY.name])
    assert plan[TRADES.name] == plan[BARS_1M.name] == 3600.0
    assert plan[DAILY.name] == DAILY.retention_days * 86_400
