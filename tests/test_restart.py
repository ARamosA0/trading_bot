"""run() from one start to the next, with the exchange and Telegram faked."""

import asyncio
import json

import aiohttp
import pytest

from app.main import rebuild_touches, run
from app.models import Candle, Profile
from app.profile import ProfileState
from app.strategy import StrategyState
from tests.test_strategy import FIVE_MINUTES_MS, PROFILE, bullish_setup_closes, from_closes

FOUR_HOURS_MS = 4 * 60 * 60 * 1000
BASE = 10 * FOUR_HOURS_MS  # the setup starts after ten closed 4h candles
SETUP = [
    Candle(BASE + candle.timestamp, candle.open, candle.high, candle.low, candle.close, candle.volume)
    for candle in from_closes(bullish_setup_closes(), FIVE_MINUTES_MS)
]  # touch at bar 45, divergence at 46 and buy signal at 50
FOUR_HOURS = [Candle(index * FOUR_HOURS_MS, 100.0, 101.0, 99.0, 100.0, 10.0) for index in range(10)]


class FakeStream:
    """The closed candles REST has, and then bars `start` to `stop` live, minute by minute."""

    provider = "bitget"

    def __init__(self, start: int, stop: int, before=None, failures: int = 0):
        self.start, self.stop, self.before, self.failures = start, stop, before, failures

    async def history(self, start_ms, timeframe):
        available = FOUR_HOURS if timeframe == "4h" else SETUP[: self.start]
        return [candle for candle in available if candle.timestamp >= start_ms]

    async def four_hour_history(self, start_ms):
        if self.failures:
            self.failures -= 1
            raise aiohttp.ClientError("sin red")
        return await self.history(start_ms, "4h")

    async def candles(self):
        if self.before:
            await self.before()
        for bar in SETUP[self.start : self.stop]:
            for minute in range(5):
                yield Candle(bar.timestamp + minute * 60_000, bar.open, bar.high, bar.low, bar.close, 2.0)


class FakeTelegram:
    """The application and its updater; keeps the callbacks and the messages sent."""

    def __init__(self):
        self.bot = self.updater = self
        self.sent: list[str] = []

    async def _nothing(self):
        pass

    initialize = start = stop = shutdown = start_polling = _nothing

    async def send_message(self, chat_id, text, parse_mode=None):
        self.sent.append(text)

    def build(self, token, alerts, status, define, timeframe, stats, ema_period):
        self.status, self.define, self.timeframe, self.stats = status, define, timeframe, stats
        return self


@pytest.fixture
def start_bot(monkeypatch, tmp_path):
    # app.config loads the real .env on import: fix everything this test depends on.
    for name, value in {
        "TELEGRAM_BOT_TOKEN": "prueba", "TELEGRAM_CHAT_IDS": "1", "STRATEGY_TIMEFRAME": "15m", "TIMEZONE": "UTC",
        "STATE_FILE": str(tmp_path / "state.json"), "LOG_FILE": "", "STATUS_LOG_FILE": "", "CROSS_LOG_FILE": "",
        "EMA_PERIOD": "15", "RSI_PERIOD": "14", "HVN_ZONE_PCT": "0.2", "TOUCH_EXPIRY_BARS": "48", "RISK_REWARD": "1.7",
        "VOLUME_PROFILE_WINDOW": "240", "VOLUME_PROFILE_REFRESH_HOURS": "4",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr("app.main.configure_logging", lambda *args: None)
    monkeypatch.setattr("app.profile.volume_profile", lambda *args: PROFILE)

    def start(stream: FakeStream, telegram: FakeTelegram) -> FakeTelegram:
        monkeypatch.setattr("app.main.MarketStream", lambda *args: stream)
        monkeypatch.setattr("app.main.build_application", telegram.build)
        asyncio.run(run())
        return telegram

    return start


def test_restart_keeps_profile_timeframe_and_touches_and_records_the_signal(start_bot, tmp_path):
    first = FakeTelegram()

    async def configure():
        await first.define(["00:00", "01/01/70"], 1)
        await first.timeframe(["5m"], 1)

    start_bot(FakeStream(40, 44, before=configure), first)

    # Off during the touch and its divergence (bars 45 and 46); back for the EMA cross at bar 50.
    second = start_bot(FakeStream(48, 51), FakeTelegram())

    assert "Temporalidad de alertas: 5m" in second.status()
    assert "velas 4h: 10" in second.status()
    [alert] = [text for text in second.sent if "COMPRA* — BTC/USDT (5m)" in text]
    assert "SL (extremo de la divergencia): `100.00`" in alert
    [saved] = json.loads((tmp_path / "state.json").read_text())["signals"]
    assert (saved["direction"], saved["timeframe"], saved["status"]) == ("COMPRA", "5m", "pendiente")
    assert saved["timestamp"] == BASE + 51 * FIVE_MINUTES_MS
    assert "Señales registradas: 1" in asyncio.run(second.stats())


def test_profile_is_restored_later_when_the_exchange_fails_at_startup(start_bot, tmp_path):
    (tmp_path / "state.json").write_text(json.dumps({"profile_start_ms": 0, "timeframe": "5m"}))

    telegram = start_bot(FakeStream(48, 51, failures=2), FakeTelegram())

    assert any("COMPRA* — BTC/USDT (5m)" in text for text in telegram.sent)


def test_rebuilt_touches_match_the_ones_of_a_bot_that_never_stopped(monkeypatch):
    monkeypatch.setattr("app.profile.volume_profile", lambda *args: PROFILE)
    profile_state = ProfileState(500, 70, 10, 4)
    profile_state.replace(0, FOUR_HOURS)
    live = StrategyState(timeframe="5m")
    for end in range(1, 49):
        live.update(SETUP[:end], PROFILE)

    rebuilt = StrategyState(timeframe="5m")
    rebuild_touches(rebuilt, SETUP[:48], profile_state)

    assert len(rebuilt.active_touches) == 1
    assert rebuilt.active_touches == live.active_touches


def test_rebuild_never_uses_a_four_hour_candle_before_it_closes(monkeypatch):
    """Two days of 1h candles: each one only sees the 4h candles closed when it opened."""
    hour = FOUR_HOURS_MS // 4
    profile_state = ProfileState(500, 70, 10, 4)
    profile_state.replace(0, FOUR_HOURS)
    # A fake profile whose POC says when its last 4h candle closed.
    monkeypatch.setattr(
        "app.profile.volume_profile", lambda candles, *args: Profile(candles[-1].timestamp + FOUR_HOURS_MS, 0, 0)
    )
    seen = []
    strategy = StrategyState(timeframe="1h")
    monkeypatch.setattr(strategy, "update", lambda candles, profile: seen.append((candles[-1].timestamp, profile.poc)))

    rebuild_touches(strategy, [Candle(index * hour, 100, 101, 99, 100, 1) for index in range(40)], profile_state)

    assert [opened for opened, _ in seen] == [index * hour for index in range(4, 40)]  # no profile before the first close
    assert all(opened - FOUR_HOURS_MS < closed <= opened for opened, closed in seen)
