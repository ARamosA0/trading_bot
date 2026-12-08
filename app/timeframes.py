"""Candle intervals used by the bot and the ones the alert strategy can run on."""

MINUTE_MS = 60 * 1000
INTERVALS_MS = {"5m": 5 * MINUTE_MS, "15m": 15 * MINUTE_MS, "1h": 60 * MINUTE_MS, "4h": 240 * MINUTE_MS}
STRATEGY_TIMEFRAMES = ("1h", "15m", "5m")
_SPELLINGS = {
    "1h": "1h",
    "15m": "15m", "15min": "15m", "15": "15m",
    "5m": "5m", "5min": "5m", "5": "5m",
}


def parse_strategy_timeframe(value: str) -> str:
    """Normalise the timeframe chosen in .env or Telegram to "1h", "15m" or "5m"."""
    timeframe = _SPELLINGS.get(value.strip().lower())
    if timeframe is None:
        raise ValueError(f"Temporalidad no válida: {value!r}. Usa 1h, 15m o 5m.")
    return timeframe
