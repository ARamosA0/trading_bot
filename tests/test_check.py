import asyncio

import pytest
from telegram.error import InvalidToken

from app import check
from app.config import settings


async def works(config):
    pass


@pytest.fixture
def config(monkeypatch):
    monkeypatch.setenv("MARKET_PROVIDER", "bitget")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:SECRETO")
    for name in ("_history", "_websocket", "_telegram"):
        monkeypatch.setattr(check, name, works)
    return settings()


def test_everything_reachable(config, capsys):
    assert asyncio.run(check.run(config))
    assert capsys.readouterr().out.count("OK") == 3


def test_one_failure_is_reported_and_the_rest_are_still_checked(config, capsys, monkeypatch):
    async def blocked(config):
        raise ValueError("403 Forbidden")

    monkeypatch.setattr(check, "_history", blocked)

    assert not asyncio.run(check.run(config))
    output = capsys.readouterr().out
    assert "FALLA  Histórico de bitget: ValueError('403 Forbidden')" in output
    assert output.count("OK") == 2


def test_rejected_token_is_not_printed(monkeypatch, capsys):
    class RejectedBot:
        def __init__(self, token):
            raise InvalidToken(f"The token `{token}` was rejected by the server.")

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:SECRETO")
    monkeypatch.setattr(check, "Bot", RejectedBot)
    monkeypatch.setattr(check, "_history", works)
    monkeypatch.setattr(check, "_websocket", works)

    assert not asyncio.run(check.run(settings()))
    assert "SECRETO" not in capsys.readouterr().out
