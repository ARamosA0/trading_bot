import asyncio
import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .alerts import AlertService
from .candles import CandleAggregator
from .config import settings
from .journal import CROSS_LOGGER, STATUS_LOGGER, log_closed_candle
from .market import NETWORK_ERRORS, MarketStream
from .models import Candle, Profile
from .strategy import StrategyState
from .telegram_bot import build_application
from .profile import ProfileState, parse_define_datetime
from .results import record, resolve, summary
from .state import BotState
from .timeframes import INTERVALS_MS, MINUTE_MS, parse_strategy_timeframe


TIMEFRAMES = (("5m", 5), ("15m", 15), ("1h", 60), ("4h", 240))
LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
DEDICATED_LOG_FORMAT = "%(asctime)s %(message)s"


def configure_logging(level: str, log_file: str, status_file: str = "", cross_file: str = "") -> None:
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(level=numeric_level, format=LOG_FORMAT)
    root = logging.getLogger()
    root.setLevel(numeric_level)
    # httpx logs every request URL at INFO, and Telegram's carry the bot token.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    _add_file_handler(root, log_file, LOG_FORMAT)
    # Each dedicated file holds only its own lines; they still reach bot.log and the console.
    _add_file_handler(logging.getLogger(STATUS_LOGGER), status_file, DEDICATED_LOG_FORMAT)
    _add_file_handler(logging.getLogger(CROSS_LOGGER), cross_file, DEDICATED_LOG_FORMAT)


def _add_file_handler(logger: logging.Logger, log_file: str, log_format: str) -> None:
    if not log_file:
        return
    path = Path(log_file).absolute()
    # Already written there, by this logger or through propagation to the root one.
    if any(
        getattr(handler, "baseFilename", None) == str(path)
        for handler in [*logger.handlers, *logging.getLogger().handlers]
    ):
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            path,
            maxBytes=5 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
    except OSError as exc:
        # E.g. logs/ created as root by Docker: keep running with console logs only.
        logging.getLogger(__name__).warning(
            "No se pudo abrir el archivo de log %s (%s); se registrará solo en consola", path, exc
        )
        return
    handler.setFormatter(logging.Formatter(log_format))
    logger.addHandler(handler)


async def extend_history(
    history: list[Candle],
    candle: Candle,
    window: int,
    interval_ms: int,
    load_since: Callable[[int], Awaitable[list[Candle]]],
) -> list[Candle]:
    """Append a closed live candle, reloading the window by REST when it doesn't follow the last one.

    That happens at startup (empty history) and after a candle was lost, so RSI,
    divergences and EMA always run over `window` continuous candles instead of
    warming up from scratch. If REST fails, keep what we have.
    """
    minutes = interval_ms // MINUTE_MS
    if not history or candle.timestamp - history[-1].timestamp != interval_ms:
        try:
            loaded = await load_since(candle.timestamp - (window - 1) * interval_ms)
        except NETWORK_ERRORS as exc:
            logging.getLogger(__name__).warning("No se pudo recargar el histórico de %s min: %s", minutes, exc)
        else:
            # The live candle wins over a REST copy of the same hour.
            history = [item for item in loaded if item.timestamp < candle.timestamp]
            logging.getLogger(__name__).info("Histórico de %s min recargado: %s velas", minutes, len(history))
    return [*history, candle][-window:]


def rebuild_touches(strategy: StrategyState, candles: list[Candle], profile_state: ProfileState) -> None:
    """Replay past closed candles so the strategy keeps the touches it would have if the bot had never stopped.

    Each candle sees the profile available when it opened, as in the live loop.
    Events and signals of the replay are dropped: they are already late.
    """
    strategy.reset()
    profiles: dict[int, Profile | None] = {}
    for end, candle in enumerate(candles, start=1):
        bucket = candle.timestamp // INTERVALS_MS["4h"]
        if bucket not in profiles:
            profiles[bucket] = profile_state.at(candle.timestamp)
        if profiles[bucket]:
            strategy.update(candles[:end], profiles[bucket])
    logging.getLogger(__name__).info(
        "Toques de HVN reconstruidos con %s velas de %s: %s activos",
        len(candles), strategy.timeframe, len(strategy.active_touches),
    )


def can_define_profile(chat_id: int | None, allowed_chats: tuple[int, ...]) -> bool:
    """Only configured chats may replace the profile; with none configured, nobody can."""
    return chat_id is not None and chat_id in allowed_chats


