from ..models import Candle, Profile


def _value_area_bounds(volumes: list[float], percent: float) -> tuple[int, int, int]:
    """Pine's value area: grow from the POC towards the busier adjacent row."""
    poc = max(range(len(volumes)), key=volumes.__getitem__)
    target = sum(volumes) * percent / 100
    current = volumes[poc]
    high_index = low_index = poc
    while current < target:
        can_up = high_index < len(volumes) - 1
        can_down = low_index > 0
        if not can_up and not can_down:
            break
        above = volumes[high_index + 1] if can_up else 0.0
        below = volumes[low_index - 1] if can_down else 0.0
        # Pine adds the upper row when both sides are tied.
        if can_up and above >= below:
            current += above
            high_index += 1
        elif can_down:
            current += below
            low_index -= 1
        else:
            break
    return poc, high_index, low_index


def _peak_rows(volumes: list[float]) -> list[int]:
    """Rows at the top of each volume hill; a flat top counts once, at its centre."""
    peaks = []
    start = 0
    while start < len(volumes):
        end = start
        while end + 1 < len(volumes) and volumes[end + 1] == volumes[start]:
            end += 1
        left = volumes[start - 1] if start > 0 else 0.0
        right = volumes[end + 1] if end + 1 < len(volumes) else 0.0
        if volumes[start] > left and volumes[start] > right:
            peaks.append((start + end) // 2)
        start = end + 1
    return peaks


def _hvn_rows(volumes: list[float], hvn_count: int) -> list[int]:
    """The largest volume peaks above the average peak, at most `hvn_count`."""
    peaks = _peak_rows(volumes)
    if not peaks:
        return []
    average = sum(volumes[index] for index in peaks) / len(peaks)
    # When every peak is equal none is above the average: keep them all.
    above = [index for index in peaks if volumes[index] > average] or peaks
    return sorted(above, key=volumes.__getitem__, reverse=True)[:max(1, hvn_count)]


def volume_profile(
    candles: list[Candle],
    rows: int = 1000,
    value_area_percent: float = 70.0,
    hvn_count: int = 5,
) -> Profile | None:
    """Build a fixed-row profile from OHLCV candles.

    Without footprint data, each candle's volume is spread uniformly over the
    rows covered by its low-high range, and the value area grows contiguously
    from the POC towards the busier adjacent row. HVNs are the largest volume
    peaks among those above the average peak, at most `hvn_count`.
    """
    if not candles or rows < 2 or not 0 < value_area_percent <= 100:
        return None
    low = min(candle.low for candle in candles)
    high = max(candle.high for candle in candles)
    if high <= low:
        return Profile(low, low, low, (low,), 0.0)
    row_size = (high - low) / rows
    volumes = [0.0] * rows

    for candle in candles:
        if candle.volume <= 0:
            continue
        first = min(rows - 1, max(0, int((candle.low - low) / row_size)))
        last = min(rows - 1, max(0, int((candle.high - low) / row_size)))
        if last < first:
            first, last = last, first
        share = candle.volume / (last - first + 1)
        for index in range(first, last + 1):
            volumes[index] += share

    poc_index, high_index, low_index = _value_area_bounds(volumes, value_area_percent)
    hvn_indices = _hvn_rows(volumes, hvn_count) or [poc_index]
    return Profile(
        poc=low + (poc_index + 0.5) * row_size,
        vah=low + (high_index + 1) * row_size,
        val=low + low_index * row_size,
        hvns=tuple(low + (index + 0.5) * row_size for index in hvn_indices),
        row_size=row_size,
    )
