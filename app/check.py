"""Can the bot work from this machine? python -m app.check. It sends no messages."""

import asyncio
import time

import aiohttp
from telegram import Bot
from telegram.error import InvalidToken

from .config import Settings, settings
from .market import BITGET_WS_URL, MarketStream


async def _history(config: Settings) -> None:
    hour_ago = int(time.time() * 1000) - 60 * 60 * 1000
    if not await MarketStream(config.provider, config.symbol).history(hour_ago, "5m"):
        raise ValueError("no devolvió velas")


async def _websocket(config: Settings) -> None:
    async with aiohttp.ClientSession() as session, session.ws_connect(BITGET_WS_URL) as ws:
        await ws.send_str("ping")
        if (reply := await ws.receive_str()) != "pong":
            raise ValueError(f"respondió {reply!r}")


async def _telegram(config: Settings) -> None:
    try:
        async with Bot(config.telegram_token):  # calls getMe
            pass
    except InvalidToken:
        # Its message carries the token.
        raise ValueError("el token falta o no es válido") from None


async def run(config: Settings) -> bool:
    checks = {f"Histórico de {config.provider}": _history, "Telegram": _telegram}
    if config.provider == "bitget":
        checks["WebSocket de bitget"] = _websocket
    works = True
    for name, check in checks.items():
        try:
            await asyncio.wait_for(check(config), timeout=10)
        except Exception as exc:
            works = False
            print(f"FALLA  {name}: {exc!r}")
        else:
            print(f"OK     {name}")
    return works


if __name__ == "__main__":
    raise SystemExit(0 if asyncio.run(run(settings())) else 1)
