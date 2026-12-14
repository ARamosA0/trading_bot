# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Proyecto

Bot de **solo alertas** para BTC/USDT en Telegram (Python 3.12, `aiohttp`, `python-telegram-bot`, `python-dotenv`). El exchange del usuario es **Bitget**: el bot consume sus datos públicos (Binance solo si se elige a mano con `MARKET_PROVIDER=binance`). Evalúa la estrategia HVN + divergencia RSI + cruce EMA15 de la skill `estrategia-hvn-rsi-ema` sobre velas cerradas de 15m, 5m o 1h, y usa un Volume Profile construido con velas 4h. Cada señal sugiere una orden pendiente (entrada, SL, TP) que el usuario coloca a mano. El README (en español) es la documentación operativa; `docs/plan-bot-trading-telegram.md` es la propuesta inicial e incluye fases de trading que **no** forman parte del alcance.

Textos para el usuario (Telegram, logs, README) en español; identificadores y comentarios del código en inglés.

## Restricciones

- Solo alertas: nunca implementes órdenes, balances, retiros, posiciones ni apalancamiento, ni pidas o agregues API keys de exchanges.
- No leas ni muestres `.env`: contiene el token de Telegram. Usa `.env.example` como referencia.
- Ejecutar `python -m app` o `docker compose up` con el `.env` real envía mensajes a chats reales de Telegram.
- Solo velas cerradas y sin look-ahead: una evaluación solo puede usar información disponible antes del cierre de la vela evaluada.
- No relajes la secuencia de la estrategia (toque → divergencia → cruce EMA) sin documentarlo en el README y añadir tests.
- Antes de cambiar algo que dependa de la API de Bitget o Binance, verifica el comportamiento contra la API real o su documentación oficial; los fakes de los tests replican lo observado.

## Comandos

`pytest` no está en `requirements.txt`; instálalo aparte:

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt pytest

