# 🤖 Adrian Trading Bot — Guía de Instalación Completa

## Arquitectura
```
TradingView (Pine Script)
        ↓  alerta webhook JSON
Servidor Python en Railway
        ↓  ib_insync API
Interactive Brokers (TWS)
        ↓
Ejecución real TSLA / NVDA
```

---

## PASO 1 — Instalar TWS (Trader Workstation) en tu PC

1. Ve a https://www.interactivebrokers.com/en/trading/tws.php
2. Descarga e instala **Trader Workstation (TWS)** para Windows
3. Ábrelo e inicia sesión con tu cuenta de IBKR
4. Ve a **Edit → Global Configuration → API → Settings**
5. Activa: ✅ "Enable ActiveX and Socket Clients"
6. Puerto: **7496** (cuenta real) o **7497** (paper trading)
7. Activa: ✅ "Allow connections from localhost only"
8. Guarda y reinicia TWS

> ⚠️ TWS debe estar abierto y logueado en tu PC para que el bot funcione.

---

## PASO 2 — Crear el servidor en Railway

Railway es como un "ordenador siempre encendido en internet" — gratis hasta 500h/mes.

1. Ve a https://railway.app y crea cuenta con GitHub
2. Crea un **repositorio nuevo en GitHub** con estos archivos:
   - `bot_server.py`
   - `requirements.txt`
   - `Procfile`
3. En Railway: **New Project → Deploy from GitHub repo**
4. Selecciona tu repositorio
5. Railway detectará el `Procfile` automáticamente

### Variables de entorno en Railway:
En tu proyecto Railway → **Variables** → añade:

| Variable | Valor |
|----------|-------|
| `IBKR_HOST` | La IP pública de tu PC (busca "my ip" en Google) |
| `IBKR_PORT` | `7496` (real) o `7497` (paper) |
| `IBKR_CLIENT_ID` | `1` |
| `ACCOUNT_SIZE` | Tu capital en USD |
| `WEBHOOK_SECRET` | Una clave larga: ej. `Adrian2024BotSecret!` |
| `PORT` | `8080` |

> ⚠️ IBKR_HOST importante: Railway está en internet, pero TWS corre en tu PC.
> Necesitas **abrir el puerto 7496 en tu router** hacia tu PC (port forwarding).
> Alternativa más fácil: usar **ngrok** (ver Paso 2b).

### PASO 2b — Alternativa más fácil con ngrok (recomendado para empezar)

En lugar de configurar el router:

1. Descarga ngrok: https://ngrok.com/download
2. En tu PC, abre un terminal y ejecuta:
   ```
   ngrok tcp 7496
   ```
3. Ngrok te dará algo como: `tcp://0.tcp.ngrok.io:12345`
4. En Railway pon:
   - `IBKR_HOST` = `0.tcp.ngrok.io`
   - `IBKR_PORT` = `12345`
5. ⚠️ Con ngrok gratis la URL cambia cada vez que lo reinicias — actualiza Railway

---

## PASO 3 — Instalar el Pine Script en TradingView

1. Abre TradingView → gráfico de TSLA o NVDA en **timeframe 5m**
2. Pine Editor (abajo) → pega el contenido de `bot_strategy.pine`
3. Clic en **"Add to chart"**
4. Verás la tabla de estado (arriba derecha) y las señales LONG/SHORT

### Crear las alertas:
1. Clic derecho en el gráfico → **"Add Alert"**
2. Condition: **Adrian Bot** → selecciona **"🟢 LONG Setup"**
3. Alert actions: ✅ **Webhook URL**
4. URL del webhook: `https://TU-APP.railway.app/webhook`
5. En "Message" deja el mensaje por defecto (ya viene con el JSON correcto)
6. En Headers añade: `X-Webhook-Secret: Adrian2024BotSecret!`
7. Repite para **"🔴 SHORT Setup"**
8. Haz lo mismo para NVDA

---

## PASO 4 — Verificar que todo funciona

### Test del servidor:
Abre en el navegador:
```
https://TU-APP.railway.app/status
```
Debes ver algo así:
```json
{
  "ibkr_connected": true,
  "open_positions": {},
  "account_size": 10000,
  "allowed_symbols": ["TSLA", "NVDA"]
}
```

### Test de orden manual:
Desde el terminal (o Postman):
```bash
curl -X POST https://TU-APP.railway.app/webhook \
  -H "Content-Type: application/json" \
  -H "X-Webhook-Secret: Adrian2024BotSecret!" \
  -d '{"action":"BUY","symbol":"TSLA","stop":190.00,"target":200.00,"risk_pct":1.0,"price":195.00}'
```
Deberías ver la orden aparecer en TWS.

---

## PASO 5 — Comandos de emergencia

### Ver posiciones abiertas:
```
GET https://TU-APP.railway.app/status
```

### Cerrar posición manualmente:
```bash
curl -X POST https://TU-APP.railway.app/close/TSLA \
  -H "X-Webhook-Secret: Adrian2024BotSecret!"
```

### Forzar breakeven:
```bash
curl -X POST https://TU-APP.railway.app/breakeven/TSLA \
  -H "X-Webhook-Secret: Adrian2024BotSecret!"
```

---

## Lógica del Pine Script (tu estrategia codificada)

| Condición | Descripción |
|-----------|-------------|
| **Rango** | Precio contenido en ≤1.5% en las últimas 20 velas de 5m |
| **Pullback** | Precio a <0.15% del EMA45 o VWAP |
| **Confirmación LONG** | Engulfing alcista, pin bar bull, o vela de rechazo alcista |
| **Confirmación SHORT** | Engulfing bajista, pin bar bear, o vela de rechazo bajista |
| **Filtro LONG** | Precio por encima del EMA45 |
| **Filtro SHORT** | Precio por debajo del EMA45 |
| **Stop** | Mínimo del rango - 0.5 ATR (long) / máximo + 0.5 ATR (short) |
| **Target** | 1:2 RR automático |
| **Breakeven** | Se mueve al punto de entrada cuando precio llega a 1:1 |

---

## ⚠️ Recomendaciones importantes

1. **Empieza en paper trading** (puerto 7497) — al menos 2 semanas
2. **TWS debe estar siempre abierto** en tu PC cuando quieras que el bot opere
3. **No cierres el portátil** durante las sesiones (o usa un mini PC / NUC siempre encendido)
4. **Revisa el log** `bot.log` regularmente para ver qué hace el bot
5. El bot **no opera si TWS está cerrado** — es una capa de seguridad extra

---

## Archivos del proyecto

```
📁 trading-bot/
├── bot_strategy.pine    → Pegar en TradingView Pine Editor
├── bot_server.py        → Servidor Python (subir a Railway)
├── requirements.txt     → Dependencias Python
├── Procfile             → Configuración Railway
└── .env.example         → Plantilla de variables de entorno
```
