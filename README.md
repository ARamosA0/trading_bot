# BTC/USDT Telegram Alerts

Bot de alertas (sin trading) que consume datos públicos de Bitget, detecta toques de HVN y divergencias RSI en 1h, confirma con EMA en 1h y calcula el Volume Profile con velas de 4h. Si Bitget no está disponible, se puede seleccionar Binance con `MARKET_PROVIDER=binance`.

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
VOLUME_PROFILE_HVN_COUNT=5
VOLUME_PROFILE_REFRESH_HOURS=4
SIGNAL_CONTEXT_WINDOW=16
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

La estrategia evalúa únicamente velas cerradas de 1h y envía tres tipos de mensaje:

1. **Toque de HVN:** aviso cuando el precio toca uno de los cinco HVN, indicando si llega desde arriba (posible soporte) o desde abajo (posible resistencia).
2. **Divergencia RSI:** aviso cuando se confirma una divergencia alcista o bajista del RSI en 1h.
3. **Alerta final:** una sola señal cuando un toque de HVN y una divergencia de la misma dirección ocurren dentro de una ventana de 16 velas 1h y una vela cerrada de 1h cruza la EMA de 15 períodos en esa dirección.

El toque de HVN y la divergencia son avisos informativos previos; la alerta final requiere las tres confirmaciones. La ventana de relación se configura con `SIGNAL_CONTEXT_WINDOW` (por defecto 16 velas de 1h).

### Detector de divergencias RSI

El detector es un port determinista del indicador de TradingView incluido en `docs/RSI_Indicator_code_from_tv.txt`:

- RSI de Wilder de 14 períodos sobre cierres de 1h.
- Pivotes RSI estrictos con 5 velas a la izquierda y 3 a la derecha; el pivote solo existe cuando las 3 velas derechas ya cerraron.
- Extremo de precio alrededor del pivote con tolerancia de 2 velas.
- Filtros `strict` (por defecto): RSI en zona 35/65, al menos 5 puntos de divergencia RSI y 0.5 ATR de recorrido de precio.
- Filtros `normal`: RSI en zona 40/60, al menos 3 puntos y 0.25 ATR.
- La línea RSI entre los dos pivotes no debe ser atravesada por un RSI intermedio en contra de la divergencia.
- Los pivotes deben estar separados por 5 a 60 velas; se conservan los últimos 5 de cada lado.
- Con `RSI_DIVERGENCE_WAIT_CONFIRMATION=true` (por defecto), la divergencia solo se publica cuando una vela cerrada de 1h cierra por encima del máximo (alcista) o por debajo del mínimo (bajista) formado desde el segundo pivote, dentro de 10 velas. El setup se cancela si el precio cierra al otro lado del segundo pivote.
- Cooldown del detector: 15 velas para `strict` y 10 para `normal`.

`RSI_DIVERGENCE_WAIT_CONFIRMATION=false` publica la divergencia al confirmarse el segundo pivote, sin esperar el cierre de ruptura. En ambos casos el aviso es informativo y la alerta final sigue exigiendo el toque de HVN y el cruce de EMA(15). Si hay señales alcistas y bajistas en la misma vela, o faltan datos, no se publica ninguna.

El Volume Profile utiliza 500 filas, un área de valor del 70% y velas 4h cerradas desde el punto inicial definido. Como no se usa footprint, el volumen de cada vela 4h se reparte uniformemente entre las filas cubiertas por su rango low-high, igual que el fallback del indicador de referencia (`docs/VP_indicator.txt`). El área de valor crece de forma contigua desde el POC hacia la fila vecina con más volumen (empate hacia arriba); los 5 HVN son las filas con más volumen. El perfil se amplía al cerrar cada nueva vela 4h. No se usan datos privados del exchange.

Al ejecutar `/define`, el bot descarga las velas 4h históricas desde esa fecha hasta la última vela cerrada disponible. El punto anterior se sobrescribe completamente. Después, cada nueva vela 4h cerrada se agrega al perfil y este se recalcula hacia la derecha. La hora se interpreta según `TIMEZONE` (por defecto `America/Lima`, UTC−5).

## Comandos

- `/start`: registra el chat y muestra ayuda.
- `/status`: proveedor, símbolo, último precio, inicio del perfil, 5 HVN, POC, VAL y VAH.
- `/last`: última señal final calculada.
- `/define HH:MM DD/MM/YY`: define o reemplaza el inicio del Volume Profile usando velas 4h. Ejemplo: `/define 22:00 26/10/26`.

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
