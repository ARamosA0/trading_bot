"""Dedicated logs: one status line per closed strategy candle and one line per EMA cross."""

import logging
from datetime import datetime, timezone

from .indicators import ema, rsi
from .models import Candle, Profile
from .strategy import ACTIONS, StrategyState, StrategyUpdate, continuous_tail, ema_cross

STATUS_LOGGER = "app.status"
CROSS_LOGGER = "app.cruces"


def log_closed_candle(
    candles: list[Candle],
    strategy: StrategyState,
    provider: str,
    profile: Profile | None,
    update: StrategyUpdate | None,
) -> None:
    """Record the just-closed candle of the strategy's timeframe as the strategy saw it.

    Call it after `strategy.update`, so the active touches include this candle.
    """
    candles = continuous_tail(candles, strategy.interval_ms)
    current = candles[-1]
    closes = [candle.close for candle in candles]
    closed_at = datetime.fromtimestamp((current.timestamp + strategy.interval_ms) / 1000, timezone.utc)
    closed_text = closed_at.strftime("%Y-%m-%d %H:%M UTC")
    rsi_text = _number(rsi(closes, strategy.period))
    ema_value = ema(closes, strategy.ema_period)[-1] if len(closes) >= strategy.ema_period else None
    touches = [
        f"{ACTIONS[touch.direction]} en HVN {touch.hvn:,.2f} hace "
        f"{(current.timestamp - touch.timestamp) // strategy.interval_ms} velas"
        f"{' con divergencia' if touch.divergence_announced else ''}"
        for touch in strategy.active_touches
    ]
    pending = f"toques HVN activos: {', '.join(touches) if touches else 'ninguno'}"
    if profile:
        hvns = ", ".join(f"{level:,.2f}" for level in profile.hvns)
        profile_text = f"POC {profile.poc:,.2f} | VAL {profile.val:,.2f} | VAH {profile.vah:,.2f} | HVN {hvns}"
    else:
        profile_text = "sin Volume Profile (usa /define)"
    logging.getLogger(STATUS_LOGGER).info(
        "vela %s | cierre %s | proveedor %s | precio %s | RSI(%s) %s | EMA(%s) %s | velas %s %s | %s | %s",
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
    signal = update.signal if update else None
    if signal:
        outcome = (
            f"señal {signal.direction}: entrada {signal.entry:,.2f} | SL {signal.stop_loss:,.2f} | "
            f"TP {signal.take_profit:,.2f} | riesgo {signal.risk_pct:.2f}%"
        )
    elif profile is None:
        outcome = "sin señal: no hay Volume Profile"
    elif update and update.note:
        outcome = f"sin señal: {update.note}"
    else:
        outcome = f"sin señal; {pending}"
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
