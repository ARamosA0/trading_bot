import logging
from dataclasses import replace

from .models import Candle

LOGGER = logging.getLogger(__name__)
ONE_MINUTE_MS = 60_000


def aggregate_candles(candles: list[Candle]) -> Candle:
    if not candles:
        raise ValueError("Se necesita al menos una vela para agregar")
    return Candle(
        timestamp=candles[0].timestamp,
        open=candles[0].open,
        high=max(candle.high for candle in candles),
        low=min(candle.low for candle in candles),
        close=candles[-1].close,
        volume=sum(candle.volume for candle in candles),
    )


class CandleAggregator:
    """Build closed candles of `minutes` from a stream of closed 1m candles.

    A bucket closes on its last minute, or when a later minute arrives if that
    one was lost, so a reconnection no longer drops the whole bucket. Buckets
    missing more than `max_missing` minutes (like the partial one at startup)
    are discarded, and repeated or out-of-order minutes are ignored.
    """

    def __init__(self, minutes: int, max_missing: int):
        if not 0 <= max_missing < minutes - 1:
            raise ValueError("max_missing debe estar entre 0 y minutes - 2")
        self.minutes = minutes
        self.max_missing = max_missing
        self._bucket: int | None = None
        self._candles: list[Candle] = []
        self._last_timestamp: int | None = None

    def add(self, candle: Candle) -> Candle | None:
        if self._last_timestamp is not None and candle.timestamp <= self._last_timestamp:
            return None
        self._last_timestamp = candle.timestamp
        minute = candle.timestamp // ONE_MINUTE_MS
        bucket = minute // self.minutes
        closed = None
        if bucket != self._bucket:
            closed = self._flush()
            self._bucket = bucket
        self._candles.append(candle)
        if minute % self.minutes == self.minutes - 1:
            # max_missing < minutes - 1 means a one-minute bucket is never
            # valid, so at most one of the two flushes returns a candle.
            return self._flush() or closed
        return closed

    def _flush(self) -> Candle | None:
        candles, self._candles = self._candles, []
        if not candles or self._bucket is None:
            return None
        missing = self.minutes - len(candles)
        if missing > self.max_missing:
            LOGGER.warning(
                "Vela de %s min descartada: solo %s/%s minutos recibidos",
                self.minutes, len(candles), self.minutes,
            )
            return None
        if missing:
            LOGGER.warning("Vela de %s min cerrada con %s minutos faltantes", self.minutes, missing)
        return replace(aggregate_candles(candles), timestamp=self._bucket * self.minutes * ONE_MINUTE_MS)