async def run() -> None:
    config = settings()
    configure_logging(config.log_level, config.log_file, config.status_log_file, config.cross_log_file)
    logger = logging.getLogger(__name__)
    alerts = AlertService(None, config.chat_ids, config.cooldown_minutes)
    stream = MarketStream(config.provider, config.symbol)
    state = BotState(config.state_file)
    # Tolerate up to 10% missing minutes (e.g. a reconnection) before discarding a candle.
    aggregators = {timeframe: CandleAggregator(size, max_missing=size // 10) for timeframe, size in TIMEFRAMES}
    histories: dict[str, list] = defaultdict(list)
    profile_state = ProfileState(
        config.profile_rows,
        config.profile_value_area,
        config.profile_hvn_count,
        config.profile_refresh_hours,
    )
    def new_strategy(timeframe: str) -> StrategyState:
        return StrategyState(
            period=config.rsi_period,
            ema_period=config.ema_period,
            touch_expiry=config.touch_expiry_bars,
            zone_pct=config.hvn_zone_pct,
            risk_reward=config.risk_reward,
            divergence_quality=config.rsi_divergence_quality,
            divergence_wait_confirmation=config.rsi_divergence_wait_confirmation,
            timeframe=timeframe,
        )

    # Replaced as a whole by /temporalidad, so pending contexts never mix timeframes.
    active = {"strategy": new_strategy(state.timeframe or config.strategy_timeframe)}
    logger.info(
        "Estrategia: velas %s, zona HVN ±%s%%, toque vigente %s velas, RSI(%s), EMA(%s), TP %sR",
        active["strategy"].timeframe,
        config.hvn_zone_pct,
        config.touch_expiry_bars,
        config.rsi_period,
        config.ema_period,
        config.risk_reward,
    )
    latest_price = {"value": None}

    def status_text() -> str:
        price = latest_price["value"]
        provider = stream.provider
        current = f"Proveedor: {provider}\nSímbolo: {config.symbol}\n"
        current += f"Temporalidad de alertas: {active['strategy'].timeframe}\n"
        current += f"Último precio: {price:,.2f}\n" if price else "Esperando datos...\n"
        current += profile_state.description(config.timezone)
        if profile_state.profile:
            profile = profile_state.profile
            hvns = ", ".join(f"{level:,.2f}" for level in profile.hvns)
            current += (
                f"\nHVN principales ({len(profile.hvns)}): {hvns}"
                f"\nPOC: {profile.poc:,.2f}"
                f"\nVAL (inicio del área de valor): {profile.val:,.2f}"
                f"\nVAH (final del área de valor): {profile.vah:,.2f}"
            )
        return current

    def use_profile(start_ms: int, candles: list[Candle]) -> None:
        profile_state.replace(start_ms, candles)
        active["strategy"].reset()
        histories["4h"] = candles[-config.profile_window :]
        logger.info("Volume Profile definido desde %s con %s velas 4h", start_ms, len(candles))

    async def restore_profile() -> None:
        """Reload the profile of the last /define after a restart."""
        if profile_state.profile or state.profile_start_ms is None:
            return
        try:
            candles = await stream.four_hour_history(state.profile_start_ms)
        except NETWORK_ERRORS as exc:
            logger.warning("No se pudo restaurar el Volume Profile: %s; se reintenta con la próxima vela", exc)
            return
        # A /define may have finished during the download, and it wins.
        if candles and not profile_state.profile:
            use_profile(state.profile_start_ms, candles)

    async def stats_text() -> str:
        note = ""
        try:
            await resolve(state.signals, stream.history)
        except NETWORK_ERRORS as exc:
            logger.warning("No se pudieron actualizar los resultados: %s", exc)
            note = "\nNo se pudo consultar el exchange: puede haber resultados sin actualizar."
        state.save()
        return summary(state.signals, config.fee_maker_pct, config.fee_taker_pct) + note

    async def define_profile(args: list[str], chat_id: int | None) -> str:
        if not config.chat_ids:
            return "Configura TELEGRAM_CHAT_IDS para poder usar /define."
        if not can_define_profile(chat_id, config.chat_ids):
            return "No tienes permiso para modificar el Volume Profile."
        if len(args) != 2:
            raise ValueError("Usa: /define 22:00 26/10/26")
        start_ms = parse_define_datetime(args[0], args[1], config.timezone)
        candles = await stream.four_hour_history(start_ms)
        if not candles:
            raise ValueError("No hay velas 4h cerradas disponibles desde esa fecha.")
        use_profile(start_ms, candles)
        state.profile_start_ms = start_ms
        state.save()
        profile = profile_state.profile
        return f"Volume Profile definido desde {args[0]} {args[1]} y reemplazado correctamente.\nVelas 4h cargadas: {len(candles)}\nHVN considerados: {len(profile.hvns) if profile else 0}\nSe actualizará cada {config.profile_refresh_hours}h."

    async def choose_timeframe(args: list[str], chat_id: int | None) -> str:
        current = active["strategy"].timeframe
        if not args:
            return f"Temporalidad de las alertas: {current}. Cámbiala con /temporalidad 1h, /temporalidad 15m o /temporalidad 5m."
        if not config.chat_ids:
            return "Configura TELEGRAM_CHAT_IDS para poder usar /temporalidad."
        if not can_define_profile(chat_id, config.chat_ids):
            return "No tienes permiso para cambiar la temporalidad."
        timeframe = parse_strategy_timeframe(args[0])
        if timeframe == current:
            return f"Las alertas ya usan velas de {timeframe}."
        active["strategy"] = new_strategy(timeframe)
        state.timeframe = timeframe
        state.save()
        logger.info("Temporalidad de alertas cambiada de %s a %s", current, timeframe)
        return (
            f"Temporalidad cambiada a {timeframe}; se conserva al reiniciar. "
            f"Al cerrar la próxima vela de {timeframe} se carga su histórico y se reconstruyen los toques de HVN activos; "
            "desde ahí se evalúa cada cierre."
        )

    application = (
        build_application(
            config.telegram_token, alerts, status_text, define_profile, choose_timeframe, stats_text, config.ema_period
        )
        if config.telegram_token
        else None
    )
    await restore_profile()
    if application:
        alerts.bot = application.bot
        await application.initialize()
        await application.start()
        await application.updater.start_polling()
        logger.info("Telegram iniciado; chats permitidos: %s", config.chat_ids)
    else:
        logger.warning("TELEGRAM_BOT_TOKEN vacío: las alertas solo aparecerán en logs")

    try:
        async for candle in stream.candles():
            latest_price["value"] = candle.close
            await restore_profile()
            strategy = active["strategy"]
            candle_closed = False
            closed_4h = None
            for timeframe, aggregator in aggregators.items():
                aggregate = aggregator.add(candle)
                if aggregate is None:
                    continue
                if timeframe == strategy.timeframe:
                    histories[timeframe] = await extend_history(
                        histories[timeframe],
                        aggregate,
                        config.profile_window,
                        strategy.interval_ms,
                        lambda start_ms: stream.history(start_ms, strategy.timeframe),
                    )
                    candle_closed = True
                if timeframe == "4h":
                    histories["4h"].append(aggregate)
                    histories["4h"] = histories["4h"][-config.profile_window :]
                    closed_4h = aggregate
            # Evaluate the just-closed strategy candle with the profile available before its close.
            # A 4h candle closes at the same instant, so its refresh is applied afterwards
            # to avoid using the evaluated candle's own data to define HVN levels.
            update = None
            if candle_closed and profile_state.profile:
                history = histories[strategy.timeframe]
                # After a restart, /define, /temporalidad or a gap the strategy hasn't seen the previous candle.
                if len(history) > 1 and strategy.last_bar_timestamp != history[-2].timestamp:
                    rebuild_touches(strategy, history[:-1], profile_state)
                update = strategy.update(history, profile_state.profile)
            if candle_closed:
                log_closed_candle(
                    histories[strategy.timeframe],
                    strategy,
                    stream.provider,
                    profile_state.profile,
                    update,
                )
            if closed_4h is not None:
                refreshed = profile_state.add(closed_4h)
                if refreshed:
                    logger.info("Volume Profile ampliado a la derecha: bloque de %sh", config.profile_refresh_hours)
            if update:
                for event in update.events:
                    if event.kind == "hvn_touch":
                        closed_at = datetime.fromtimestamp(
                            event.timestamp / 1000, timezone.utc
                        ).strftime("%Y-%m-%d %H:%M UTC")
                        logger.info(
                            "Toque de HVN detectado (%s, %s): precio %.2f, cierre %s | %s",
                            event.direction,
                            event.timeframe,
                            event.price,
                            closed_at,
                            event.reason,
                        )
                    await alerts.send_event(event)
                if update.signal:
                    state.signals.append(record(update.signal))
                    state.save()
                    await alerts.send(update.signal)
    finally:
        if application:
            await application.updater.stop()
            await application.stop()
            await application.shutdown()
