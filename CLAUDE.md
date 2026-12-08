# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Proyecto

Bot de **solo alertas** para BTC/USDT en Telegram (Python 3.12, `aiohttp`, `python-telegram-bot`, `python-dotenv`). Consume datos públicos de Bitget (preferido) o Binance (fallback), evalúa una estrategia HVN + divergencia RSI + cruce EMA sobre velas cerradas de 1h, 15m o 5m, y usa un Volume Profile construido con velas 4h. El README (en español) es la documentación operativa; `docs/plan-bot-trading-telegram.md` es la propuesta inicial e incluye fases de trading que **no** forman parte del alcance.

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
```

## Arquitectura

Flujo en `app/main.py:run()`, un solo proceso asíncrono:

1. **Datos** (`app/market.py`): `MarketStream.candles()` emite velas 1m cerradas por WebSocket. Bitget exige un `"ping"` de texto cada ~25 s (los pings de protocolo no cuentan; sin él cierra a los ~130 s). Ante un error de red el stream cambia a Binance de forma permanente.
2. **Agregación** (`app/candles.py`): un `CandleAggregator` por temporalidad (`TIMEFRAMES` = 5m, 15m, 1h, 4h) construye velas a partir de las de 1m, tolera hasta un 10 % de minutos faltantes (redondeado hacia abajo: ninguno en 5m) y descarta el bucket parcial del arranque.
3. **Histórico**: al cerrar una vela de la temporalidad activa, `extend_history` la añade; si el histórico está vacío o hay un hueco, recarga por REST (`MarketStream.history`) las últimas `VOLUME_PROFILE_WINDOW` velas, para que el RSI coincida con TradingView desde la primera evaluación.
4. **Estrategia** (`app/strategy.py`, pura y sin efectos): `StrategyState.update()` trabaja sobre la cola continua de velas.
   - Un toque de HVN se mide con la mecha y según el color de la vela (`detect_hvn_touch`): una vela alcista que abre por debajo de un HVN y cuyo máximo llega a él, o una bajista que abre por encima y cuyo mínimo llega a él. El cierre puede quedar a cualquier lado, y las mechas en contra del color no cuentan. El toque alcista espera un movimiento bajista, y viceversa.
   - Después debe llegar una divergencia RSI en la dirección esperada y luego un cruce del cierre con EMA(15) en esa misma dirección, todo dentro de `SIGNAL_CONTEXT_WINDOW` velas. Entonces se genera la `Signal` (`COMPRA` o `VENTA`).
   - El toque y la divergencia también se envían como avisos parciales (`MarketEvent`). Los contextos pendientes se consumen una sola vez.
5. **Orden anti look-ahead**: la vela de la estrategia se evalúa con el perfil vigente *antes* de aplicar la vela 4h que cierra en el mismo instante; el refresco del perfil se aplica después.
6. **Logs dedicados** (`app/journal.py`): `log_closed_candle` escribe en los loggers `app.status` (una línea por vela evaluada) y `app.cruces` (cada cruce EMA, con señal o con el motivo de que no la haya). Esas líneas también se propagan a `bot.log` y a la consola. Si `logs/` no se puede escribir, el log a archivo cae a solo consola.
7. **Alertas** (`app/alerts.py`): cooldown por clave `tipo:dirección:temporalidad`. Los errores de Telegram se capturan por chat para que el bucle nunca se caiga.

**Temporalidad** (`app/timeframes.py`): `STRATEGY_TIMEFRAME` (`1h`, `15m` o `5m`) fija el valor inicial; `/temporalidad` lo cambia en caliente reemplazando el `StrategyState` completo (`active["strategy"]`), así los contextos pendientes nunca mezclan temporalidades. Todos los parámetros se cuentan en velas de la temporalidad activa.

**Volume Profile** (`app/profile.py`, `app/indicators/volume_profile.py`):
- `/define HH:MM DD/MM/YY` (en `TIMEZONE`, por defecto `America/Lima`) carga velas 4h cerradas por REST y reemplaza el perfil solo si la descarga es válida. Después el perfil crece con cada vela 4h cerrada.
- Usa 500 filas y un área de valor del 70 %. El volumen de cada vela se reparte uniformemente sobre su rango low-high, como en el fallback de `docs/VP_indicator.txt`.
- Los HVN son los picos locales de volumen que superan la media de todos los picos, como máximo `VOLUME_PROFILE_HVN_COUNT` (10). Una meseta cuenta una sola vez, en su centro.
- El perfil vive solo en memoria: tras reiniciar hay que volver a ejecutar `/define`.

**Indicadores** (`app/indicators/`): el RSI de Wilder replica `ta.rsi` de TradingView, y `rsi_divergence` es un port determinista de `docs/RSI_Indicator_code_from_tv.txt` (modos `strict`/`normal`). Cambios en ellos deben mantener esa equivalencia.

**Acceso**: `/define` y el cambio con `/temporalidad` solo se aceptan desde chats de `TELEGRAM_CHAT_IDS` (`can_define_profile`); si la variable está vacía, quedan deshabilitados.

## Particularidades de las APIs (verificadas en vivo)

- Bitget REST: las granularidades son en minúsculas (`1h`, `4h`; `4H` devuelve el error 400171) y los minutos se escriben `5min`/`15min` (rechaza `5m`/`15m`). Binance usa `5m`/`15m` (rechaza `5min`/`15min`). El mapeo está en `BITGET_GRANULARITIES`.
- Bitget: usa `/history-candles` (requiere `endTime` y `limit` ≤ 200, y devuelve velas ya cerradas en `endTime`), paginando hacia atrás con `end = oldest`. `/candles` devuelve vacío sin error más allá de ~8 meses.
- Binance `klines` incluye la vela en curso; `_closed()` la filtra.
- `MarketStream.history()` cambia de Bitget a Binance ante `NETWORK_ERRORS`. Un timeframe desconocido lanza `ValueError` antes del `try`, para que un bug no parezca una caída de Bitget.

## Convenciones

- Configuración solo por variables de entorno en `app/config.py` (`settings()`). Un ajuste nuevo va en `Settings`, en `.env.example` y en el bloque de variables del README.
- `app.config` ejecuta `load_dotenv()` al importarse, así que el `.env` real entra en los tests: usa `monkeypatch.setenv`/`delenv` al probar valores por defecto.
- Los tests de estrategia sustituyen `app.strategy.detect_hvn_touch`, `rsi_divergence` y `ema_cross` por su ruta de módulo. Los fakes deben aceptar `**kwargs`, porque `detect_hvn_touch` recibe `interval_ms=`.
- Los fakes REST y WebSocket de `tests/test_market.py` modelan el comportamiento real de cada API. Si la API real se comporta distinto, actualiza primero el fake.
- Los tests de logging deben restaurar los handlers del logger raíz y de `app.status`/`app.cruces`.
- Actualiza el README cuando cambie el comportamiento operativo.
