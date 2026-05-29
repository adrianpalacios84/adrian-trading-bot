"""
Adrian Trading Bot - Servidor Webhook → IBKR
=============================================
Recibe alertas de TradingView y ejecuta órdenes en Interactive Brokers
via ib_insync (TWS API)

Requisitos:
    pip install flask ib_insync requests python-dotenv

Variables de entorno (.env):
    IBKR_HOST=127.0.0.1
    IBKR_PORT=7497        # 7497 = paper, 7496 = live
    IBKR_CLIENT_ID=1
    WEBHOOK_SECRET=tu_clave_secreta
    ACCOUNT_SIZE=10000    # Capital total de la cuenta en $
"""

import os
import json
import math
import logging
from datetime import datetime, time as dtime
from functools import wraps
from dotenv import load_dotenv
from flask import Flask, request, jsonify, abort
from ib_insync import IB, Stock, MarketOrder, LimitOrder, StopOrder, BracketOrder

# ─────────────────────────────────────────────────────────────
# CONFIG
# ─────────────────────────────────────────────────────────────
load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler("bot.log"),
        logging.StreamHandler()
    ]
)
log = logging.getLogger(__name__)

app = Flask(__name__)

IBKR_HOST       = os.getenv("IBKR_HOST", "127.0.0.1")
IBKR_PORT       = int(os.getenv("IBKR_PORT", 7497))
IBKR_CLIENT_ID  = int(os.getenv("IBKR_CLIENT_ID", 1))
WEBHOOK_SECRET  = os.getenv("WEBHOOK_SECRET", "cambia_esto")
ACCOUNT_SIZE    = float(os.getenv("ACCOUNT_SIZE", 10000))

# Instrumentos permitidos
ALLOWED_SYMBOLS = {"TSLA", "NVDA"}

# Posiciones abiertas en memoria
open_positions: dict[str, dict] = {}

# ─────────────────────────────────────────────────────────────
# IBKR CONNECTION
# ─────────────────────────────────────────────────────────────
ib = IB()

def connect_ibkr():
    """Conecta a TWS / IB Gateway."""
    if not ib.isConnected():
        try:
            ib.connect(IBKR_HOST, IBKR_PORT, clientId=IBKR_CLIENT_ID)
            log.info(f"✅ Conectado a IBKR en {IBKR_HOST}:{IBKR_PORT}")
        except Exception as e:
            log.error(f"❌ No se pudo conectar a IBKR: {e}")
            raise

def get_contract(symbol: str) -> Stock:
    return Stock(symbol, "SMART", "USD")

# ─────────────────────────────────────────────────────────────
# CÁLCULO DE TAMAÑO DE POSICIÓN
# ─────────────────────────────────────────────────────────────
def calc_position_size(entry: float, stop: float, risk_pct: float) -> int:
    """
    Calcula el número de acciones basado en el riesgo %.
    riesgo_$ = capital * risk_pct / 100
    shares    = riesgo_$ / (entry - stop)
    """
    risk_dollars  = ACCOUNT_SIZE * (risk_pct / 100)
    risk_per_share = abs(entry - stop)

    if risk_per_share == 0:
        log.warning("⚠️ Stop igual al precio de entrada — orden ignorada")
        return 0

    shares = math.floor(risk_dollars / risk_per_share)
    log.info(f"📐 Size: {shares} acciones | Riesgo: ${risk_dollars:.2f} | Stop dist: ${risk_per_share:.2f}")
    return max(shares, 1)

# ─────────────────────────────────────────────────────────────
# BREAKEVEN: mover stop cuando precio llega a 1:1
# ─────────────────────────────────────────────────────────────
def move_to_breakeven(symbol: str):
    """Mueve el stop a breakeven cuando el precio alcanza 1:1."""
    if symbol not in open_positions:
        return

    pos = open_positions[symbol]
    contract = get_contract(symbol)

    try:
        connect_ibkr()
        ticker = ib.reqMktData(contract, "", False, False)
        ib.sleep(1)
        current_price = ticker.last or ticker.bid

        entry  = pos["entry"]
        stop   = pos["stop"]
        target = pos["target"]
        action = pos["action"]

        risk = abs(entry - stop)
        be_trigger = entry + risk if action == "BUY" else entry - risk

        # ¿Llegó al 1:1?
        if action == "BUY" and current_price >= be_trigger:
            if pos.get("be_moved"):
                return
            log.info(f"🔄 {symbol} alcanzó 1:1 — moviendo stop a breakeven ({entry:.2f})")
            _cancel_stop_order(symbol)
            _place_stop_order(symbol, "SELL", entry, pos["qty"])
            open_positions[symbol]["stop"]     = entry
            open_positions[symbol]["be_moved"] = True

        elif action == "SELL" and current_price <= be_trigger:
            if pos.get("be_moved"):
                return
            log.info(f"🔄 {symbol} alcanzó 1:1 — moviendo stop a breakeven ({entry:.2f})")
            _cancel_stop_order(symbol)
            _place_stop_order(symbol, "BUY", entry, pos["qty"])
            open_positions[symbol]["stop"]     = entry
            open_positions[symbol]["be_moved"] = True

    except Exception as e:
        log.error(f"❌ Error en breakeven para {symbol}: {e}")

def _place_stop_order(symbol: str, action: str, price: float, qty: int):
    contract  = get_contract(symbol)
    stop_order = StopOrder(action, qty, price)
    trade      = ib.placeOrder(contract, stop_order)
    open_positions[symbol]["stop_order_id"] = trade.order.orderId
    log.info(f"🛑 Stop colocado: {action} {qty} {symbol} @ {price:.2f}")

