"""What happened to the pending order each signal suggested, read from the candles that followed it."""

from collections.abc import Awaitable, Callable

from .models import Candle, Signal

UNRESOLVED = ("pendiente", "abierta")


def record(signal: Signal) -> dict:
    return {
        "direction": signal.direction,
        "timeframe": signal.timeframe,
        "timestamp": signal.timestamp,
        "hvn": signal.hvn,
        "entry": signal.entry,
        "stop_loss": signal.stop_loss,
        "take_profit": signal.take_profit,
        "valid_until": signal.valid_until,
        "status": "pendiente",
    }


def order_status(signal: dict, candles: list[Candle]) -> str:
    """Life of the order over the closed candles after the signal, as `simulate_order` of the skill.

    A candle that reaches both the stop and the target counts as a stop.
    """
    long = signal["direction"] == "COMPRA"
    entry, stop_loss, take_profit = signal["entry"], signal["stop_loss"], signal["take_profit"]
    filled = False
    for candle in candles:
        hit_stop = candle.low <= stop_loss if long else candle.high >= stop_loss
        hit_target = candle.high >= take_profit if long else candle.low <= take_profit
        if not filled:
            if candle.timestamp >= signal["valid_until"]:
                return "expirada"
            if not (candle.low <= entry if long else candle.high >= entry):
                if hit_target:
                    return "cancelada"
                continue
            filled = True
            # The fill candle may have reached the target before the entry: only its close proves it.
            hit_target = candle.close >= take_profit if long else candle.close <= take_profit
        if hit_stop:
            return "sl"
        if hit_target:
            return "tp"
    return "abierta" if filled else "pendiente"


async def resolve(signals: list[dict], load: Callable[[int, str], Awaitable[list[Candle]]]) -> None:
    """Update the unresolved signals in place, with one history download per timeframe."""
    unresolved = [signal for signal in signals if signal["status"] in UNRESOLVED]
    for timeframe in {signal["timeframe"] for signal in unresolved}:
        group = [signal for signal in unresolved if signal["timeframe"] == timeframe]
        candles = await load(min(signal["timestamp"] for signal in group), timeframe)
        for signal in group:
            following = [candle for candle in candles if candle.timestamp >= signal["timestamp"]]
            # Without the first candle the history is incomplete (or it hasn't closed yet): try again later.
            if following and following[0].timestamp == signal["timestamp"]:
                signal["status"] = order_status(signal, following)


def net_r(signal: dict, maker_pct: float, taker_pct: float) -> float:
    """Result of a closed order in R after fees: limit entry and target (maker), stop at market (taker)."""
    entry, stop_loss = signal["entry"], signal["stop_loss"]
    won = signal["status"] == "tp"
    exit_price = signal["take_profit"] if won else stop_loss
    gross = abs(exit_price - entry) if won else -abs(exit_price - entry)
    fees = (entry * maker_pct + exit_price * (maker_pct if won else taker_pct)) / 100
    return (gross - fees) / abs(entry - stop_loss)


def summary(signals: list[dict], maker_pct: float, taker_pct: float) -> str:
    if not signals:
        return "Todavía no hay señales registradas."

    def count(*statuses: str) -> int:
        return sum(signal["status"] in statuses for signal in signals)

    text = f"Señales registradas: {len(signals)}\n"
    closed = [signal for signal in signals if signal["status"] in ("tp", "sl")]
    if closed:
        results = [net_r(signal, maker_pct, taker_pct) for signal in closed]
        text += (
            f"Cerradas: {len(closed)} (TP {count('tp')}, SL {count('sl')})\n"
            f"Aciertos: {count('tp') / len(closed) * 100:.1f}%\n"
            f"R neto: {sum(results):+.2f}R ({sum(results) / len(closed):+.2f}R por trade), "
            f"con comisiones {maker_pct:g}% maker y {taker_pct:g}% taker\n"
        )
    else:
        text += "Cerradas: 0\n"
    text += f"Sin llenar: {count('expirada', 'cancelada')} | Abiertas: {count('abierta')} | Pendientes: {count('pendiente')}"
    if len(closed) < 30:
        text += "\nCon menos de 30 cerradas todavía no se puede concluir nada."
    return text
