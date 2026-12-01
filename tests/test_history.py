import asyncio

import aiohttp

from app.main import extend_history
from app.models import Candle

ONE_HOUR_MS = 60 * 60 * 1000
FIFTEEN_MINUTES_MS = 15 * 60 * 1000


def hour(index: int, close: float = 100.0) -> Candle:
    return Candle(index * ONE_HOUR_MS, 100.0, 101.0, 99.0, close, 10.0)


class FakeHistoryRest:
    """Stands in for MarketStream.history(start_ms, timeframe): closed REST candles from start_ms."""

    def __init__(self, available: list[Candle], error: Exception | None = None):
        self.available = available
        self.error = error
        self.calls: list[int] = []

    async def __call__(self, start_ms: int) -> list[Candle]:
        self.calls.append(start_ms)
        if self.error is not None:
            raise self.error
        return [candle for candle in self.available if candle.timestamp >= start_ms]


def quarter(index: int) -> Candle:
    return Candle(index * FIFTEEN_MINUTES_MS, 100.0, 101.0, 99.0, 100.0, 10.0)


def extend(
    history: list[Candle],
    live: Candle,
    rest: FakeHistoryRest,
    window: int = 240,
    interval_ms: int = ONE_HOUR_MS,
) -> list[Candle]:
    return asyncio.run(extend_history(history, live, window, interval_ms, rest))


def test_consecutive_hour_is_appended_without_calling_rest():
    rest = FakeHistoryRest([])

    result = extend([hour(index) for index in range(240)], hour(240), rest)

    assert rest.calls == []
    assert len(result) == 240
    assert (result[0].timestamp, result[-1].timestamp) == (1 * ONE_HOUR_MS, 240 * ONE_HOUR_MS)


def test_startup_loads_the_window_before_the_first_live_hour():
    rest = FakeHistoryRest([hour(index) for index in range(1_000)])
    live = hour(1_000, close=555.0)

    result = extend([], live, rest)

    assert rest.calls == [761 * ONE_HOUR_MS]
    assert len(result) == 240
    assert result[0].timestamp == 761 * ONE_HOUR_MS
    assert result[-1] == live


def test_lost_hour_reloads_history_so_it_is_continuous():
    rest = FakeHistoryRest([hour(index) for index in range(601)])
    history = [hour(index) for index in range(500, 600)]  # hour 600 was lost

    result = extend(history, hour(601), rest)

    assert len(result) == 240
    assert result[-1].timestamp == 601 * ONE_HOUR_MS
    assert all(b.timestamp - a.timestamp == ONE_HOUR_MS for a, b in zip(result, result[1:]))


def test_live_hour_already_returned_by_rest_is_not_duplicated():
    rest = FakeHistoryRest([hour(index, close=1.0) for index in range(1_001)])
    live = hour(1_000, close=555.0)

    result = extend([], live, rest)

    assert [candle.timestamp for candle in result].count(1_000 * ONE_HOUR_MS) == 1
    assert result[-1].close == 555.0


def test_rest_failure_still_appends_the_live_hour():
    rest = FakeHistoryRest([], error=aiohttp.ClientError("Bitget down"))
    history = [hour(index) for index in range(10)]

    result = extend(history, hour(20), rest)

    assert result == [*history, hour(20)]


def test_consecutive_fifteen_minute_candle_is_appended_without_calling_rest():
    rest = FakeHistoryRest([])

    result = extend([quarter(index) for index in range(240)], quarter(240), rest, interval_ms=FIFTEEN_MINUTES_MS)

    assert rest.calls == []
    assert result[-1] == quarter(240)


def test_fifteen_minute_startup_loads_its_own_window():
    rest = FakeHistoryRest([quarter(index) for index in range(1_000)])

    result = extend([], quarter(1_000), rest, interval_ms=FIFTEEN_MINUTES_MS)

    assert rest.calls == [761 * FIFTEEN_MINUTES_MS]
    assert len(result) == 240
    assert all(b.timestamp - a.timestamp == FIFTEEN_MINUTES_MS for a, b in zip(result, result[1:]))
