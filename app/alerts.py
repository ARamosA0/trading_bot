import logging
import time
from datetime import datetime, timezone

from telegram import Bot
from telegram.error import TelegramError

from .models import MarketEvent, Signal
from .strategy import ACTIONS

LOGGER = logging.getLogger(__name__)


class AlertService:
    def __init__(self, bot: Bot | None, chat_ids: tuple[int, ...], cooldown_minutes: int):
        self.bot = bot
        self.chat_ids = chat_ids
        self.cooldown = cooldown_minutes * 60
        self.last_sent: dict[str, float] = {}
        self.last_signal: Signal | None = None

    async def send(self, signal: Signal) -> None:
        self.last_signal = signal
        key = f"signal:{signal.direction}:{signal.timeframe}"
        order = "buy limit" if signal.direction == "COMPRA" else "sell limit"
        text = (
            f"🚨 *{signal.direction}* — BTC/USDT ({signal.timeframe})\n"
            f"Cierre: `{_utc(signal.timestamp)}`\n\n"
            f"Orden pendiente sugerida: *{order}*\n"
            f"Entrada (EMA en el cruce): `{signal.entry:,.2f}`\n"
            f"SL (extremo de la divergencia): `{signal.stop_loss:,.2f}`\n"
            f"TP ({signal.risk_reward:g}R): `{signal.take_profit:,.2f}`\n"
            f"Riesgo: `{signal.risk_pct:.2f}%`\n"
            f"Cancélala si no se llena antes de `{_utc(signal.valid_until)}` o si el precio llega al TP sin llenarla.\n\n"
            f"HVN: `{signal.hvn:,.2f}` | Cierre de la vela: `{signal.price:,.2f}` | RSI: `{signal.rsi:.2f}`\n"
            f"Motivo: {signal.reason}\n\n_Solo alerta informativa; el bot no envía órdenes._"
        )
        await self._deliver(key, text)

    async def send_event(self, event: MarketEvent) -> None:
        key = f"event:{event.kind}:{event.direction}:{event.timeframe}"
        title = {
            "hvn_touch": "Toque de HVN",
            "touch_divergence": "Divergencia tras el toque de HVN",
            "rsi_divergence": "Divergencia RSI (indicador TradingView)",
        }.get(event.kind, "Evento de mercado")
        if event.kind in {"hvn_touch", "touch_divergence"}:
            direction = f"Setup buscado: `{ACTIONS.get(event.direction, event.direction)}`"
        else:
            direction = f"Dirección: `{event.direction}`"
        rsi_text = f"{event.rsi:.2f}" if event.rsi is not None else "N/D"
        text = (
            f"ℹ️ *{title}* — BTC/USDT ({event.timeframe})\n"
            f"{direction}\nCierre: `{_utc(event.timestamp)}`\n"
            f"Precio: `{event.price:,.2f}` | RSI: `{rsi_text}`\n"
            f"POC: `{event.profile.poc:,.2f}` | VAL: `{event.profile.val:,.2f}` | VAH: `{event.profile.vah:,.2f}`\n"
            f"Motivo: {event.reason}\n\n_Evento informativo; no ejecuta operaciones._"
        )
        await self._deliver(key, text)

    async def _deliver(self, key: str, text: str) -> None:
        now = time.time()
        if now - self.last_sent.get(key, 0) < self.cooldown:
            return
        self.last_sent[key] = now
        if not self.bot or not self.chat_ids:
            LOGGER.info("Alerta sin Telegram: %s", text.replace("*", ""))
            return
        for chat_id in self.chat_ids:
            # A Telegram failure must not stop the market loop or the other chats.
            try:
                await self.bot.send_message(chat_id=chat_id, text=text, parse_mode="Markdown")
            except TelegramError as exc:
                LOGGER.error("No se pudo enviar la alerta al chat %s: %s", chat_id, exc)


def _utc(timestamp_ms: int) -> str:
    return datetime.fromtimestamp(timestamp_ms / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
