import pytest

from app.config import settings
from app.timeframes import parse_strategy_timeframe


def test_volume_profile_uses_ten_hvns_by_default(monkeypatch):
    # app.config loads .env on import; drop the variable to see the default.
    monkeypatch.delenv("VOLUME_PROFILE_HVN_COUNT", raising=False)

    assert settings().profile_hvn_count == 10


def test_alerts_use_one_hour_candles_by_default(monkeypatch):
    monkeypatch.delenv("STRATEGY_TIMEFRAME", raising=False)

    assert settings().strategy_timeframe == "1h"


def test_fifteen_minute_candles_can_be_chosen_in_env(monkeypatch):
    monkeypatch.setenv("STRATEGY_TIMEFRAME", "15min")

    assert settings().strategy_timeframe == "15m"


@pytest.mark.parametrize(
    ("value", "expected"),
    [("15m", "15m"), (" 15MIN ", "15m"), ("15", "15m"), ("1h", "1h"), ("1H", "1h")],
)
def test_strategy_timeframe_accepts_common_spellings(value, expected):
    assert parse_strategy_timeframe(value) == expected


@pytest.mark.parametrize("value", ["5m", "4h", ""])
def test_other_strategy_timeframes_are_rejected(value):
    with pytest.raises(ValueError, match="1h o 15m"):
        parse_strategy_timeframe(value)
