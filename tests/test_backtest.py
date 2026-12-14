import pytest

from app.backtest import main, missing_candles, replay, report
from app.models import Candle
from app.profile import ProfileState
from app.strategy import StrategyState
from tests.test_restart import BASE, FOUR_HOURS, FOUR_HOURS_MS, SETUP
from tests.test_strategy import FIVE_MINUTES_MS, PROFILE


def after_setup(*ranges: tuple[float, float, float]) -> list[Candle]:
    """SETUP up to its buy signal at bar 50, and then candles from (low, high, close)."""
    start = SETUP[50].timestamp
    return SETUP[:51] + [
        Candle(start + index * FIVE_MINUTES_MS, close, high, low, close, 1.0)
        for index, (low, high, close) in enumerate(ranges, start=1)
    ]


def run_replay(monkeypatch, candles):
    monkeypatch.setattr("app.profile.volume_profile", lambda *args: PROFILE)
    profile_state = ProfileState(500, 70, 10, 4)
    profile_state.replace(0, FOUR_HOURS)
    return replay(candles, profile_state, StrategyState(timeframe="5m"), 240, lambda timestamp: 0)


@pytest.mark.parametrize(
    ("following", "status"),
    [([(101.0, 102.5, 102.0), (101.9, 120.0, 119.0)], "tp"), ([(101.0, 102.5, 102.0), (99.0, 102.0, 99.5)], "sl")],
)
def test_replay_gives_the_signal_of_the_bot_and_its_result(monkeypatch, following, status):
    [trade] = run_replay(monkeypatch, after_setup(*following))

    assert (trade["direction"], trade["status"]) == ("COMPRA", status)
    assert trade["timestamp"] == BASE + 51 * FIVE_MINUTES_MS
    assert trade["stop_loss"] == pytest.approx(100.0)


def test_rolling_profile_only_uses_the_last_days(monkeypatch):
    profile_state = ProfileState(500, 70, 10, 4)
    profile_state.replace(0, FOUR_HOURS)
    monkeypatch.setattr("app.profile.volume_profile", lambda candles, *args: [item.timestamp for item in candles])

    assert profile_state.at(5 * FOUR_HOURS_MS, since=3 * FOUR_HOURS_MS) == [3 * FOUR_HOURS_MS, 4 * FOUR_HOURS_MS]


def trade(timestamp: int, status: str, direction: str = "COMPRA") -> dict:
    return {
        "direction": direction, "timestamp": timestamp, "status": status,
        "entry": 100.0, "stop_loss": 99.0, "take_profit": 101.7,
    }


def test_report_splits_the_period_in_halves_and_measures_the_worst_fall():
    trades = [trade(10, "tp"), trade(20, "sl"), trade(30, "sl"), trade(60, "expirada"), trade(70, "tp", "VENTA")]

    rows = {line[:14].strip(): line[14:].split() for line in report(trades, 0, 100, 0, 0).splitlines()[1:]}

    assert rows["Total"] == ["5", "4", "50.0%", "+1.4", "+1.4", "+0.35", "-2.0"]
    assert rows["Primera mitad"] == ["3", "3", "33.3%", "-0.3", "-0.3", "-0.10", "-2.0"]
    assert rows["Segunda mitad"] == ["2", "1", "100.0%", "+1.7", "+1.7", "+1.70", "+0.0"]
    assert rows["VENTA"][:2] == ["1", "1"]


def test_missing_candles_counts_gaps_and_a_late_start():
    candles = [Candle(index * 10, 1, 1, 1, 1, 1) for index in (2, 3, 5)]

    assert missing_candles(candles, 20, 10) == 1
    assert missing_candles(candles, 1, 10) == 2  # should have started at 10


def test_command_prints_the_result_without_telegram(monkeypatch, capsys):
    candles = after_setup((101.0, 102.5, 102.0), (101.9, 120.0, 119.0))

    class FakeStream:
        def __init__(self, *args):
            pass

        async def history(self, start_ms, timeframe):
            assert timeframe == "5m"
            return candles

        async def four_hour_history(self, start_ms):
            return FOUR_HOURS

    for name, value in {"TIMEZONE": "UTC", "RISK_REWARD": "1.7", "VOLUME_PROFILE_WINDOW": "240", "SYMBOL": "BTCUSDT"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr("app.backtest.MarketStream", FakeStream)
    monkeypatch.setattr("app.backtest.time.time", lambda: BASE / 1000 + 24 * 3600)
    monkeypatch.setattr("app.profile.volume_profile", lambda *args: PROFILE)

    main(["--ltf", "5m", "--dias", "1", "--define", "00:00", "01/01/70"])

    output = capsys.readouterr().out
    assert "Backtest BTCUSDT 5m | 16:00 02/01/70" in output
    assert "(faltan 0) | Volume Profile: desde 00:00 01/01/70" in output
    assert "Total" in output and "100.0%" in output


@pytest.mark.parametrize("argv", [["--ltf", "30m"], ["--dias", "0"], ["--define", "25:00", "01/01/70"]])
def test_bad_arguments_are_rejected_before_downloading(argv):
    with pytest.raises(SystemExit):
        main(argv)
