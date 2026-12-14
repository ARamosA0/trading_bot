import asyncio
import json

import aiohttp
import pytest

from app import market
from app.market import FOUR_HOURS_MS, MarketStream

ONE_HOUR_MS = 60 * 60 * 1000
FIFTEEN_MINUTES_MS = 15 * 60 * 1000
FIVE_MINUTES_MS = 5 * 60 * 1000
# Each exchange names the minute intervals its own way (checked on both APIs, 2026-12-01 and 2026-12-03):
# Bitget rejects "15m"/"5m" with 400171 and Binance rejects "15min"/"5min" with -1120.
BITGET_GRANULARITIES = {"5min": FIVE_MINUTES_MS, "15min": FIFTEEN_MINUTES_MS, "1h": ONE_HOUR_MS, "4h": FOUR_HOURS_MS}
BINANCE_INTERVALS = {"5m": FIVE_MINUTES_MS, "15m": FIFTEEN_MINUTES_MS, "1h": ONE_HOUR_MS, "4h": FOUR_HOURS_MS}
NOW_MS = 2_000 * FOUR_HOURS_MS


class FakeResponse:
    def __init__(self, status: int, payload):
        self.status = status
        self.payload = payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        return False

    def raise_for_status(self) -> None:
        if self.status >= 400:
            raise aiohttp.ClientError(f"{self.status}: {self.payload}")

    async def json(self):
        return self.payload


class FakeBitgetRest:
    """Bitget v2 spot history-candles as observed on the real API (2026-11-26).

    Only granularities such as "15min", "1h" or "4h" are valid, endTime is
    required, limit is at most 200, and each request returns the latest
    `limit` candles already closed at endTime (open + interval <= endTime),
    oldest first.

    /candles is not modelled: past ~8 months it silently returns no rows,
    which is why the bot must not use it for long /define ranges.
    """

    def __init__(self, timestamps: list[int]):
        self.timestamps = timestamps

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        return False

    def get(self, url: str, params: dict) -> FakeResponse:
        if "bitget" not in url:
            return FakeResponse(200, [])
        if not url.endswith("/api/v2/spot/market/history-candles"):
            return FakeResponse(404, {"msg": "endpoint not modelled"})
        interval_ms = BITGET_GRANULARITIES.get(params["granularity"])
        if interval_ms is None or "endTime" not in params:
            return FakeResponse(400, {"code": "400171", "msg": "Parameter verification failed"})
        if int(params["limit"]) > 200:
            return FakeResponse(400, {"code": "40020", "msg": "Parameter limit error"})
        end = int(params["endTime"])
        rows = [
            [str(timestamp), "100", "110", "90", "105", "3", "315", "315"]
            for timestamp in self.timestamps
            if timestamp + interval_ms <= end
        ][-int(params["limit"]):]
        return FakeResponse(200, {"code": "00000", "msg": "success", "data": rows})


def load_history(monkeypatch, timestamps: list[int], start_ms: int):
    monkeypatch.setattr(market, "_now_ms", lambda: NOW_MS)
    monkeypatch.setattr(market.aiohttp, "ClientSession", lambda: FakeBitgetRest(timestamps))
    stream = MarketStream("bitget", "BTCUSDT")
    return stream, asyncio.run(stream.four_hour_history(start_ms))


def test_four_hour_history_loads_from_bitget(monkeypatch):
    timestamps = [index * FOUR_HOURS_MS for index in range(1_990, 2_000)]

    stream, candles = load_history(monkeypatch, timestamps, start_ms=1_990 * FOUR_HOURS_MS)

    assert stream.provider == "bitget"
    assert [candle.timestamp for candle in candles] == timestamps


def test_four_hour_history_pages_back_past_1000_candles(monkeypatch):
    timestamps = [index * FOUR_HOURS_MS for index in range(2_000)]

    _, candles = load_history(monkeypatch, timestamps, start_ms=500 * FOUR_HOURS_MS)

    assert len(candles) == 1_500
    assert candles[0].timestamp == 500 * FOUR_HOURS_MS
    assert candles[-1].timestamp == 1_999 * FOUR_HOURS_MS



