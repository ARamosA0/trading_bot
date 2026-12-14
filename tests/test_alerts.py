import asyncio

from telegram.error import NetworkError

from app.alerts import AlertService
from app.models import MarketEvent, Profile, Signal


class FlakyBot:
    def __init__(self, failing_chat: int):
        self.failing_chat = failing_chat
        self.delivered: list[int] = []

    async def send_message(self, chat_id: int, text: str, parse_mode: str | None = None) -> None:
        if chat_id == self.failing_chat:
            raise NetworkError("Timed out")
        self.delivered.append(chat_id)


def test_telegram_failure_on_one_chat_does_not_stop_the_bot():
    bot = FlakyBot(failing_chat=111)
    alerts = AlertService(bot, (111, 222), cooldown_minutes=15)
    event = MarketEvent(
        "hvn_touch", "alcista", "1h", 100.0, 50.0, Profile(100.0, 105.0, 95.0), "toque de HVN", 0
    )

    asyncio.run(alerts.send_event(event))

    assert bot.delivered == [222]


class RecordingBot:
    def __init__(self):
        self.texts: list[str] = []

    async def send_message(self, chat_id: int, text: str, parse_mode: str | None = None) -> None:
        self.texts.append(text)


def signal(direction: str = "COMPRA", timeframe: str = "15m") -> Signal:
    profile = Profile(100.0, 105.0, 95.0)
    # Closes 2026-12-11 15:00 UTC; the pending lasts 12 candles of 15m, until 18:00 UTC.
    close = 1_797_001_200_000
    return Signal(direction, timeframe, 101.0, 50.0, profile, "motivo", close, 100.0, 100.5, 99.5, 102.2, 0.99, 1.7, close + 3 * 3_600_000)


def test_signal_alert_names_its_own_timeframe():
    bot = RecordingBot()

    asyncio.run(AlertService(bot, (111,), cooldown_minutes=15).send(signal()))

    [text] = bot.texts
    assert "(15m)" in text
    assert "1h" not in text


def test_signal_alert_suggests_the_pending_order():
    bot = RecordingBot()

    asyncio.run(AlertService(bot, (111,), cooldown_minutes=15).send(signal()))

    [text] = bot.texts
    assert "*buy limit*" in text
    assert "Entrada (EMA en el cruce): `100.50`" in text
    assert "SL (extremo de la divergencia): `99.50`" in text
    assert "TP (1.7R): `102.20`" in text
    assert "Riesgo: `0.99%`" in text
    assert "antes de `2026-12-11 18:00 UTC`" in text
    assert "no envía órdenes" in text


def test_sell_signal_suggests_a_sell_limit():
    bot = RecordingBot()

    asyncio.run(AlertService(bot, (111,), cooldown_minutes=15).send(signal("VENTA")))

    assert "*sell limit*" in bot.texts[0]
