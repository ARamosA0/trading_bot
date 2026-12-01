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


def test_signal_alert_names_its_own_timeframe():
    bot = RecordingBot()
    signal = Signal("COMPRA", "15m", 100.0, 50.0, Profile(100.0, 105.0, 95.0), "motivo", 0, 99.0, "alcista", "toque")

    asyncio.run(AlertService(bot, (111,), cooldown_minutes=15).send(signal))

    [text] = bot.texts
    assert "(15m)" in text and "cierre 15m" in text
    assert "1h" not in text
