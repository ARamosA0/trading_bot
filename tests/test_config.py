import pytest

from app.config import settings
from app.timeframes import parse_strategy_timeframe


def test_volume_profile_uses_ten_hvns_by_default(monkeypatch):
    # app.config loads .env on import; drop the variable to see the default.
    monkeypatch.delenv("VOLUME_PROFILE_HVN_COUNT", raising=False)

    assert settings().profile_hvn_count == 10


def test_alerts_use_fifteen_minute_candles_by_default(monkeypatch):
    monkeypatch.delenv("STRATEGY_TIMEFRAME", raising=False)

    assert settings().strategy_timeframe == "15m"


def test_strategy_defaults_follow_the_skill(monkeypatch):
    for name in ("HVN_ZONE_PCT", "TOUCH_EXPIRY_BARS", "RISK_REWARD"):
        monkeypatch.delenv(name, raising=False)

    config = settings()

    assert (config.hvn_zone_pct, config.touch_expiry_bars, config.risk_reward) == (0.20, 48, 1.7)


def test_fifteen_minute_candles_can_be_chosen_in_env(monkeypatch):
    monkeypatch.setenv("STRATEGY_TIMEFRAME", "15min")

    assert settings().strategy_timeframe == "15m"


def test_five_minute_candles_can_be_chosen_in_env(monkeypatch):
    monkeypatch.setenv("STRATEGY_TIMEFRAME", "5min")

    assert settings().strategy_timeframe == "5m"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("15m", "15m"), (" 15MIN ", "15m"), ("15", "15m"),
        ("5m", "5m"), (" 5MIN ", "5m"), ("5", "5m"),
        ("1h", "1h"), ("1H", "1h"),
    ],
)
def test_strategy_timeframe_accepts_common_spellings(value, expected):
    assert parse_strategy_timeframe(value) == expected


@pytest.mark.parametrize("value", ["1m", "30m", "4h", ""])
def test_other_strategy_timeframes_are_rejected(value):
    with pytest.raises(ValueError, match="1h, 15m o 5m"):
        parse_strategy_timeframe(value)


def test_state_file_and_fees_have_defaults(monkeypatch):
    for name in ("STATE_FILE", "FEE_MAKER_PCT", "FEE_TAKER_PCT"):
        monkeypatch.delenv(name, raising=False)

    config = settings()

    assert (config.state_file, config.fee_maker_pct, config.fee_taker_pct) == ("data/state.json", 0.02, 0.06)
