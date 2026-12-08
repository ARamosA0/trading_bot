from app.candles import CandleAggregator, aggregate_candles
from app.main import TIMEFRAMES
from app.market import FOUR_HOURS_MS, _closed
from app.models import Candle


def test_five_minute_fifteen_minute_one_hour_and_four_hour_timeframes_are_aggregated():
    assert TIMEFRAMES == (("5m", 5), ("15m", 15), ("1h", 60), ("4h", 240))


def test_aggregate_four_hour_candle_from_240_minutes():
    minutes = [
        Candle(
            timestamp=index * 60_000,
            open=100 + index,
            high=101 + index,
            low=99 + index,
            close=100.5 + index,
            volume=2,
        )
        for index in range(240)
    ]

    candle = aggregate_candles(minutes)

    assert candle.timestamp == minutes[0].timestamp
    assert candle.open == minutes[0].open
    assert candle.high == minutes[-1].high
    assert candle.low == minutes[0].low
    assert candle.close == minutes[-1].close
    assert candle.volume == 480


def test_history_filters_closed_four_hour_candles_from_start(monkeypatch):
    monkeypatch.setattr("app.market._now_ms", lambda: 12 * FOUR_HOURS_MS)
    history = [
        Candle(timestamp, 100, 110, 90, 105, 1)
        for timestamp in (0, 4 * FOUR_HOURS_MS, 8 * FOUR_HOURS_MS, 12 * FOUR_HOURS_MS)
    ]

    closed = _closed(history, FOUR_HOURS_MS, start_ms=3 * FOUR_HOURS_MS)

    assert [candle.timestamp for candle in closed] == [
        4 * FOUR_HOURS_MS,
        8 * FOUR_HOURS_MS,
    ]


MINUTE_MS = 60_000


def minute(index: int) -> Candle:
    return Candle(index * MINUTE_MS, 100 + index, 101 + index, 99 + index, 100.5 + index, 1)


def feed(aggregator: CandleAggregator, indices) -> list[Candle]:
    return [closed for index in indices if (closed := aggregator.add(minute(index))) is not None]


def test_hour_closes_on_its_last_minute():
    aggregator = CandleAggregator(60, max_missing=5)

    assert feed(aggregator, range(59)) == []
    hour = aggregator.add(minute(59))

    assert hour == Candle(0, 100, 160, 99, 159.5, 60)


def test_missing_minute_no_longer_drops_the_hour():
    aggregator = CandleAggregator(60, max_missing=5)

    hours = feed(aggregator, [index for index in range(60) if index != 30])

    assert [(hour.timestamp, hour.volume) for hour in hours] == [(0, 59)]


def test_missing_last_minute_closes_hour_when_next_hour_starts():
    aggregator = CandleAggregator(60, max_missing=5)

    hours = feed(aggregator, [*range(59), 60])

    assert [(hour.timestamp, hour.close) for hour in hours] == [(0, 158.5)]


def test_missing_first_minute_keeps_the_hour_timestamp():
    aggregator = CandleAggregator(60, max_missing=5)

    hours = feed(aggregator, range(1, 60))

    assert [(hour.timestamp, hour.open) for hour in hours] == [(0, 101)]


def test_partial_hour_at_startup_is_discarded():
    aggregator = CandleAggregator(60, max_missing=5)

    hours = feed(aggregator, range(45, 120))

    assert [hour.timestamp for hour in hours] == [60 * MINUTE_MS]


def test_repeated_minutes_are_ignored():
    aggregator = CandleAggregator(60, max_missing=5)

    hours = feed(aggregator, [*range(11), *range(10, 60)])

    assert [(hour.timestamp, hour.volume) for hour in hours] == [(0, 60)]
