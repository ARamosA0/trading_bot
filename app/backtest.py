"""Replay the bot's own strategy over past candles: python -m app.backtest --ltf 5m --dias 365.

Only reads public candles: it sends nothing to Telegram and places no orders.
"""

import argparse
import asyncio
import time
from collections.abc import Callable
from datetime import datetime
from zoneinfo import ZoneInfo

from .config import Settings, settings
from .market import NETWORK_ERRORS, MarketStream
from .models import Candle
from .profile import ProfileState, parse_define_datetime
from .results import net_r, order_status, record
from .strategy import StrategyState
from .timeframes import INTERVALS_MS, parse_strategy_timeframe

DAY_MS = 24 * INTERVALS_MS["1h"]


def replay(
    candles: list[Candle],
    profile_state: ProfileState,
    strategy: StrategyState,
    window: int,
    profile_since: Callable[[int], int],
) -> list[dict]:
    """Signals the bot would have given, each with what happened to its order.

    As in the live loop, a candle only sees the 4h candles closed when it opened.
    """
    trades = []
    bucket = profile = None
    for end, candle in enumerate(candles, start=1):
        if candle.timestamp // INTERVALS_MS["4h"] != bucket:
            bucket = candle.timestamp // INTERVALS_MS["4h"]
            profile = profile_state.at(candle.timestamp, since=profile_since(candle.timestamp))
        if profile is None:
            continue
        signal = strategy.update(candles[max(0, end - window) : end], profile).signal
        if signal:
            trade = record(signal)
            trade["status"] = order_status(trade, candles[end:])
            trades.append(trade)
    return trades


def report(trades: list[dict], start_ms: int, end_ms: int, maker_pct: float, taker_pct: float) -> str:
    middle = (start_ms + end_ms) // 2
    groups = {
        "Total": trades,
        "Primera mitad": [trade for trade in trades if trade["timestamp"] < middle],
        "Segunda mitad": [trade for trade in trades if trade["timestamp"] >= middle],
        "COMPRA": [trade for trade in trades if trade["direction"] == "COMPRA"],
        "VENTA": [trade for trade in trades if trade["direction"] == "VENTA"],
    }
    lines = [f"{'':14}{'señales':>9}{'cerradas':>10}{'aciertos':>10}{'R bruto':>10}{'R neto':>10}{'por trade':>11}{'peor caída':>12}"]
    for name, group in groups.items():
        closed = [trade for trade in group if trade["status"] in ("tp", "sl")]
        line = f"{name:14}{len(group):>9}{len(closed):>10}"
        if closed:
            wins = sum(trade["status"] == "tp" for trade in closed)
            net = [net_r(trade, maker_pct, taker_pct) for trade in closed]
            total = peak = fall = 0.0
            for result in net:
                total += result
                peak = max(peak, total)
                fall = min(fall, total - peak)
            gross = sum(net_r(trade, 0, 0) for trade in closed)
            line += f"{wins / len(closed) * 100:>9.1f}%{gross:>+10.1f}{total:>+10.1f}{total / len(closed):>+11.2f}{fall:>+12.1f}"
        lines.append(line)
    return "\n".join(lines)


