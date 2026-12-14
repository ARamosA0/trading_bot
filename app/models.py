from dataclasses import dataclass


@dataclass(frozen=True)
class Candle:
    timestamp: int
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass(frozen=True)
class Profile:
    poc: float
    vah: float
    val: float
    hvns: tuple[float, ...] = ()
    row_size: float = 0.0


@dataclass(frozen=True)
class Signal:
    """A confirmed setup and the pending order it suggests. The bot never places it."""

    direction: str  # "COMPRA" or "VENTA"
    timeframe: str
    price: float  # close of the candle that crossed the EMA
    rsi: float
    profile: Profile
    reason: str
    timestamp: int  # close time of that candle
    hvn: float
    entry: float  # EMA value at the cross: the limit price
    stop_loss: float  # extreme of the divergence's second swing
    take_profit: float
    risk_pct: float
    risk_reward: float
    valid_until: int  # cancel the pending if it is not filled by this close time


@dataclass(frozen=True)
class MarketEvent:
    kind: str
    direction: str
    timeframe: str
    price: float
    rsi: float | None
    profile: Profile
    reason: str
    timestamp: int
