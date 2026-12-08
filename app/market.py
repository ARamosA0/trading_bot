import asyncio
import json
import logging
from collections.abc import AsyncIterator

import aiohttp

from .models import Candle
from .timeframes import INTERVALS_MS

LOGGER = logging.getLogger(__name__)
ONE_HOUR_MS = INTERVALS_MS["1h"]
FOUR_HOURS_MS = INTERVALS_MS["4h"]
# Binance uses the bot's names; Bitget rejects "15m"/"5m" and wants "15min"/"5min".
BITGET_GRANULARITIES = {"15m": "15min", "5m": "5min"}
BITGET_PING_SECONDS = 25
# Failures of the exchange connection or of its payloads; callers degrade instead of crashing.
NETWORK_ERRORS = (aiohttp.ClientError, asyncio.TimeoutError, json.JSONDecodeError, KeyError, ValueError)


class MarketStream:
    def __init__(self, provider: str, symbol: str):
        self.provider = provider
        self.symbol = symbol.upper()

    async def candles(self) -> AsyncIterator[Candle]:
        delay = 1
        while True:
            try:
                source = self._bitget() if self.provider == "bitget" else self._binance()
                async for candle in source:
                    delay = 1
                    yield candle
                LOGGER.warning("WebSocket %s cerrado por el servidor; reconectando", self.provider)
            except NETWORK_ERRORS as exc:
                LOGGER.warning("WebSocket %s desconectado: %s", self.provider, exc)
                if self.provider == "bitget":
                    LOGGER.warning("Bitget no disponible; cambiando al WebSocket público de Binance")
                    self.provider = "binance"
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)

    async def four_hour_history(self, start_ms: int) -> list[Candle]:
        """Load closed 4h candles from start_ms through the latest closed candle."""
        return await self.history(start_ms, "4h")

    async def history(self, start_ms: int, timeframe: str) -> list[Candle]:
        """Load closed `timeframe` candles ("5m", "15m", "1h" or "4h") from start_ms through the latest closed one."""
        if timeframe not in INTERVALS_MS:
            # Outside the try: a caller bug must not look like a Bitget outage.
            raise ValueError(f"timeframe no soportado: {timeframe}")
        try:
            if self.provider == "bitget":
                return await self._bitget_history(start_ms, timeframe)
            return await self._binance_history(start_ms, timeframe)
        except NETWORK_ERRORS as exc:
            if self.provider != "bitget":
                raise
            LOGGER.warning("No se pudo cargar histórico de Bitget: %s. Usando Binance.", exc)
            self.provider = "binance"
            return await self._binance_history(start_ms, timeframe)

    async def _bitget_history(self, start_ms: int, timeframe: str) -> list[Candle]:
        interval_ms = INTERVALS_MS[timeframe]
        granularity = BITGET_GRANULARITIES.get(timeframe, timeframe)
        # /candles silently returns no rows past ~8 months, so use history-candles:
        # it returns the latest `limit` (max 200) candles already closed at endTime.
        # Page backwards from now; the next page ends where this one starts.
        url = "https://api.bitget.com/api/v2/spot/market/history-candles"
        candles: list[Candle] = []
        end = _now_ms()
        async with aiohttp.ClientSession() as session:
            while end > start_ms:
                params = {"symbol": self.symbol, "granularity": granularity, "endTime": str(end), "limit": "200"}
                async with session.get(url, params=params) as response:
                    response.raise_for_status()
                    payload = await response.json()
                rows = payload.get("data", [])
                if not rows:
                    break
                page = [_candle_from_row(row) for row in rows]
                candles.extend(page)
                oldest = min(item.timestamp for item in page)
                if oldest >= end:
                    break
                end = oldest
        return _closed(candles, interval_ms, start_ms)

    async def _binance_history(self, start_ms: int, interval: str) -> list[Candle]:
        interval_ms = INTERVALS_MS[interval]
        url = "https://api.binance.com/api/v3/klines"
        candles: list[Candle] = []
        cursor = max(0, start_ms - interval_ms)
        async with aiohttp.ClientSession() as session:
            while cursor < _now_ms():
                params = {"symbol": self.symbol, "interval": interval, "startTime": cursor, "limit": 1000}
                async with session.get(url, params=params) as response:
                    response.raise_for_status()
                    rows = await response.json()
                if not rows:
                    break
                page = [_candle_from_row(row) for row in rows]
                candles.extend(page)
                newest = max(item.timestamp for item in page)
                if newest <= cursor:
                    break
                cursor = newest + interval_ms
        return _closed(candles, interval_ms, start_ms)

    async def _bitget(self) -> AsyncIterator[Candle]:
        url = "wss://ws.bitget.com/v2/ws/public"
        request = {"op": "subscribe", "args": [{"instType": "SPOT", "channel": "candle1m", "instId": self.symbol}]}
        current: Candle | None = None
        async with aiohttp.ClientSession() as session:
            async with session.ws_connect(url, heartbeat=20) as ws:
                await ws.send_json(request)
                keepalive = asyncio.create_task(_send_pings(ws, BITGET_PING_SECONDS))
                try:
                    async for message in ws:
                        if message.type == aiohttp.WSMsgType.TEXT:
                            if message.data == "ping":
                                await ws.send_str("pong")
                                continue
                            if message.data == "pong":
                                continue
                            payload = json.loads(message.data)
                            for row in payload.get("data", []):
                                update = Candle(int(row[0]), float(row[1]), float(row[2]), float(row[3]), float(row[4]), float(row[5]))
                                if current is None:
                                    current = update
                                elif update.timestamp > current.timestamp:
                                    yield current
                                    current = update
                                elif update.timestamp == current.timestamp:
                                    current = update
                        elif message.type in {aiohttp.WSMsgType.ERROR, aiohttp.WSMsgType.CLOSED}:
                            raise aiohttp.ClientError("Bitget cerró el WebSocket")
                finally:
                    keepalive.cancel()

    async def _binance(self) -> AsyncIterator[Candle]:
        url = f"wss://stream.binance.com:9443/ws/{self.symbol.lower()}@kline_1m"
        async with aiohttp.ClientSession() as session:
            async with session.ws_connect(url, heartbeat=20) as ws:
                async for message in ws:
                    if message.type == aiohttp.WSMsgType.TEXT:
                        data = json.loads(message.data)["k"]
                        if data["x"]:  # solo vela cerrada
                            yield Candle(int(data["t"]), float(data["o"]), float(data["h"]), float(data["l"]), float(data["c"]), float(data["v"]))
                    elif message.type in {aiohttp.WSMsgType.ERROR, aiohttp.WSMsgType.CLOSED}:
                        raise aiohttp.ClientError("Binance cerró el WebSocket")


async def _send_pings(ws: aiohttp.ClientWebSocketResponse, interval: float) -> None:
    """Bitget drops the socket after ~2 minutes without a text "ping"; protocol pings don't count."""
    while not ws.closed:
        await asyncio.sleep(interval)
        if ws.closed:
            return
        try:
            await ws.send_str("ping")
        except (aiohttp.ClientError, ConnectionResetError):
            return


def _now_ms() -> int:
    import time

    return int(time.time() * 1000)


def _candle_from_row(row: list) -> Candle:
    return Candle(int(row[0]), float(row[1]), float(row[2]), float(row[3]), float(row[4]), float(row[5]))


def _closed(candles: list[Candle], interval_ms: int, start_ms: int = 0) -> list[Candle]:
    now = _now_ms()
    unique = {
        candle.timestamp: candle
        for candle in candles
        if candle.timestamp >= start_ms and candle.timestamp + interval_ms <= now
    }
    return [unique[timestamp] for timestamp in sorted(unique)]
