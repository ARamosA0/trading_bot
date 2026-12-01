"""Dedicated logs: one status line per closed strategy candle and one line per EMA cross."""

import logging
from datetime import datetime, timezone

from .indicators import ema, rsi
from .models import Candle, Profile, Signal
from .strategy import StrategyState, continuous_tail, ema_cross

STATUS_LOGGER = "app.status"
CROSS_LOGGER = "app.cruces"


def log_closed_candle(
    candles: list[Candle],
    strategy: StrategyState,
    provider: str,
    profile: Profile | None,
    signal: Signal | None,
) -> None:
    """Record the just-closed candle of the strategy's timeframe as the strategy saw it.

    Call it after `strategy.update`, so the pending contexts include this candle.
    """
    candles = continuous_tail(candles, strategy.interval_ms)
    current = candles[-1]
    closes = [candle.close for candle in candles]
    closed_at = datetime.fromtimestamp((current.timestamp + strategy.interval_ms) / 1000, timezone.utc)
    closed_text = closed_at.strftime("%Y-%m-%d %H:%M UTC")
    rsi_text = _number(rsi(closes, strategy.period))
    ema_value = ema(closes, strategy.ema_period)[-1] if len(closes) >= strategy.ema_period else None
    pending = (
        f"toques HVN {_directions(strategy.pending_hvn, 'ninguno')}; "
        f"divergencias {_directions(strategy.pending_divergences, 'ninguna')}"
    )
    if profile:
        hvns = ", ".join(f"{level:,.2f}" for level in profile.hvns)
        profile_text = f"POC {profile.poc:,.2f} | VAL {profile.val:,.2f} | VAH {profile.vah:,.2f} | HVN {hvns}"
    else:
        profile_text = "sin Volume Profile (usa /define)"
    logging.getLogger(STATUS_LOGGER).info(
        "vela %s | cierre %s | proveedor %s | precio %s | RSI(%s) %s | EMA(%s) %s | velas %s %s | %s | pendientes: %s",
        strategy.timeframe,
        closed_text,
        provider,
        _number(current.close),
        strategy.period,
        rsi_text,
        strategy.ema_period,
        _number(ema_value),
        strategy.timeframe,
        len(candles),
        profile_text,
        pending,
    )

    cross = ema_cross(candles, strategy.ema_period)
    if cross is None:
        return
    direction, cross_ema = cross
    if signal:
        outcome = f"señal {signal.direction}"
    elif profile is None:
        outcome = "sin señal: no hay Volume Profile"
    else:
        outcome = f"sin señal; pendientes: {pending}"
    logging.getLogger(CROSS_LOGGER).info(
        "cruce %s EMA(%s) %s | cierre %s | precio %s | EMA %s | RSI %s | %s",
        direction,
        strategy.ema_period,
        strategy.timeframe,
        closed_text,
        _number(current.close),
        _number(cross_ema),
        rsi_text,
        outcome,
    )


def _number(value: float | None) -> str:
    return "N/D" if value is None else f"{value:,.2f}"


def _directions(directions: tuple[str, ...], empty: str) -> str:
    return ", ".join(directions) if directions else empty