def test_one_hour_history_includes_latest_closed_hour(monkeypatch):
    timestamps = [index * ONE_HOUR_MS for index in range(7_000, 8_000)]
    monkeypatch.setattr(market, "_now_ms", lambda: NOW_MS)
    monkeypatch.setattr(market.aiohttp, "ClientSession", lambda: FakeBitgetRest(timestamps))
    stream = MarketStream("bitget", "BTCUSDT")

    candles = asyncio.run(stream.history(NOW_MS - 240 * ONE_HOUR_MS, "1h"))

    assert stream.provider == "bitget"
    assert len(candles) == 240
    assert candles[0].timestamp == NOW_MS - 240 * ONE_HOUR_MS
    assert candles[-1].timestamp == NOW_MS - ONE_HOUR_MS


class FakeBinanceRest:
    """Binance /api/v3/klines as observed on the real API (2026-11-26).

    Returns candles opening at or after startTime, oldest first, at most
    `limit` (max 1000), and includes the candle that is still in progress.
    """

    def __init__(self, timestamps: list[int]):
        self.timestamps = timestamps

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        return False

    def get(self, url: str, params: dict) -> FakeResponse:
        if not url.endswith("api.binance.com/api/v3/klines"):
            return FakeResponse(404, {"msg": "endpoint not modelled"})
        interval_ms = BINANCE_INTERVALS.get(params["interval"])
        if interval_ms is None or int(params["limit"]) > 1000:
            return FakeResponse(400, {"code": -1100, "msg": "Illegal characters found in parameter"})
        start = int(params["startTime"])
        rows = [
            [timestamp, "100", "110", "90", "105", "3", timestamp + interval_ms - 1, "315", 10, "1", "105", "0"]
            for timestamp in self.timestamps
            if timestamp >= start
        ][: int(params["limit"])]
        return FakeResponse(200, rows)


def test_binance_one_hour_history_pages_without_gaps(monkeypatch):
    # Hour 8_000 opens at NOW_MS: it is still in progress and must be left out.
    timestamps = [index * ONE_HOUR_MS for index in range(6_000, 8_001)]
    monkeypatch.setattr(market, "_now_ms", lambda: NOW_MS)
    monkeypatch.setattr(market.aiohttp, "ClientSession", lambda: FakeBinanceRest(timestamps))
    stream = MarketStream("binance", "BTCUSDT")

    candles = asyncio.run(stream.history(NOW_MS - 1_500 * ONE_HOUR_MS, "1h"))

    assert len(candles) == 1_500
    assert candles[0].timestamp == NOW_MS - 1_500 * ONE_HOUR_MS
    assert candles[-1].timestamp == NOW_MS - ONE_HOUR_MS

def test_bitget_fifteen_minute_history_uses_bitget_granularity_name(monkeypatch):
    timestamps = [index * FIFTEEN_MINUTES_MS for index in range(31_000, 32_000)]
    monkeypatch.setattr(market, "_now_ms", lambda: NOW_MS)
    monkeypatch.setattr(market.aiohttp, "ClientSession", lambda: FakeBitgetRest(timestamps))
    stream = MarketStream("bitget", "BTCUSDT")

    candles = asyncio.run(stream.history(NOW_MS - 240 * FIFTEEN_MINUTES_MS, "15m"))

    assert stream.provider == "bitget"
    assert len(candles) == 240
    assert candles[-1].timestamp == NOW_MS - FIFTEEN_MINUTES_MS


def test_binance_fifteen_minute_history_uses_binance_interval_name(monkeypatch):
    # The candle opening at NOW_MS is still in progress and must be left out.
    timestamps = [index * FIFTEEN_MINUTES_MS for index in range(31_000, 32_001)]
    monkeypatch.setattr(market, "_now_ms", lambda: NOW_MS)
    monkeypatch.setattr(market.aiohttp, "ClientSession", lambda: FakeBinanceRest(timestamps))
    stream = MarketStream("binance", "BTCUSDT")

    candles = asyncio.run(stream.history(NOW_MS - 240 * FIFTEEN_MINUTES_MS, "15m"))

    assert len(candles) == 240
    assert candles[-1].timestamp == NOW_MS - FIFTEEN_MINUTES_MS


def test_bitget_five_minute_history_uses_bitget_granularity_name(monkeypatch):
    timestamps = [index * FIVE_MINUTES_MS for index in range(95_000, 96_000)]
    monkeypatch.setattr(market, "_now_ms", lambda: NOW_MS)
    monkeypatch.setattr(market.aiohttp, "ClientSession", lambda: FakeBitgetRest(timestamps))
    stream = MarketStream("bitget", "BTCUSDT")

    candles = asyncio.run(stream.history(NOW_MS - 240 * FIVE_MINUTES_MS, "5m"))

    assert stream.provider == "bitget"
    assert len(candles) == 240
    assert candles[-1].timestamp == NOW_MS - FIVE_MINUTES_MS


