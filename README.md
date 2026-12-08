# BTC/USDT Telegram Alerts

Bot de alertas (sin trading) que consume datos públicos de Bitget, detecta toques de HVN y divergencias RSI en velas de 1h, 15m o 5m (a elegir), confirma con EMA en esa misma temporalidad y calcula el Volume Profile con velas de 4h. Si Bitget no está disponible, se puede seleccionar Binance con `MARKET_PROVIDER=binance`.

## Agente de OpenCode

Este proyecto incluye el agente especializado `trading-alerts` en `.opencode/agents/trading-alerts.md`. Está configurado como agente predeterminado en `opencode.jsonc` y contiene el contexto técnico, las restricciones de seguridad y las reglas de mantenimiento del proyecto.

## Inicio rápido

```bash
cp .env.example .env
# Editar TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_IDS
docker compose up --build
```

## Conectar el bot a Telegram

### 1. Crear el bot

1. Abre Telegram y busca [@BotFather](https://t.me/BotFather).
2. Ejecuta `/newbot`.
3. Define el nombre y el username del bot.
4. Copia el token generado. No lo compartas ni lo guardes en Git.

Ejemplo de token:

```text
123456789:ABCxxxxxxxxxxxxxxxxxxxx
```

### 2. Obtener el `chat_id`

Puedes obtenerlo usando [@userinfobot](https://t.me/userinfobot):

1. Abre el bot.
2. Envía `/start`.
3. Copia el número mostrado como `Id`.

Si se utilizará un grupo, agrega el bot al grupo y configura el ID de ese grupo.

### 3. Configurar `.env`

Desde la raíz del proyecto:

```bash
cp .env.example .env
```

Edita `.env`:

```env
TELEGRAM_BOT_TOKEN=123456789:ABCxxxxxxxxxxxxxxxxxxxx
TELEGRAM_CHAT_IDS=123456789
MARKET_PROVIDER=bitget
SYMBOL=BTCUSDT
TIMEZONE=America/Lima
RSI_PERIOD=14
RSI_DIVERGENCE_QUALITY=strict
RSI_DIVERGENCE_WAIT_CONFIRMATION=true
EMA_PERIOD=15
VOLUME_PROFILE_ROWS=500
VOLUME_PROFILE_VALUE_AREA=70
VOLUME_PROFILE_HVN_COUNT=10
VOLUME_PROFILE_REFRESH_HOURS=4
VOLUME_PROFILE_WINDOW=240
SIGNAL_CONTEXT_WINDOW=16
ALERT_COOLDOWN_MINUTES=15
STRATEGY_TIMEFRAME=1h
LOG_LEVEL=INFO
LOG_FILE=logs/bot.log
STATUS_LOG_FILE=logs/status.log
CROSS_LOG_FILE=logs/cruces.log
```

Para varios chats:

```env
TELEGRAM_CHAT_IDS=123456789,987654321
```

No se necesitan API keys de Bitget ni Binance: el bot consume sus datos públicos.

### 4. Iniciar el programa

Construir e iniciar en primer plano:

```bash
docker compose up --build
```

Ejecutar en segundo plano:

```bash
docker compose up -d --build
```

Ver los logs:

```bash
docker compose logs -f bot
```

Los logs también se guardan en `logs/bot.log` (montado desde el contenedor y rotado a 5 MB con 5 copias). Para verlos directamente en el host:

```bash
tail -f logs/bot.log
```

Además hay dos logs con archivo propio (las mismas líneas siguen apareciendo en `bot.log` y en `docker compose logs`):

- `logs/status.log` (`STATUS_LOG_FILE`): una línea por cada vela cerrada de la temporalidad elegida (1h, 15m o 5m) con proveedor, precio, RSI, EMA, cantidad de velas continuas, Volume Profile (POC, VAL, VAH, HVN) y los toques de HVN y divergencias que siguen esperando confirmación.
- `logs/cruces.log` (`CROSS_LOG_FILE`): una línea por cada cruce del cierre de la vela con la EMA, con dirección, precio, EMA y RSI, y si generó señal (`señal COMPRA`/`señal VENTA`) o por qué no (sin Volume Profile, o qué contextos estaban pendientes).

```text
2026-11-27 15:00:02,114 vela 1h | cierre 2026-11-27 15:00 UTC | proveedor bitget | precio 91,234.50 | RSI(14) 54.32 | EMA(15) 91,100.20 | velas 1h 240 | POC 90,000.00 | VAL 89,000.00 | VAH 92,000.00 | HVN ... | pendientes: toques HVN bajista; divergencias ninguna
2026-11-27 15:00:02,115 cruce alcista EMA(15) 1h | cierre 2026-11-27 15:00 UTC | precio 91,234.50 | EMA 91,100.20 | RSI 54.32 | sin señal; pendientes: toques HVN bajista; divergencias ninguna
```

Ambos rotan igual que `bot.log`; dejar la variable vacía desactiva ese archivo.

```bash
tail -f logs/status.log logs/cruces.log
```

### 5. Probar el bot

En Telegram, envía:

```text
/start
/status
/last
```

El bot recibirá datos públicos de Bitget. Si Bitget falla, cambiará automáticamente a Binance. Las alertas se enviarán a los `chat_id` configurados cuando se cumplan las condiciones de RSI y Volume Profile.

### 6. Detener y reiniciar

Detener:

```bash
docker compose down
```

Reiniciar:

```bash
docker compose restart bot
```

Si aparece `TELEGRAM_BOT_TOKEN vacío`, verifica que `.env` exista y que contenga un token válido.

El bot únicamente genera alertas informativas. No ejecuta operaciones de compra o venta.

## Estrategia de alertas

La estrategia evalúa únicamente velas cerradas de la temporalidad elegida, 1h (por defecto), 15m o 5m, y envía tres tipos de mensaje:

1. **Toque de HVN:** aviso al cierre de una vela cuya mecha llega a uno de los HVN (hasta diez) en el sentido de su color: una vela alcista (cierre > apertura) que abre por debajo del HVN y cuyo máximo llega a él o lo supera, o una vela bajista (cierre < apertura) que abre por encima y cuyo mínimo llega a él o lo perfora. El cierre puede quedar a cualquier lado del HVN; una mecha en contra del color de la vela (por ejemplo, una vela bajista que abre por debajo y sube con la mecha hasta el HVN) y las velas doji no cuentan. El aviso indica que el siguiente movimiento esperado es el contrario.
2. **Divergencia RSI:** aviso cuando se confirma una divergencia alcista o bajista del RSI en esa temporalidad. Para la alerta final debe ir en el sentido contrario al toque de HVN.
3. **Alerta final:** una sola señal cuando un toque de HVN, una divergencia RSI posterior en sentido contrario y un cruce de EMA(15) en ese mismo sentido se confirman dentro de la ventana configurada de velas. Un toque alcista busca confirmación bajista (`VENTA`); un toque bajista busca confirmación alcista (`COMPRA`).

El toque de HVN y la divergencia son avisos informativos previos; la alerta final requiere las tres confirmaciones. La ventana de relación se configura con `SIGNAL_CONTEXT_WINDOW`.

### Temporalidad: 1h, 15m o 5m

Se elige con `STRATEGY_TIMEFRAME` en `.env` (`1h` por defecto, `15m` o `5m`) o sin reiniciar con `/temporalidad 1h`, `/temporalidad 15m` o `/temporalidad 5m`. La lógica es la misma en las tres; solo cambian las velas. Por eso todos los parámetros se cuentan en velas de la temporalidad elegida:

| Parámetro | 1h | 15m | 5m |
| --- | --- | --- | --- |
| RSI(14), EMA(15) | 14 h, 15 h | 3.5 h, 3.75 h | 70 min, 75 min |
| `SIGNAL_CONTEXT_WINDOW=16` | 16 h | 4 h | 80 min |
| Histórico `VOLUME_PROFILE_WINDOW=240` | 10 días | 60 h | 20 h |
| Primera evaluación tras arrancar | 1–2 h | 15–30 min | 5–10 min |

El Volume Profile se sigue construyendo con velas 4h en todos los casos. Al cambiar de temporalidad se descartan los toques de HVN y divergencias pendientes, y el histórico de la nueva temporalidad se descarga por REST al cerrar su próxima vela. El cambio hecho con `/temporalidad` vive en memoria: al reiniciar, el bot vuelve al valor de `STRATEGY_TIMEFRAME`.

`ALERT_COOLDOWN_MINUTES` cuenta en minutos, no en velas. En 15m conviene un valor menor que 15 (por ejemplo 10): con 15, un aviso del mismo tipo en la vela siguiente llega justo a los 15 minutos y puede quedar silenciado por milisegundos. En 5m, con 15 se silencian los avisos del mismo tipo y dirección de las 2–3 velas siguientes; para recibirlos todos usa 4.

Cada vela se construye con las velas de 1 minuto del WebSocket y tolera hasta un 10 % de minutos perdidos (por ejemplo, durante una reconexión): 6 en 1h, 1 en 15m y ninguno en 5m. Una vela con más minutos perdidos no se evalúa, y al cerrar la siguiente el histórico se recarga por REST.

Cada toque de HVN detectado se registra en los logs con dirección, precio, hora de cierre y motivo, incluso si el aviso de Telegram está en cooldown o no hay token configurado. Estos registros se guardan en `logs/bot.log` y en la salida de Docker; la ruta se puede cambiar con `LOG_FILE` (vacío desactiva el archivo). Si el archivo no se puede abrir (por ejemplo, porque Docker creó `logs/` como `root` y el bot se ejecuta fuera del contenedor), el bot sigue funcionando y registra solo en consola; para recuperar el archivo ejecuta `sudo chown -R $USER: logs`.

### Detector de divergencias RSI

El detector es un port determinista del indicador de TradingView incluido en `docs/RSI_Indicator_code_from_tv.txt`:

- RSI de Wilder de 14 períodos sobre cierres de la temporalidad elegida.
- Histórico completo desde el arranque: al cerrar la primera vela completa, y después de cualquier vela perdida, el bot descarga por REST las últimas `VOLUME_PROFILE_WINDOW` velas de la temporalidad elegida (240 por defecto). Así el RSI coincide con el de TradingView desde el primer cálculo y la primera evaluación llega entre 1 y 2 velas después de arrancar. Los toques de HVN y divergencias anteriores al arranque no se reconstruyen, para no usar el perfil con datos de esas mismas velas.
- Pivotes RSI estrictos con 5 velas a la izquierda y 3 a la derecha; el pivote solo existe cuando las 3 velas derechas ya cerraron.
- Extremo de precio alrededor del pivote con tolerancia de 2 velas.
- Filtros `strict` (por defecto): RSI en zona 35/65, al menos 5 puntos de divergencia RSI y 0.5 ATR de recorrido de precio.
- Filtros `normal`: RSI en zona 40/60, al menos 3 puntos y 0.25 ATR.
- La línea RSI entre los dos pivotes no debe ser atravesada por un RSI intermedio en contra de la divergencia.
- Los pivotes deben estar separados por 5 a 60 velas; se conservan los últimos 5 de cada lado.
- Con `RSI_DIVERGENCE_WAIT_CONFIRMATION=true` (por defecto), la divergencia solo se publica cuando una vela cerrada cierra por encima del máximo (alcista) o por debajo del mínimo (bajista) formado desde el segundo pivote, dentro de 10 velas. El setup se cancela si el precio cierra al otro lado del segundo pivote.
- Cooldown del detector: 15 velas para `strict` y 10 para `normal`.

`RSI_DIVERGENCE_WAIT_CONFIRMATION=false` publica la divergencia al confirmarse el segundo pivote, sin esperar el cierre de ruptura. En ambos casos el aviso es informativo y la alerta final sigue exigiendo el toque de HVN y el cruce de EMA(15). Si hay señales alcistas y bajistas en la misma vela, o faltan datos, no se publica ninguna.

El Volume Profile utiliza 500 filas, un área de valor del 70% y velas 4h cerradas desde el punto inicial definido. Como no se usa footprint, el volumen de cada vela 4h se reparte uniformemente entre las filas cubiertas por su rango low-high, igual que el fallback del indicador de referencia (`docs/VP_indicator.txt`). El área de valor crece de forma contigua desde el POC hacia la fila vecina con más volumen (empate hacia arriba); los HVN son los picos del perfil (filas con más volumen que sus vecinas; una meseta cuenta una vez, en su centro): se calcula la media de volumen de todos los picos y solo se usan los que la superan, como máximo los 10 más grandes (`VOLUME_PROFILE_HVN_COUNT`). Por eso puede haber menos de 10 HVN. El perfil se amplía al cerrar cada nueva vela 4h. No se usan datos privados del exchange.

Al ejecutar `/define`, el bot descarga las velas 4h históricas desde esa fecha hasta la última vela cerrada disponible. El punto anterior se sobrescribe completamente. Después, cada nueva vela 4h cerrada se agrega al perfil y este se recalcula hacia la derecha. La hora se interpreta según `TIMEZONE` (por defecto `America/Lima`, UTC−5).

## Comandos

- `/start`: registra el chat y muestra ayuda.
- `/status`: proveedor, símbolo, temporalidad de las alertas, último precio, inicio del perfil, hasta 10 HVN, POC, VAL y VAH.
- `/last`: última señal final calculada.
- `/define HH:MM DD/MM/YY`: define o reemplaza el inicio del Volume Profile usando velas 4h. Ejemplo: `/define 22:00 26/10/26`.
- `/temporalidad [1h|15m|5m]`: sin argumento muestra la temporalidad de las alertas; con argumento la cambia. Ejemplo: `/temporalidad 5m`.

`/define` y el cambio con `/temporalidad` solo funcionan desde los chats listados en `TELEGRAM_CHAT_IDS`; si la variable está vacía, quedan deshabilitados.

El bot no solicita ni usa API keys de exchange y no ejecuta órdenes.

## Proveedores

- Bitget público por defecto: WebSocket `wss://ws.bitget.com/v2/ws/public`.
- Binance público: WebSocket `wss://stream.binance.com:9443/ws/btcusdt@kline_1m`.

Si el proveedor se desconecta, el proceso reintenta con backoff. Para cambiar a Binance, usa `MARKET_PROVIDER=binance`.

## Desarrollo local

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python -m app
```

Las señales son educativas y no constituyen asesoramiento financiero.
