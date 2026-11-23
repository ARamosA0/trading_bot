from ..models import Candle


def atr_series(candles: list[Candle], period: int = 14) -> list[float | None]:
    """Wilder ATR for every candle, matching TradingView's ta.atr.

    The first true range uses ``high - low``, as Pine Script does when the
    previous close is not available. The first ATR is at index ``period - 1``.
    """
    values: list[float | None] = [None] * len(candles)
    if period < 1 or len(candles) < period:
        return values

    true_ranges: list[float] = []
    for index, candle in enumerate(candles):
        if index == 0:
            true_ranges.append(candle.high - candle.low)
            continue
        previous_close = candles[index - 1].close
        true_ranges.append(
            max(
                candle.high - candle.low,
                abs(candle.high - previous_close),
                abs(candle.low - previous_close),
            )
        )

    average = sum(true_ranges[:period]) / period
    values[period - 1] = average
    for index in range(period, len(candles)):
        average = ((average * (period - 1)) + true_ranges[index]) / period
        values[index] = average
    return values
