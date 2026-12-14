import asyncio

import pytest

from app.models import Candle
from app.results import net_r, order_status, resolve, summary

MINUTES_15 = 15 * 60 * 1000


def buy(status: str = "pendiente", timestamp: int = 0, timeframe: str = "15m") -> dict:
    """Entry 100, stop 99, target 101.7, valid for 12 candles."""
    return {
        "direction": "COMPRA", "timeframe": timeframe, "timestamp": timestamp, "hvn": 100.0, "entry": 100.0,
        "stop_loss": 99.0, "take_profit": 101.7, "valid_until": timestamp + 12 * MINUTES_15, "status": status,
    }


def sell() -> dict:
    return {**buy(), "direction": "VENTA", "stop_loss": 101.0, "take_profit": 98.3}


def bars(*ranges: tuple[float, float, float]) -> list[Candle]:
    """Candles from (low, high, close)."""
    return [Candle(index * MINUTES_15, close, high, low, close, 1.0) for index, (low, high, close) in enumerate(ranges)]


AWAY = (100.5, 101.0, 100.8)  # neither the entry nor the target of `buy`


@pytest.mark.parametrize(
    ("ranges", "status"),
    [
        ([], "pendiente"),
        ([AWAY], "pendiente"),
        ([AWAY, (99.9, 100.6, 100.2)], "abierta"),
        ([(99.9, 100.6, 100.2), (100.1, 101.8, 101.5)], "tp"),
        ([(99.9, 100.6, 100.2), (98.9, 100.1, 99.2)], "sl"),
        ([(99.9, 100.6, 100.2), (98.9, 101.8, 101.5)], "sl"),  # both in one candle: worst case
        ([(98.9, 100.6, 99.5)], "sl"),  # filled and stopped in the same candle
        ([(99.9, 101.8, 101.0)], "abierta"),  # the high may be from before the fill
        ([(99.9, 101.9, 101.8)], "tp"),  # but a close past the target proves it
        ([AWAY, (100.5, 101.8, 101.0)], "cancelada"),  # target reached without filling
        ([AWAY] * 12 + [(99.9, 100.6, 100.2)], "expirada"),  # candle 13 comes too late
        ([AWAY] * 11 + [(99.9, 100.6, 100.2)], "abierta"),  # candle 12 still fills
    ],
)
def test_buy_order_life(ranges, status):
    assert order_status(buy(), bars(*ranges)) == status


@pytest.mark.parametrize(
    ("ranges", "status"),
    [
        ([(99.5, 100.1, 99.8), (98.2, 99.6, 98.5)], "tp"),
        ([(99.5, 100.1, 99.8), (99.6, 101.1, 100.9)], "sl"),
        ([(98.2, 99.5, 98.5)], "cancelada"),
    ],
)
def test_sell_order_mirrors_the_buy(ranges, status):
    assert order_status(sell(), bars(*ranges)) == status


def test_fees_are_discounted_in_r():
    # 1 % of risk: each 0.01 % of fee costs about 0.01R.
    assert net_r(buy("tp"), 0, 0) == pytest.approx(1.7)
    assert net_r(buy("sl"), 0, 0) == pytest.approx(-1)
    assert net_r(buy("tp"), 0.02, 0.06) == pytest.approx(1.7 - 0.02 - 0.02034)
    assert net_r(buy("sl"), 0.02, 0.06) == pytest.approx(-1 - 0.02 - 0.0594)
    assert net_r({**sell(), "status": "tp"}, 0, 0) == pytest.approx(1.7)


def test_resolve_updates_only_unresolved_signals_with_one_download_per_timeframe():
    signals = [buy("sl"), buy(timestamp=MINUTES_15), buy("abierta", timestamp=2 * MINUTES_15)]
    history = bars(AWAY, AWAY, (99.9, 100.6, 100.2), (100.1, 101.8, 101.5))
    calls = []

    async def load(start_ms, timeframe):
        calls.append((start_ms, timeframe))
        return [candle for candle in history if candle.timestamp >= start_ms]

    asyncio.run(resolve(signals, load))

    assert [signal["status"] for signal in signals] == ["sl", "tp", "tp"]
    assert calls == [(MINUTES_15, "15m")]


def test_incomplete_history_does_not_settle_a_signal():
    """Starting late, every pending would look expired, and that would be saved for good."""
    signals = [buy()]

    async def load(start_ms, timeframe):
        return bars(*[AWAY] * 20)[14:]

    asyncio.run(resolve(signals, load))

    assert signals[0]["status"] == "pendiente"


def test_summary_counts_hits_and_net_r():
    text = summary([buy("tp"), buy("sl"), buy("sl"), buy("expirada"), buy("abierta")], 0, 0)

    assert "Señales registradas: 5" in text
    assert "Cerradas: 3 (TP 1, SL 2)" in text
    assert "Aciertos: 33.3%" in text
    assert "R neto: -0.30R (-0.10R por trade)" in text
    assert "Sin llenar: 1 | Abiertas: 1 | Pendientes: 0" in text
    assert "menos de 30" in text


def test_summary_without_closed_signals():
    assert summary([], 0, 0) == "Todavía no hay señales registradas."
    assert "Cerradas: 0" in summary([buy()], 0, 0)