def test_binance_five_minute_history_uses_binance_interval_name(monkeypatch):
    # The candle opening at NOW_MS is still in progress and must be left out.
    timestamps = [index * FIVE_MINUTES_MS for index in range(95_000, 96_001)]
    monkeypatch.setattr(market, "_now_ms", lambda: NOW_MS)
    monkeypatch.setattr(market.aiohttp, "ClientSession", lambda: FakeBinanceRest(timestamps))
    stream = MarketStream("binance", "BTCUSDT")

    candles = asyncio.run(stream.history(NOW_MS - 240 * FIVE_MINUTES_MS, "5m"))

    assert len(candles) == 240
    assert candles[-1].timestamp == NOW_MS - FIVE_MINUTES_MS


class FakeMessage:
    def __init__(self, data: str):
        self.type = aiohttp.WSMsgType.TEXT
        self.data = data


class FakeWebSocket:
    """Delivers Bitget candle1m updates with a pause between frames, then closes."""

    def __init__(self, frames: list[str], gap: float):
        self.frames = frames
        self.gap = gap
        self.sent: list = []
        self.closed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        self.closed = True
        return False

    async def send_json(self, data) -> None:
        self.sent.append(data)

    async def send_str(self, data: str) -> None:
        self.sent.append(data)

    def __aiter__(self):
        return self._receive()

    async def _receive(self):
        for frame in self.frames:
            await asyncio.sleep(self.gap)
            yield FakeMessage(frame)
        self.closed = True


class FakeWsSession:
    def __init__(self, ws: FakeWebSocket):
        self.ws = ws

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        return False

    def ws_connect(self, url: str, heartbeat: float | None = None) -> FakeWebSocket:
        return self.ws


def test_bitget_stream_sends_text_ping_to_keep_socket_open(monkeypatch):
    frames = [
        json.dumps({"action": "update", "data": [[str(index * 60_000), "1", "2", "0.5", "1.5", "3", "4.5", "4.5"]]})
        for index in range(4)
    ]
    ws = FakeWebSocket(frames, gap=0.03)
    monkeypatch.setattr(market.aiohttp, "ClientSession", lambda: FakeWsSession(ws))
    monkeypatch.setattr(market, "BITGET_PING_SECONDS", 0.01)

    async def consume():
        return [candle async for candle in MarketStream("bitget", "BTCUSDT")._bitget()]

    candles = asyncio.run(consume())

    assert "ping" in ws.sent
    assert [candle.timestamp for candle in candles] == [0, 60_000, 120_000]


def test_bitget_disconnect_reconnects_to_bitget_instead_of_switching_exchange(monkeypatch):
    calls = []

    async def flaky_bitget(self):
        calls.append("bitget")
        if len(calls) == 1:
            raise aiohttp.ClientError("Bitget cerró el WebSocket")
        yield market.Candle(0, 1.0, 2.0, 0.5, 1.5, 3.0)

    async def binance(self):
        raise AssertionError("no debe usar Binance")
        yield  # pragma: no cover

    async def no_sleep(delay):
        return None

    monkeypatch.setattr(MarketStream, "_bitget", flaky_bitget)
    monkeypatch.setattr(MarketStream, "_binance", binance)
    monkeypatch.setattr(market.asyncio, "sleep", no_sleep)
    stream = MarketStream("bitget", "BTCUSDT")

    async def first_candle():
        candles = stream.candles()
        candle = await anext(candles)
        await candles.aclose()
        return candle

    candle = asyncio.run(first_candle())

    assert candle.timestamp == 0
    assert calls == ["bitget", "bitget"]
    assert stream.provider == "bitget"


class FailingSession:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        return False

    def get(self, url: str, params: dict) -> FakeResponse:
        assert "bitget" in url, "no debe pedir histórico a Binance"
        return FakeResponse(503, {"msg": "service unavailable"})


def test_bitget_history_failure_is_reported_without_switching_exchange(monkeypatch):
    monkeypatch.setattr(market, "_now_ms", lambda: NOW_MS)
    monkeypatch.setattr(market.aiohttp, "ClientSession", FailingSession)
    stream = MarketStream("bitget", "BTCUSDT")

    with pytest.raises(aiohttp.ClientError):
        asyncio.run(stream.history(NOW_MS - 10 * ONE_HOUR_MS, "1h"))

    assert stream.provider == "bitget"
