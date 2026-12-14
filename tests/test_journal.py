import logging

import pytest

from app.journal import CROSS_LOGGER, STATUS_LOGGER, log_closed_candle
from app.models import Candle, Profile, Signal
from app.strategy import ONE_HOUR_MS, HvnTouch, StrategyState, StrategyUpdate

FIFTEEN_MINUTES_MS = 15 * 60 * 1000
FIVE_MINUTES_MS = 5 * 60 * 1000
PROFILE = Profile(poc=100.0, vah=105.0, val=95.0, hvns=(99.0, 101.0), row_size=0.5)


def rising(count: int = 30) -> list[Candle]:
    """Closes always above their EMA: no cross."""
    return [Candle(index * ONE_HOUR_MS, 100.0, 101.0, 99.0, 100.0 + index, 10.0) for index in range(count)]


def crossing_up(interval_ms: int = ONE_HOUR_MS) -> list[Candle]:
    """Flat, a dip below the EMA, then a close back above it on the last candle."""
    closes = [100.0] * 20 + [98.0] * 3 + [102.0]
    return [Candle(index * interval_ms, close, close + 1, close - 1, close, 10.0) for index, close in enumerate(closes)]


def lines(caplog, logger_name: str) -> list[str]:
    return [record.getMessage() for record in caplog.records if record.name == logger_name]


def test_closed_hour_writes_status_with_indicators_and_profile(caplog):
    caplog.set_level(logging.INFO)
    candles = rising()

    log_closed_candle(candles, StrategyState(period=14, ema_period=15), "bitget", PROFILE, None)

    [status] = lines(caplog, STATUS_LOGGER)
    closed_at = "1970-01-02 06:00 UTC"  # hour 29 opens at 05:00 and closes at 06:00
    assert status.startswith(f"vela 1h | cierre {closed_at}")
    assert "proveedor bitget" in status
    assert "precio 129.00" in status
    assert "RSI(14) 100.00" in status
    assert "EMA(15) " in status
    assert "POC 100.00" in status and "VAL 95.00" in status and "VAH 105.00" in status
    assert "HVN 99.00, 101.00" in status


def test_status_says_when_profile_is_missing(caplog):
    caplog.set_level(logging.INFO)

    log_closed_candle(rising(), StrategyState(), "binance", None, None)

    [status] = lines(caplog, STATUS_LOGGER)
    assert "sin Volume Profile" in status


def test_hour_without_ema_cross_writes_nothing_to_cross_log(caplog):
    caplog.set_level(logging.INFO)

    log_closed_candle(rising(), StrategyState(ema_period=15), "bitget", PROFILE, None)

    assert lines(caplog, CROSS_LOGGER) == []


def test_ema_cross_without_signal_says_why(caplog, monkeypatch):
    caplog.set_level(logging.INFO)
    candles = crossing_up()
    # A touch from below (looking for a sell) on the candle before the bullish cross.
    monkeypatch.setattr(
        "app.strategy.detect_hvn_touch",
        lambda candles, *args, **kwargs: [HvnTouch("bajista", 101.0, "toque de prueba")] if len(candles) == 23 else [],
    )
    monkeypatch.setattr("app.strategy.rsi_divergence", lambda *args, **kwargs: None)
    strategy = StrategyState(period=14, ema_period=3)
    strategy.update(candles[:-1], PROFILE)
    update = strategy.update(candles, PROFILE)

    log_closed_candle(candles, strategy, "bitget", PROFILE, update)

    [status] = lines(caplog, STATUS_LOGGER)
    [cross] = lines(caplog, CROSS_LOGGER)
    assert "toques HVN activos: VENTA en HVN 101.00 hace 1 velas" in status
    assert cross.startswith("cruce alcista EMA(3)")
    assert "precio 102.00" in cross
    assert "sin señal: ningún toque de HVN activo busca COMPRA" in cross


def test_status_without_touches_says_so(caplog):
    caplog.set_level(logging.INFO)

    log_closed_candle(rising(), StrategyState(), "bitget", PROFILE, None)

    [status] = lines(caplog, STATUS_LOGGER)
    assert status.endswith("toques HVN activos: ninguno")


def test_ema_cross_that_confirms_signal_names_it(caplog):
    caplog.set_level(logging.INFO)
    candles = crossing_up()
    close = candles[-1].timestamp + ONE_HOUR_MS
    signal = Signal("COMPRA", "1h", 102.0, 60.0, PROFILE, "motivo", close, 100.0, 99.5, 97.5, 102.9, 2.01, 1.7, close)

    log_closed_candle(candles, StrategyState(ema_period=3), "bitget", PROFILE, StrategyUpdate(signal=signal))

    [cross] = lines(caplog, CROSS_LOGGER)
    assert "señal COMPRA: entrada 99.50 | SL 97.50 | TP 102.90 | riesgo 2.01%" in cross


def test_ema_cross_without_profile_says_why_there_is_no_signal(caplog):
    caplog.set_level(logging.INFO)

    log_closed_candle(crossing_up(), StrategyState(ema_period=3), "bitget", None, None)

    [cross] = lines(caplog, CROSS_LOGGER)
    assert "sin señal: no hay Volume Profile" in cross


@pytest.mark.parametrize(
    ("timeframe", "interval_ms", "closed_at"),
    # Candle 23 opens at 05:45 (15m) or 01:55 (5m) and closes one interval later.
    [("15m", FIFTEEN_MINUTES_MS, "06:00"), ("5m", FIVE_MINUTES_MS, "02:00")],
)
def test_short_timeframe_lines_name_their_timeframe(caplog, timeframe, interval_ms, closed_at):
    caplog.set_level(logging.INFO)
    candles = crossing_up(interval_ms)

    log_closed_candle(candles, StrategyState(period=14, ema_period=3, timeframe=timeframe), "bitget", PROFILE, None)

    [status] = lines(caplog, STATUS_LOGGER)
    [cross] = lines(caplog, CROSS_LOGGER)
    assert status.startswith(f"vela {timeframe} | cierre 1970-01-01 {closed_at} UTC")
    assert f"velas {timeframe} 24" in status
    assert cross.startswith(f"cruce alcista EMA(3) {timeframe} | cierre 1970-01-01 {closed_at} UTC")
