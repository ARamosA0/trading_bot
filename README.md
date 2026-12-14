# BTC/USDT Telegram Alerts

Bot de alertas (sin trading) que consume datos públicos de Bitget y sigue la estrategia HVN + divergencia RSI + cruce EMA15 (la misma que la skill `estrategia-hvn-rsi-ema`): detecta toques de las zonas HVN del Volume Profile 4h en velas de 15m o 5m (también 1h), espera una divergencia RSI posterior y, cuando una vela cierra cruzando la EMA(15), envía la orden pendiente sugerida con entrada, SL y TP. El exchange es Bitget; Binance solo se usa si se elige a mano con `MARKET_PROVIDER=binance`.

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
HVN_ZONE_PCT=0.20
TOUCH_EXPIRY_BARS=48
RISK_REWARD=1.7
ALERT_COOLDOWN_MINUTES=15
STRATEGY_TIMEFRAME=15m
LOG_LEVEL=INFO
LOG_FILE=logs/bot.log
STATUS_LOG_FILE=logs/status.log
CROSS_LOG_FILE=logs/cruces.log
STATE_FILE=data/state.json
FEE_MAKER_PCT=0.02
FEE_TAKER_PCT=0.06
```

Para varios chats:

```env
TELEGRAM_CHAT_IDS=123456789,987654321
```

No se necesitan API keys de Bitget ni Binance: el bot consume sus datos públicos.

`FEE_MAKER_PCT` y `FEE_TAKER_PCT` son las comisiones por lado (%) con las que `/stats` calcula el R neto. Los valores por defecto son los de futuros USDT de Bitget; si operas en spot o tienes otro nivel de comisión, pon los tuyos.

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

- `logs/status.log` (`STATUS_LOG_FILE`): una línea por cada vela cerrada de la temporalidad elegida (15m, 5m o 1h) con proveedor, precio, RSI, EMA, cantidad de velas continuas, Volume Profile (POC, VAL, VAH, HVN) y los toques de HVN activos (setup que buscan, hace cuántas velas y si ya tienen divergencia).
- `logs/cruces.log` (`CROSS_LOG_FILE`): una línea por cada cruce del cierre de la vela con la EMA, con dirección, precio, EMA y RSI, y si generó señal (`señal COMPRA`/`señal VENTA` con entrada, SL, TP y riesgo) o por qué no (sin Volume Profile, ningún toque activo en esa dirección, toque sin divergencia o riesgo demasiado chico).

```text
2026-12-11 15:00:02,114 vela 15m | cierre 2026-12-11 15:00 UTC | proveedor bitget | precio 47,634.50 | RSI(14) 54.32 | EMA(15) 47,600.20 | velas 15m 240 | POC 44,032.94 | VAL 40,830.18 | VAH 51,988.19 | HVN ... | toques HVN activos: COMPRA en HVN 47,339.02 hace 6 velas con divergencia
2026-12-11 15:00:02,115 cruce alcista EMA(15) 15m | cierre 2026-12-11 15:00 UTC | precio 47,634.50 | EMA 47,600.20 | RSI 54.32 | señal COMPRA: entrada 47,600.20 | SL 47,301.00 | TP 48,108.84 | riesgo 0.63%
```

Ambos rotan igual que `bot.log`; dejar la variable vacía desactiva ese archivo.

El token de Telegram no se escribe en los logs: las peticiones de `httpx`, cuya URL lo contiene, solo se registran a partir de `WARNING`. Los logs creados antes de diciembre de 2026 sí lo contienen: bórralos y genera un token nuevo con `/revoke` en @BotFather.

```bash
tail -f logs/status.log logs/cruces.log
```

### 5. Probar el bot

En Telegram, envía:

```text
/start
/status
/last
/stats
```

El bot recibirá datos públicos de Bitget. Si Bitget se desconecta, reconecta a Bitget con backoff (1 s a 60 s); nunca cambia de exchange por su cuenta, porque mezclar precios de otro exchange con el perfil de Bitget daría toques falsos. Las alertas se enviarán a los `chat_id` configurados cuando se cumplan las condiciones de la estrategia.

### 6. Detener y reiniciar

Detener:

```bash
docker compose down
```

Reiniciar:

```bash
docker compose restart bot
```

Lo que se conserva al reiniciar está en `data/state.json` (`STATE_FILE`, montado desde el contenedor):

- El inicio del Volume Profile definido con `/define`. Al arrancar, el bot descarga otra vez sus velas 4h; si el exchange no responde, reintenta con cada vela de 1 minuto.
- La temporalidad elegida con `/temporalidad`.
- Las señales y su resultado, para `/stats`.

Los toques de HVN activos no se guardan: se reconstruyen con el histórico (ver [Temporalidad](#temporalidad-15m-5m-o-1h)). Las señales que se habrían dado con el bot apagado no se envían ni se registran. Borrar `data/state.json` empieza de cero; si el archivo está dañado, el bot lo aparta como `data/state.bak`.

Si aparece `TELEGRAM_BOT_TOKEN vacío`, verifica que `.env` exista y que contenga un token válido.

El bot únicamente genera alertas informativas. No ejecuta operaciones de compra o venta.

## Estrategia de alertas

Es la estrategia de la skill `estrategia-hvn-rsi-ema`, con las mismas reglas y parámetros. La única diferencia son los HVN: el bot usa su Volume Profile 4h (el del indicador de TradingView, definido con `/define`). Solo evalúa velas cerradas de la temporalidad elegida (15m por defecto, 5m o 1h) y sin mirar hacia adelante.

1. **Toque de HVN.** Cada HVN es una zona de `HVN ± HVN_ZONE_PCT` % (0.20 % por defecto). Hay toque cuando el rango máximo-mínimo de una vela entra en la zona y la vela anterior cerró fuera de ella:
   - Si la anterior cerró **por encima**, el precio llega desde arriba, el HVN actúa como **soporte** y se busca **COMPRA**.
   - Si cerró **por debajo**, llega desde abajo, el HVN actúa como **resistencia** y se busca **VENTA**.

   El color de la vela no importa: los martillos y las mechas de rechazo cuentan. Si la anterior cerró dentro de la zona, no es un toque nuevo. Un toque cerca (menos de 0.75 %) de otro activo en la misma dirección se considera el mismo. El toque sigue activo durante `TOUCH_EXPIRY_BARS` velas (48). Se cancela si una vela cierra más de un 2 % al otro lado del HVN.
2. **Divergencia RSI(14)** después del toque. Se mide en la vela que cierra cruzando la EMA:
   - Para COMPRA, el segundo mínimo es el mínimo más bajo desde el toque. El primero es el swing low confirmado más reciente (3 velas cerradas a cada lado), entre 4 y 40 velas antes y más alto que el segundo. Hay divergencia si el RSI del segundo mínimo supera al del primero en al menos 1 punto. Si ese swing no diverge, no se buscan swings más viejos.
   - Para VENTA es el espejo con máximos: precio con máximo más alto y RSI con máximo más bajo.
3. **Cruce de EMA(15) y orden pendiente.** Cuando una vela posterior al toque cierra cruzando la EMA en la dirección del setup y hay divergencia, llega la alerta final con la orden pendiente sugerida:
   - **Entrada:** buy limit o sell limit al valor de la EMA en la vela del cruce.
   - **SL:** en el extremo del segundo mínimo o máximo de la divergencia.
   - **TP:** a `RISK_REWARD` veces el riesgo (1.7R).
   - **Vigencia:** cancélala si no se llena en 12 velas o si el precio llega al TP sin llenarla.

   Se descartan los setups con un riesgo menor al 0.05 %. Cada toque da como máximo una señal.

Mensajes de Telegram:

- **Toque de HVN:** el precio entró en la zona y qué setup se busca.
- **Divergencia tras el toque de HVN:** la divergencia ya está formada; indica la EMA que tiene que romper el cierre de vela. Se envía una vez por toque.
- **Divergencia RSI (indicador TradingView):** solo informativa. No interviene en la señal.
- **Alerta final COMPRA o VENTA:** entrada, SL, TP, riesgo en %, hora hasta la que vale la pendiente y el motivo.

El bot nunca envía órdenes al exchange: la pendiente la colocas tú. Con la skill (`scan.py scan --exchange bitget`) puedes revisar el estado con las mismas reglas. Sus HVN salen de un perfil móvil de 120 velas 4h, así que pueden no coincidir exactamente con los del bot. Para hacer backtest usa el del bot (ver [Backtest](#backtest)): `scan.py backtest --exchange bitget` pierde más de la mitad de las velas, porque pide 1000 por página y Bitget entrega 200.

### Temporalidad: 15m, 5m o 1h

La estrategia está pensada para 15m o 5m. 1h se mantiene por compatibilidad. Se elige con `STRATEGY_TIMEFRAME` en `.env` (`15m` por defecto, `5m` o `1h`) o sin reiniciar con `/temporalidad 15m`, `/temporalidad 5m` o `/temporalidad 1h`. El cambio hecho con `/temporalidad` se guarda y, desde entonces, manda sobre `STRATEGY_TIMEFRAME` también al reiniciar. La lógica es la misma en todas; los parámetros se cuentan en velas de la temporalidad elegida:

| Parámetro | 15m | 5m | 1h |
| --- | --- | --- | --- |
| RSI(14), EMA(15) | 3.5 h, 3.75 h | 70 min, 75 min | 14 h, 15 h |
| Toque activo `TOUCH_EXPIRY_BARS=48` | 12 h | 4 h | 48 h |
| Vigencia de la pendiente (12 velas) | 3 h | 1 h | 12 h |
| Histórico `VOLUME_PROFILE_WINDOW=240` | 60 h | 20 h | 10 días |
| Primera evaluación tras arrancar | 15–30 min | 5–10 min | 1–2 h |

El Volume Profile se sigue construyendo con velas 4h en todos los casos. Al cambiar de temporalidad, el histórico de la nueva se descarga por REST al cerrar su próxima vela.

Después de arrancar, de `/define`, de `/temporalidad` o de una vela perdida, el bot repasa ese histórico y reconstruye los toques de HVN activos, como si nunca se hubiera detenido. Cada vela pasada se evalúa con el perfil de las velas 4h ya cerradas cuando abrió, sin mirar hacia adelante, y sus avisos no se envían porque ya son viejos.

`ALERT_COOLDOWN_MINUTES` cuenta en minutos, no en velas. En 15m conviene un valor menor que 15 (por ejemplo 10): con 15, un aviso del mismo tipo en la vela siguiente llega justo a los 15 minutos y puede quedar silenciado por milisegundos. En 5m, con 15 se silencian los avisos del mismo tipo y dirección de las 2–3 velas siguientes; para recibirlos todos usa 4.

Cada vela se construye con las velas de 1 minuto del WebSocket y tolera hasta un 10 % de minutos perdidos (por ejemplo, durante una reconexión): 6 en 1h, 1 en 15m y ninguno en 5m. Una vela con más minutos perdidos no se evalúa: al cerrar la siguiente, el histórico se recarga por REST y se reconstruyen los toques activos (si la descarga falla, se descartan).

Cada toque de HVN detectado se registra en los logs con dirección, precio, hora de cierre y motivo, incluso si el aviso de Telegram está en cooldown o no hay token configurado. Estos registros se guardan en `logs/bot.log` y en la salida de Docker; la ruta se puede cambiar con `LOG_FILE` (vacío desactiva el archivo). Si el archivo no se puede abrir (por ejemplo, porque Docker creó `logs/` como `root` y el bot se ejecuta fuera del contenedor), el bot sigue funcionando y registra solo en consola; para recuperar el archivo ejecuta `sudo chown -R $USER: logs`.

### Detector de divergencias RSI

Además de la divergencia de la estrategia, el bot envía como aviso informativo las divergencias del indicador de TradingView incluido en `docs/RSI_Indicator_code_from_tv.txt`. Este detector es un port determinista de ese indicador y no interviene en la señal final:

- RSI de Wilder de 14 períodos sobre cierres de la temporalidad elegida.
- Histórico completo desde el arranque: al cerrar la primera vela completa, y después de cualquier vela perdida, el bot descarga por REST las últimas `VOLUME_PROFILE_WINDOW` velas de la temporalidad elegida (240 por defecto). Así el RSI coincide con el de TradingView desde el primer cálculo y la primera evaluación llega entre 1 y 2 velas después de arrancar.
- Pivotes RSI estrictos con 5 velas a la izquierda y 3 a la derecha; el pivote solo existe cuando las 3 velas derechas ya cerraron.
- Extremo de precio alrededor del pivote con tolerancia de 2 velas.
- Filtros `strict` (por defecto): RSI en zona 35/65, al menos 5 puntos de divergencia RSI y 0.5 ATR de recorrido de precio.
- Filtros `normal`: RSI en zona 40/60, al menos 3 puntos y 0.25 ATR.
- La línea RSI entre los dos pivotes no debe ser atravesada por un RSI intermedio en contra de la divergencia.
- Los pivotes deben estar separados por 5 a 60 velas; se conservan los últimos 5 de cada lado.
- Con `RSI_DIVERGENCE_WAIT_CONFIRMATION=true` (por defecto), la divergencia solo se publica cuando una vela cerrada cierra por encima del máximo (alcista) o por debajo del mínimo (bajista) formado desde el segundo pivote, dentro de 10 velas. El setup se cancela si el precio cierra al otro lado del segundo pivote.
- Cooldown del detector: 15 velas para `strict` y 10 para `normal`.

`RSI_DIVERGENCE_WAIT_CONFIRMATION=false` publica la divergencia al confirmarse el segundo pivote, sin esperar el cierre de ruptura. Si hay señales alcistas y bajistas en la misma vela, o faltan datos, no se publica ninguna. `RSI_DIVERGENCE_QUALITY` y `RSI_DIVERGENCE_WAIT_CONFIRMATION` solo afectan a este aviso.

El Volume Profile utiliza 500 filas, un área de valor del 70% y velas 4h cerradas desde el punto inicial definido. Como no se usa footprint, el volumen de cada vela 4h se reparte uniformemente entre las filas cubiertas por su rango low-high, igual que el fallback del indicador de referencia (`docs/VP_indicator.txt`). El área de valor crece de forma contigua desde el POC hacia la fila vecina con más volumen (empate hacia arriba); los HVN son los picos del perfil (filas con más volumen que sus vecinas; una meseta cuenta una vez, en su centro): se calcula la media de volumen de todos los picos y solo se usan los que la superan, como máximo los 10 más grandes (`VOLUME_PROFILE_HVN_COUNT`). Por eso puede haber menos de 10 HVN. El perfil se amplía al cerrar cada nueva vela 4h. No se usan datos privados del exchange.

Al ejecutar `/define`, el bot descarga las velas 4h históricas desde esa fecha hasta la última vela cerrada disponible. El punto anterior se sobrescribe completamente. Después, cada nueva vela 4h cerrada se agrega al perfil y este se recalcula hacia la derecha. La hora se interpreta según `TIMEZONE` (por defecto `America/Lima`, UTC−5).

## Comandos

- `/start`: registra el chat y muestra ayuda.
- `/status`: proveedor, símbolo, temporalidad de las alertas, último precio, inicio del perfil, hasta 10 HVN, POC, VAL y VAH.
- `/last`: última señal final desde el arranque, con entrada, SL, TP y riesgo.
- `/stats`: resultados de las señales registradas: cerradas en TP o SL, % de aciertos, R neto con comisiones, pendientes sin llenar y abiertas. El resultado se calcula en ese momento con las velas del exchange posteriores a cada señal, así que no importa si el bot estuvo apagado. Sigue las reglas del backtest de la skill: si una vela toca el SL y el TP, cuenta como SL. No incluye slippage ni funding, y supone que colocaste la orden tal como la sugirió la alerta.
- `/define HH:MM DD/MM/YY`: define o reemplaza el inicio del Volume Profile usando velas 4h. Ejemplo: `/define 22:00 26/10/26`.
- `/temporalidad [15m|5m|1h]`: sin argumento muestra la temporalidad de las alertas; con argumento la cambia. Ejemplo: `/temporalidad 5m`.

`/define` y el cambio con `/temporalidad` solo funcionan desde los chats listados en `TELEGRAM_CHAT_IDS`; si la variable está vacía, quedan deshabilitados.

El bot no solicita ni usa API keys de exchange y no ejecuta órdenes.

## Backtest

Repasa velas pasadas con la misma estrategia, el mismo Volume Profile y los mismos parámetros que las alertas. Solo lee velas públicas: no envía nada a Telegram y no afecta al bot que esté corriendo.

```bash
docker compose build bot                                                      # una vez, tras actualizar el código
docker compose run --rm bot python -m app.backtest --ltf 5m --dias 365
docker compose run --rm bot python -m app.backtest --ltf 5m --define 03:00 05/11/26
docker compose run --rm -e RISK_REWARD=2 bot python -m app.backtest --ltf 15m --dias 180
```

- `--ltf`: `15m`, `5m` o `1h`. Por defecto, `STRATEGY_TIMEFRAME`.
- `--dias`: cuántos días hacia atrás. Por defecto, 90. Un año de 5m tarda unos 5 minutos, casi todo en la descarga.
- `--perfil-dias`: usa un perfil móvil con los últimos N días de velas 4h. Por defecto, 40.
- `--define HH:MM DD/MM/YY`: usa un perfil que empieza en esa fecha y crece, como `/define`. Solo se evalúa desde ahí, y ten en cuenta que elegiste esa fecha conociendo lo que pasó después.
- Las reglas y comisiones se cambian con las variables de `.env` o con `-e`: `RISK_REWARD`, `HVN_ZONE_PCT`, `TOUCH_EXPIRY_BARS`, `EMA_PERIOD`, `FEE_MAKER_PCT`...

Cada orden se resuelve con las mismas reglas que `/stats`. El informe separa las dos mitades del periodo: si pruebas variantes, quédate solo con una que gane en ambas, porque una que gana en una sola suele ser suerte. `faltan` indica cuántas velas no entregó el exchange; debería ser 0. No incluye slippage ni funding.

## Proveedores

- Bitget público por defecto: WebSocket `wss://ws.bitget.com/v2/ws/public`.
- Binance público: WebSocket `wss://stream.binance.com:9443/ws/btcusdt@kline_1m`.

