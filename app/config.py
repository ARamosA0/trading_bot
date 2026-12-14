import os
from dataclasses import dataclass

from dotenv import load_dotenv

from .timeframes import parse_strategy_timeframe

load_dotenv()


def _csv_ints(value: str) -> tuple[int, ...]:
    return tuple(int(item.strip()) for item in value.split(",") if item.strip())


def _bool_env(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    telegram_token: str
    chat_ids: tuple[int, ...]
    provider: str
    symbol: str
    timezone: str
    rsi_period: int
    rsi_divergence_quality: str
    rsi_divergence_wait_confirmation: bool
    profile_rows: int
    profile_value_area: float
    profile_hvn_count: int
    profile_refresh_hours: int
    touch_expiry_bars: int
    hvn_zone_pct: float
    risk_reward: float
    ema_period: int
    profile_window: int
    cooldown_minutes: int
    strategy_timeframe: str
    log_level: str
    log_file: str
    status_log_file: str
    cross_log_file: str
    state_file: str
    fee_maker_pct: float
    fee_taker_pct: float


def settings() -> Settings:
    provider = os.getenv("MARKET_PROVIDER", "bitget").lower()
    if provider not in {"bitget", "binance"}:
        raise ValueError("MARKET_PROVIDER debe ser 'bitget' o 'binance'")
    divergence_quality = os.getenv("RSI_DIVERGENCE_QUALITY", "strict").strip().lower()
    if divergence_quality not in {"strict", "normal"}:
        raise ValueError("RSI_DIVERGENCE_QUALITY debe ser 'strict' o 'normal'")
    return Settings(
        telegram_token=os.getenv("TELEGRAM_BOT_TOKEN", ""),
        chat_ids=_csv_ints(os.getenv("TELEGRAM_CHAT_IDS", "")),
        provider=provider,
        symbol=os.getenv("SYMBOL", "BTCUSDT").upper(),
        timezone=os.getenv("TIMEZONE", "America/Lima"),
        rsi_period=int(os.getenv("RSI_PERIOD", "14")),
        rsi_divergence_quality=divergence_quality,
        rsi_divergence_wait_confirmation=_bool_env("RSI_DIVERGENCE_WAIT_CONFIRMATION", True),
        profile_rows=int(os.getenv("VOLUME_PROFILE_ROWS", "500")),
        profile_value_area=float(os.getenv("VOLUME_PROFILE_VALUE_AREA", "70")),
        profile_hvn_count=int(os.getenv("VOLUME_PROFILE_HVN_COUNT", "10")),
        profile_refresh_hours=int(os.getenv("VOLUME_PROFILE_REFRESH_HOURS", "4")),
        touch_expiry_bars=int(os.getenv("TOUCH_EXPIRY_BARS", "48")),
        hvn_zone_pct=float(os.getenv("HVN_ZONE_PCT", "0.20")),
        risk_reward=float(os.getenv("RISK_REWARD", "1.7")),
        ema_period=int(os.getenv("EMA_PERIOD", "15")),
        profile_window=int(os.getenv("VOLUME_PROFILE_WINDOW", "240")),
        cooldown_minutes=int(os.getenv("ALERT_COOLDOWN_MINUTES", "15")),
        strategy_timeframe=parse_strategy_timeframe(os.getenv("STRATEGY_TIMEFRAME", "15m")),
        log_level=os.getenv("LOG_LEVEL", "INFO"),
        log_file=os.getenv("LOG_FILE", "logs/bot.log"),
        status_log_file=os.getenv("STATUS_LOG_FILE", "logs/status.log"),
        cross_log_file=os.getenv("CROSS_LOG_FILE", "logs/cruces.log"),
        state_file=os.getenv("STATE_FILE", "data/state.json"),
        fee_maker_pct=float(os.getenv("FEE_MAKER_PCT", "0.02")),
        fee_taker_pct=float(os.getenv("FEE_TAKER_PCT", "0.06")),
    )