def _cancel_stop_order(symbol: str):
    pos = open_positions.get(symbol, {})
    oid = pos.get("stop_order_id")
    if oid:
        for order in ib.orders():
            if order.orderId == oid:
                ib.cancelOrder(order)
                log.info(f"🗑️ Stop anterior cancelado (orderId={oid})")
                break

# ─────────────────────────────────────────────────────────────
# EJECUCIÓN DE ÓRDENES
# ─────────────────────────────────────────────────────────────
def execute_trade(data: dict):
    action     = data["action"].upper()   # BUY | SELL | CLOSE
    symbol     = data["symbol"].upper()
    stop_price = float(data.get("stop", 0))
    target     = float(data.get("target", 0))
    risk_pct   = float(data.get("risk_pct", 1.0))
    entry      = float(data.get("price", 0))

    # Validaciones
    if symbol not in ALLOWED_SYMBOLS:
        log.warning(f"⛔ Símbolo no permitido: {symbol}")
        return {"error": f"Símbolo {symbol} no permitido"}

    if action == "CLOSE":
        return close_position(symbol)

    # Evitar duplicados
    if symbol in open_positions:
        log.warning(f"⚠️ Ya hay posición abierta en {symbol} — señal ignorada")
        return {"warning": "Posición ya abierta"}

    connect_ibkr()
    contract = get_contract(symbol)

    qty = calc_position_size(entry, stop_price, risk_pct)
    if qty == 0:
        return {"error": "Size 0 — revisa stop"}

    # Orden bracket: entrada + stop + target
    bracket = ib.bracketOrder(
        action,
        qty,
        limitPrice    = round(entry * (1.001 if action == "BUY" else 0.999), 2),  # limit ligeramente agresivo
        takeProfitPrice = round(target, 2),
        stopLossPrice   = round(stop_price, 2)
    )

    trades = []
    for o in bracket:
        trade = ib.placeOrder(contract, o)
        trades.append(trade)
        log.info(f"📤 Orden enviada: {o.action} {qty} {symbol} | tipo={o.orderType} | precio={getattr(o, 'lmtPrice', getattr(o, 'auxPrice', '—'))}")

    # Guardar posición en memoria
    open_positions[symbol] = {
        "action"       : action,
        "qty"          : qty,
        "entry"        : entry,
        "stop"         : stop_price,
        "target"       : target,
        "be_moved"     : False,
        "stop_order_id": trades[2].order.orderId if len(trades) > 2 else None,
        "opened_at"    : datetime.utcnow().isoformat()
    }

    log.info(f"✅ Posición abierta: {action} {qty} {symbol} | Entry={entry} Stop={stop_price} Target={target}")
    return {"status": "ok", "symbol": symbol, "action": action, "qty": qty}

def close_position(symbol: str):
    """Cierra manualmente una posición abierta."""
    if symbol not in open_positions:
        return {"warning": f"No hay posición abierta en {symbol}"}

    connect_ibkr()
    pos      = open_positions[symbol]
    contract = get_contract(symbol)
    close_action = "SELL" if pos["action"] == "BUY" else "BUY"

    order = MarketOrder(close_action, pos["qty"])
    trade = ib.placeOrder(contract, order)
    log.info(f"🔒 Cerrando posición: {close_action} {pos['qty']} {symbol}")

    del open_positions[symbol]
    return {"status": "closed", "symbol": symbol}

# ─────────────────────────────────────────────────────────────
# WEBHOOK ENDPOINT
# ─────────────────────────────────────────────────────────────
def require_secret(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        secret = request.headers.get("X-Webhook-Secret") or request.args.get("secret")
        if secret != WEBHOOK_SECRET:
            log.warning("🚫 Intento de acceso sin clave válida")
            abort(403)
        return f(*args, **kwargs)
    return decorated

@app.route("/webhook", methods=["POST"])
@require_secret
def webhook():
    try:
        data = request.get_json(force=True)
        log.info(f"📨 Alerta recibida: {json.dumps(data)}")

        result = execute_trade(data)
        return jsonify(result), 200

    except Exception as e:
        log.error(f"❌ Error procesando webhook: {e}")
        return jsonify({"error": str(e)}), 500

@app.route("/status", methods=["GET"])
def status():
    """Endpoint para ver el estado del bot."""
    return jsonify({
        "ibkr_connected" : ib.isConnected(),
        "open_positions" : open_positions,
        "account_size"   : ACCOUNT_SIZE,
        "allowed_symbols": list(ALLOWED_SYMBOLS),
        "uptime"         : datetime.utcnow().isoformat()
    })

@app.route("/close/<symbol>", methods=["POST"])
@require_secret
def close(symbol):
    """Cierre manual de emergencia."""
    result = close_position(symbol.upper())
    return jsonify(result)

@app.route("/breakeven/<symbol>", methods=["POST"])
@require_secret  
def breakeven(symbol):
    """Forzar breakeven manualmente."""
    move_to_breakeven(symbol.upper())
    return jsonify({"status": "breakeven triggered", "symbol": symbol.upper()})

# ─────────────────────────────────────────────────────────────
# ARRANQUE
# ─────────────────────────────────────────────────────────────
if __name__ == "__main__":
    log.info("🤖 Adrian Trading Bot arrancando...")
    try:
        connect_ibkr()
    except Exception:
        log.warning("⚠️ IBKR no disponible al arrancar — se intentará reconectar en cada orden")

    app.run(host="0.0.0.0", port=int(os.getenv("PORT", 8080)), debug=False)
