def _rsi_value(avg_gain: float, avg_loss: float) -> float | None:
    """TradingView returns na when both averages are zero (a flat series)."""
    if avg_loss == 0:
        return None if avg_gain == 0 else 100.0
    if avg_gain == 0:
        return 0.0
    return 100.0 - (100.0 / (1.0 + avg_gain / avg_loss))


def rsi_series(closes: list[float], period: int = 14) -> list[float | None]:
    """Wilder RSI for every close, matching TradingView's ta.rsi.

    The first value is available at index ``period`` (it needs ``period``
    changes), and the previous values are ``None`` (na in Pine Script).
    """
    values: list[float | None] = [None] * len(closes)
    if period < 1 or len(closes) <= period:
        return values

    avg_gain = 0.0
    avg_loss = 0.0
    for index in range(1, period + 1):
        change = closes[index] - closes[index - 1]
        avg_gain += max(change, 0.0)
        avg_loss += max(-change, 0.0)
    avg_gain /= period
    avg_loss /= period
    values[period] = _rsi_value(avg_gain, avg_loss)

    for index in range(period + 1, len(closes)):
        change = closes[index] - closes[index - 1]
        gain = max(change, 0.0)
        loss = max(-change, 0.0)
        avg_gain = ((avg_gain * (period - 1)) + gain) / period
        avg_loss = ((avg_loss * (period - 1)) + loss) / period
        values[index] = _rsi_value(avg_gain, avg_loss)
    return values


def rsi(closes: list[float], period: int = 14) -> float | None:
    """Latest RSI value, matching TradingView's ta.rsi."""
    values = rsi_series(closes, period)
    return values[-1] if values else None
