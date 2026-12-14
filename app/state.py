"""What must survive a restart, in one JSON file: the /define start, the timeframe and the signals."""

import json
import logging
from contextlib import suppress
from pathlib import Path

LOGGER = logging.getLogger(__name__)


class BotState:
    def __init__(self, path: str):
        self.path = Path(path)
        self.profile_start_ms: int | None = None
        self.timeframe: str | None = None  # set by /temporalidad; None uses STRATEGY_TIMEFRAME
        self.signals: list[dict] = []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError) as exc:
            backup = self.path.with_suffix(".bak")
            LOGGER.error("No se pudo leer %s (%s); se empieza de cero y el archivo queda en %s", path, exc, backup)
            with suppress(OSError):  # keep it: the next save would overwrite the recorded signals
                self.path.replace(backup)
            return
        self.profile_start_ms = data.get("profile_start_ms")
        self.timeframe = data.get("timeframe")
        self.signals = data.get("signals", [])

    def save(self) -> None:
        data = {"profile_start_ms": self.profile_start_ms, "timeframe": self.timeframe, "signals": self.signals}
        temporary = self.path.with_suffix(".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(json.dumps(data, indent=2), encoding="utf-8")
            temporary.replace(self.path)  # atomic: a power cut leaves the old file or the new one
        except OSError as exc:
            LOGGER.error("No se pudo guardar el estado en %s (%s); se perderá al reiniciar", self.path, exc)