def missing_candles(candles: list[Candle], start_ms: int, interval_ms: int) -> int:
    first = -(-start_ms // interval_ms) * interval_ms  # first candle that opens at or after start_ms
    return (candles[-1].timestamp - first) // interval_ms + 1 - len(candles)


def _arguments(config: Settings, argv: list[str] | None) -> tuple[str, int, int, int | None]:
    parser = argparse.ArgumentParser(
        prog="python -m app.backtest",
        description="Backtest con las reglas, el Volume Profile y los parámetros (.env) del bot.",
    )
    parser.add_argument("--ltf", default=config.strategy_timeframe, help="15m, 5m o 1h (por defecto, STRATEGY_TIMEFRAME)")
    parser.add_argument("--dias", type=int, default=90, help="días hacia atrás (por defecto 90)")
    profile = parser.add_mutually_exclusive_group()
    profile.add_argument("--perfil-dias", type=int, default=40, help="perfil móvil de los últimos N días (por defecto 40)")
    profile.add_argument(
        "--define", nargs=2, metavar=("HH:MM", "DD/MM/YY"), help="perfil desde una fecha fija, como /define; se evalúa desde ahí"
    )
    args = parser.parse_args(argv)
    if args.dias < 1 or args.perfil_dias < 1:
        parser.error("--dias y --perfil-dias deben ser 1 o más")
    try:
        timeframe = parse_strategy_timeframe(args.ltf)
        anchor_ms = parse_define_datetime(*args.define, config.timezone) if args.define else None
    except ValueError as exc:
        parser.error(str(exc))
    return timeframe, args.dias, args.perfil_dias, anchor_ms


def main(argv: list[str] | None = None) -> None:
    config = settings()
    timeframe, days, profile_days, anchor_ms = _arguments(config, argv)
    interval_ms = INTERVALS_MS[timeframe]
    start_ms = int(time.time() * 1000) - days * DAY_MS
    if anchor_ms is not None:
        start_ms = max(start_ms, anchor_ms)

    stream = MarketStream(config.provider, config.symbol)
    print(f"Descargando velas de {config.provider}; un año de 5m tarda unos minutos...", flush=True)
    try:
        four_hours = asyncio.run(stream.four_hour_history(start_ms - profile_days * DAY_MS if anchor_ms is None else anchor_ms))
        candles = asyncio.run(stream.history(start_ms, timeframe))
    except NETWORK_ERRORS as exc:
        raise SystemExit(f"No se pudieron descargar las velas: {exc!r}") from exc
    if not candles or not four_hours:
        raise SystemExit("El exchange no devolvió velas para ese periodo.")

    profile_state = ProfileState(
        config.profile_rows, config.profile_value_area, config.profile_hvn_count, config.profile_refresh_hours
    )
    profile_state.replace(four_hours[0].timestamp, four_hours)
    strategy = StrategyState(
        period=config.rsi_period,
        ema_period=config.ema_period,
        touch_expiry=config.touch_expiry_bars,
        zone_pct=config.hvn_zone_pct,
        risk_reward=config.risk_reward,
        timeframe=timeframe,
    )
    trades = replay(
        candles,
        profile_state,
        strategy,
        config.profile_window,
        lambda timestamp: timestamp - profile_days * DAY_MS if anchor_ms is None else anchor_ms,
    )

    def date(timestamp: int) -> str:
        return f"{datetime.fromtimestamp(timestamp / 1000, ZoneInfo(config.timezone)):%H:%M %d/%m/%y}"

    end_ms = candles[-1].timestamp + interval_ms
    profile_text = f"últimos {profile_days} días" if anchor_ms is None else f"desde {date(anchor_ms)}"
    print(
        f"\nBacktest {config.symbol} {timeframe} | {date(start_ms)} a {date(end_ms)} ({config.timezone})\n"
        f"Velas: {len(candles)} (faltan {missing_candles(candles, start_ms, interval_ms)}) | Volume Profile: {profile_text}\n"
        f"Reglas: zona ±{config.hvn_zone_pct:g}%, toque {config.touch_expiry_bars} velas, RSI {config.rsi_period}, "
        f"EMA {config.ema_period}, TP {config.risk_reward:g}R\n"
        f"Comisiones: {config.fee_maker_pct:g}% maker y {config.fee_taker_pct:g}% taker\n\n"
        f"{report(trades, start_ms, end_ms, config.fee_maker_pct, config.fee_taker_pct)}\n\n"
        f"Aciertos necesarios para no perder, sin comisiones: {100 / (1 + config.risk_reward):.1f}%.\n"
        "Con menos de 30 cerradas no se puede concluir nada. Una variante solo sirve si gana en las dos mitades."
    )


if __name__ == "__main__":
    main()