python -m pytest -q -W error                                   # suite completa (sin red)
python -m pytest tests/test_strategy.py -q                     # un archivo
python -m pytest "tests/test_market.py::test_four_hour_history_loads_from_bitget" -q   # un test
```

Si `.pytest_cache/` pertenece a root (creado desde Docker), añade `-p no:cacheprovider`. No hay linter ni type checker configurados.

```bash
docker compose up -d --build        # ejecutar 24/7 (restart: unless-stopped)
docker compose logs -f bot
tail -f logs/bot.log logs/status.log logs/cruces.log
python -m app                       # local, fuera de Docker
python -m app.backtest --ltf 5m --dias 365   # backtest; no usa Telegram
python -m app.check                 # ¿se llega a Bitget y Telegram desde aquí? no envía mensajes
```

## Arquitectura

Flujo en `app/main.py:run()`, un solo proceso asíncrono:

1. **Datos** (`app/market.py`): `MarketStream.candles()` emite velas 1m cerradas por WebSocket. Bitget exige un `"ping"` de texto cada ~25 s (los pings de protocolo no cuentan; sin él cierra a los ~130 s). Ante un error de red reconecta al mismo exchange con backoff (1–60 s); nunca cambia de exchange solo, porque mezclar precios de otro exchange con el perfil de Bitget da toques falsos.
2. **Agregación** (`app/candles.py`): un `CandleAggregator` por temporalidad (`TIMEFRAMES` = 5m, 15m, 1h, 4h) construye velas a partir de las de 1m, tolera hasta un 10 % de minutos faltantes (redondeado hacia abajo: ninguno en 5m) y descarta el bucket parcial del arranque.
3. **Histórico**: al cerrar una vela de la temporalidad activa, `extend_history` la añade; si el histórico está vacío o hay un hueco, recarga por REST (`MarketStream.history`) las últimas `VOLUME_PROFILE_WINDOW` velas, para que el RSI coincida con TradingView desde la primera evaluación.
4. **Estrategia** (`app/strategy.py`, pura y sin efectos): `StrategyState.update()` trabaja sobre la cola continua de velas y replica `run()` de `scripts/core.py` de la skill `estrategia-hvn-rsi-ema`. Con los mismos HVN da los mismos setups, con entrada, SL y TP idénticos (verificado el 2026-12-11 con 60 días de Bitget en 15m y 5m).
   - Toque (`detect_hvn_touch`): el rango de la vela entra en la zona `HVN ± HVN_ZONE_PCT` % y la vela anterior cerró fuera. Si cerró por encima, es soporte y el setup es `alcista`/COMPRA; si cerró por debajo, es resistencia y el setup es `bajista`/VENTA. El color no importa. El toque vive `TOUCH_EXPIRY_BARS` velas y se cancela con un cierre más de un 2 % al otro lado del HVN.
   - Divergencia (`touch_divergence`): se evalúa en la vela del cruce con la EMA. El segundo extremo es el mínimo o máximo desde el toque; el primero, el swing confirmado (3 velas a cada lado) más reciente, entre 4 y 40 velas antes. Se exige al menos 1 punto de RSI. Si ese swing no diverge, no se prueban otros más viejos.
   - Gatillo: el cierre cruza la EMA(15) en la dirección del setup, en una vela posterior al toque. `pending_order` calcula la entrada (la EMA), el SL (el segundo extremo de la divergencia) y el TP (`RISK_REWARD`·riesgo), y descarta los riesgos menores al 0.05 %. Cada toque da una sola `Signal`.
   - Avisos parciales (`MarketEvent`): `hvn_touch`, `touch_divergence` (una vez por toque, con la EMA que falta romper) y `rsi_divergence`. Este último viene del port del indicador de TradingView, es solo informativo y no entra en la señal.
   - `StrategyUpdate.note` explica por qué un cruce no dio señal (se escribe en `cruces.log`).
5. **Orden anti look-ahead**: la vela de la estrategia se evalúa con el perfil vigente *antes* de aplicar la vela 4h que cierra en el mismo instante; el refresco del perfil se aplica después.
6. **Logs dedicados** (`app/journal.py`): `log_closed_candle` escribe en los loggers `app.status` (una línea por vela evaluada) y `app.cruces` (cada cruce EMA, con señal o con el motivo de que no la haya). Esas líneas también se propagan a `bot.log` y a la consola. Si `logs/` no se puede escribir, el log a archivo cae a solo consola.
7. **Estado** (`app/state.py`): `BotState` guarda en `STATE_FILE` (`data/state.json`, escritura atómica) el inicio de `/define`, la temporalidad de `/temporalidad` (manda sobre `STRATEGY_TIMEFRAME`) y las señales. Los toques activos no se guardan: cuando la estrategia no ha visto la vela anterior (arranque, `/define`, `/temporalidad` o hueco), `rebuild_touches` repasa el histórico con `ProfileState.at()`, que solo usa velas 4h ya cerradas al abrir cada vela, y descarta esos avisos.
8. **Resultados** (`app/results.py`, puro): cada `Signal` se registra antes de enviarla. `/stats` descarga las velas posteriores y `order_status` decide el resultado con las reglas de `simulate_order` de la skill (verificado el 2026-12-14: 75/75 iguales). No hay seguimiento en vivo. El R neto usa `FEE_MAKER_PCT`/`FEE_TAKER_PCT`.
9. **Alertas** (`app/alerts.py`): cooldown por clave `tipo:dirección:temporalidad`. Los errores de Telegram se capturan por chat para que el bucle nunca se caiga.

**Backtest** (`app/backtest.py`): `replay` pasa velas históricas por el mismo `StrategyState`, `ProfileState.at()` y `order_status` que el bot, con los parámetros de `settings()`. Úsalo para medir cualquier cambio de reglas, y exige que gane en las dos mitades del periodo. No uses `scan.py backtest --exchange bitget` de la skill: pierde más de la mitad de las velas (verificado el 2026-12-14).

**Despliegue**: un Droplet de DigitalOcean con el mismo `docker compose` (pasos en el README). La región debe estar fuera de los países prohibidos por Bitget; `app/check.py` comprueba desde ahí la conexión con Bitget y Telegram. `data/` del Droplet es la copia buena: no la sobrescribas con la local.

**Temporalidad** (`app/timeframes.py`): `STRATEGY_TIMEFRAME` (`1h`, `15m` o `5m`) fija el valor inicial; `/temporalidad` lo cambia en caliente reemplazando el `StrategyState` completo (`active["strategy"]`), así los toques activos nunca mezclan temporalidades. Todos los parámetros se cuentan en velas de la temporalidad activa.

**Volume Profile** (`app/profile.py`, `app/indicators/volume_profile.py`):
- `/define HH:MM DD/MM/YY` (en `TIMEZONE`, por defecto `America/Lima`) carga velas 4h cerradas por REST y reemplaza el perfil solo si la descarga es válida. Después el perfil crece con cada vela 4h cerrada.
- Usa 500 filas y un área de valor del 70 %. El volumen de cada vela se reparte uniformemente sobre su rango low-high, como en el fallback de `docs/VP_indicator.txt`.
- Los HVN son los picos locales de volumen que superan la media de todos los picos, como máximo `VOLUME_PROFILE_HVN_COUNT` (10). Una meseta cuenta una sola vez, en su centro.
- Solo se guarda el inicio del perfil (`BotState.profile_start_ms`). Al arrancar, `restore_profile` descarga otra vez sus velas 4h y reintenta con cada vela de 1m si falla.

**Indicadores** (`app/indicators/`): el RSI de Wilder replica `ta.rsi` de TradingView, y `rsi_divergence` es un port determinista de `docs/RSI_Indicator_code_from_tv.txt` (modos `strict`/`normal`). Cambios en ellos deben mantener esa equivalencia.

**Acceso**: `/define` y el cambio con `/temporalidad` solo se aceptan desde chats de `TELEGRAM_CHAT_IDS` (`can_define_profile`); si la variable está vacía, quedan deshabilitados.

## Particularidades de las APIs (verificadas en vivo)

- Bitget REST: las granularidades son en minúsculas (`1h`, `4h`; `4H` devuelve el error 400171) y los minutos se escriben `5min`/`15min` (rechaza `5m`/`15m`). Binance usa `5m`/`15m` (rechaza `5min`/`15min`). El mapeo está en `BITGET_GRANULARITIES`.
- Bitget: usa `/history-candles` (requiere `endTime` y `limit` ≤ 200, y devuelve velas ya cerradas en `endTime`), paginando hacia atrás con `end = oldest`. `/candles` devuelve vacío sin error más allá de ~8 meses.
- Binance `klines` incluye la vela en curso; `_closed()` la filtra.
- `MarketStream.history()` no cambia de exchange: si Bitget falla, el error sube (`extend_history` conserva lo que tiene y `/define` responde con error). Un timeframe desconocido lanza `ValueError` antes de pedir nada.

## Convenciones

- Configuración solo por variables de entorno en `app/config.py` (`settings()`). Un ajuste nuevo va en `Settings`, en `.env.example` y en el bloque de variables del README.
- `app.config` ejecuta `load_dotenv()` al importarse, así que el `.env` real entra en los tests: usa `monkeypatch.setenv`/`delenv` al probar valores por defecto.
- Los tests de estrategia sustituyen `app.strategy.detect_hvn_touch` (devuelve una lista de `HvnTouch`), `touch_divergence`, `rsi_divergence` y `ema_cross` por su ruta de módulo. Los fakes deben aceptar `**kwargs`, porque `detect_hvn_touch` recibe `interval_ms=` y `zone_pct=`. `test_real_indicators_give_a_buy_signal_after_a_support_touch` recorre el flujo completo sin fakes.
- Si cambias una regla de la estrategia, cámbiala también en la skill (o documenta la diferencia en el README) para que la skill siga describiendo al bot.
- Los fakes REST y WebSocket de `tests/test_market.py` modelan el comportamiento real de cada API. Si la API real se comporta distinto, actualiza primero el fake.
- `tests/test_restart.py` ejecuta `run()` completo con el exchange y Telegram simulados: úsalo para probar lo que cruza un reinicio.
- El logger `httpx` queda en `WARNING` porque a nivel `INFO` escribe la URL de Telegram, que contiene el token. No lo bajes.
- Los tests de logging deben restaurar los handlers del logger raíz y de `app.status`/`app.cruces`.
- Actualiza el README cuando cambie el comportamiento operativo.