Si el proveedor se desconecta, el bot reintenta con backoff contra el mismo exchange. No hay cambio automático a Binance: si la descarga REST de Bitget falla, `/define` responde con un error y el histórico se reintenta en la vela siguiente. Para usar Binance hay que elegirlo a mano con `MARKET_PROVIDER=binance`.

## Instalar en un Droplet de DigitalOcean

Para que el bot corra 24/7 sin depender de tu PC. Crea el Droplet con:

- **Imagen:** [Docker](https://docs.digitalocean.com/products/marketplace/catalog/docker/), del Marketplace (trae Docker Compose).
- **Tamaño:** Basic Regular, 1 vCPU y 1 GiB de RAM. El bot usa unos 60 MiB; el resto es para el sistema y Docker.
- **Región:** Ámsterdam o Londres. Evita Estados Unidos, Canadá, Alemania y Singapur, que están entre los países prohibidos en los [términos de Bitget](https://www.bitget.com/support/articles/360014944032-terms-of-use).
- **Acceso:** tu [clave SSH](https://docs.digitalocean.com/products/droplets/how-to/add-ssh-keys/).

En tu PC, desde la carpeta del proyecto y con la IP del Droplet en lugar de `IP`:

```bash
docker compose stop bot      # Telegram solo admite un bot por token
rsync -az --filter=':- .gitignore' --exclude=.git ./ root@IP:/opt/trading_bot/
rsync -az .env data root@IP:/opt/trading_bot/      # solo la primera vez: configuración, /define y señales
```

En el Droplet (`ssh root@IP`):

```bash
cd /opt/trading_bot
docker compose build bot
# Comprueba la conexión con Bitget y Telegram, sin enviar mensajes, y arranca el bot solo si todo da OK
docker compose run --rm bot python -m app.check && docker compose up -d
```

Si `app.check` marca `FALLA` en Bitget, crea el Droplet en otra región. Los logs y el reinicio funcionan igual que en tu PC, y el bot arranca solo si el Droplet se reinicia.

Para actualizar el código, repite el primer `rsync` y ejecuta `docker compose up -d --build` en el Droplet. No repitas el segundo: reemplazaría las señales del Droplet por las de tu PC.

Copia de seguridad, desde tu PC:

```bash
rsync -az root@IP:/opt/trading_bot/data/state.json ~/state-droplet.json
```

## Desarrollo local

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python -m app
```

Las señales son educativas y no constituyen asesoramiento financiero.
