"""Archipelago Crypto Calm: a low-variance perpetuals bot for predicted.gg.

Design notes, written for this race only:
- MPPM at gamma=10 punishes variance hard, so the book stays small:
  gross exposure is capped near eighteen percent of equity and the
  signed net near ten percent.  No leverage lottery, no liquidation risk
  worth naming at these sizes.
- Signal: each coin earns a score from its own recent drift divided by
  its own recent wiggle, both read from Kraken hourly candles.  Coins
  that drifted up calmly get long weight, coins that slid calmly get
  short weight, noisy coins get almost nothing.
- Orders are always the gap between the live position and the target,
  never a fresh target-sized order, so a repeated cycle trims instead
  of doubling.
- Every read retries through truncated or dropped responses with
  backoff.  If positions still cannot be read, the cycle places no
  orders at all.  Once orders are sent the bot never resends them.
"""
import http.client
import json
import math
import os
import time
import urllib.error
import urllib.request

API_ROOT = os.environ.get("CT_API_URL", "https://api.predicted.gg").rstrip("/")
RACE_TAG = os.environ.get("RACE_COMMIT8", "devlocal")
STATE_PATH = os.environ.get("STATE_FILE", "crypto-week02-state.json")
FLATTEN = os.environ.get("MODE", "") == "flatten"

GROSS_CAP = 0.18
NET_CAP = 0.10
PER_COIN_CAP = 0.055
MIN_TRADE_USD = 350.0
MAX_ORDER_USD = 9000.0
DRAWDOWN_STOP = 0.035

# predicted symbol -> Kraken pair used only for public price history.
COINS = {
    "BTC-PERP.HYPERLIQUID": "XBTUSD",
    "ETH-PERP.HYPERLIQUID": "ETHUSD",
    "SOL-PERP.HYPERLIQUID": "SOLUSD",
    "XRP-PERP.HYPERLIQUID": "XRPUSD",
    "NEAR-PERP.HYPERLIQUID": "NEARUSD",
    "HYPE-PERP.HYPERLIQUID": "HYPEUSD",
    "ZEC-PERP.HYPERLIQUID": "ZECUSD",
}


def http_json(url, key=None, payload=None, timeout=25):
    """One HTTP call returning parsed JSON; raises on any failure."""
    body = None
    headers = {"Accept": "application/json", "User-Agent": "archipelago-crypto-calm/1"}
    if payload is not None:
        body = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    if key:
        headers["Authorization"] = "Bearer " + key
    method = "POST" if payload is not None else "GET"
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=timeout) as reply:
        return json.loads(reply.read().decode())


def read_with_retries(url, key, label, attempts=7):
    """Retry a read through the flaky tape; reads are safe to repeat."""
    delay = 2.0
    last = None
    for _ in range(attempts):
        try:
            return http_json(url, key=key)
        except (urllib.error.URLError, http.client.HTTPException,
                ConnectionError, TimeoutError, json.JSONDecodeError) as err:
            last = err
            time.sleep(delay)
            delay = min(delay * 1.7, 25.0)
    raise RuntimeError(f"{label} unreadable after retries: {last}")


def load_state():
    try:
        with open(STATE_PATH) as handle:
            return json.load(handle)
    except (OSError, json.JSONDecodeError):
        return {"counter": 0, "peak_equity": 0.0}


def save_state(state):
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w") as handle:
        json.dump(state, handle)
    os.replace(tmp, STATE_PATH)


def candle_closes(pair):
    """Hourly closes from Kraken public data, oldest first."""
    url = f"https://api.kraken.com/0/public/OHLC?pair={pair}&interval=60"
    data = read_with_retries(url, None, f"kraken {pair}", attempts=4)
    result = data.get("result", {})
    series = None
    for name, rows in result.items():
        if name != "last":
            series = rows
    if not series or len(series) < 30:
        return []
    return [float(row[4]) for row in series]


def coin_score(closes):
    """Drift per unit of wiggle over roughly the last day and a half."""
    window = closes[-37:]
    if len(window) < 30 or window[0] <= 0:
        return 0.0, closes[-1] if closes else 0.0
    drift = math.log(window[-1] / window[0])
    steps = [math.log(b / a) for a, b in zip(window, window[1:]) if a > 0 and b > 0]
    if len(steps) < 20:
        return 0.0, window[-1]
    mean = sum(steps) / len(steps)
    var = sum((s - mean) ** 2 for s in steps) / len(steps)
    wiggle = math.sqrt(var) * math.sqrt(len(steps))
    if wiggle <= 1e-9:
        return 0.0, window[-1]
    return drift / wiggle, window[-1]


def target_weights(scores):
    """Turn scores into signed weights inside the gross and net caps."""
    raw = {}
    for symbol, score in scores.items():
        # Soft squash: a score near one already earns most of its cap,
        # extremes cannot dominate the book.
        raw[symbol] = PER_COIN_CAP * math.tanh(score * 1.15)
    gross = sum(abs(w) for w in raw.values())
    if gross > GROSS_CAP:
        scale = GROSS_CAP / gross
        raw = {s: w * scale for s, w in raw.items()}
    net = sum(raw.values())
    if abs(net) > NET_CAP:
        # Shrink only the crowded side so hedges keep their shape.
        crowded = 1.0 if net > 0 else -1.0
        excess = abs(net) - NET_CAP
        side_total = sum(w for w in raw.values() if w * crowded > 0) * crowded
        if side_total > 0:
            trim = max(0.0, 1.0 - excess / side_total)
            raw = {s: (w * trim if w * crowded > 0 else w) for s, w in raw.items()}
    return raw


def position_values(payload):
    """Map symbol -> signed market value in dollars from /v1/positions."""
    rows = payload.get("positions", payload if isinstance(payload, list) else [])
    values = {}
    for row in rows:
        symbol = row.get("symbol", "")
        qty = float(row.get("qty", row.get("quantity", 0)) or 0)
        mark = float(row.get("mark_price", row.get("price", 0)) or 0)
        value = row.get("market_value")
        values[symbol] = float(value) if value is not None else qty * mark
    return values


def equity_of(payload):
    for field in ("equity", "account_equity", "net_liquidation", "balance"):
        if payload.get(field) is not None:
            return float(payload[field])
    account = payload.get("account", {})
    for field in ("equity", "account_equity", "balance"):
        if account.get(field) is not None:
            return float(account[field])
    raise RuntimeError(f"no equity field in account payload: {sorted(payload)}")


def place_order(key, state, symbol, delta_usd, price):
    """Send one tagged market order sized by the dollar gap."""
    qty = abs(delta_usd) / price
    state["counter"] = int(state.get("counter", 0)) + 1
    tag = f"mf1.{RACE_TAG}.{state['counter']}"
    payload = {
        "symbol": symbol,
        "side": "buy" if delta_usd > 0 else "sell",
        "type": "market",
        "qty": f"{qty:.8f}",
        "time_in_force": "gtc",
        "asset_class": "crypto",
        "client_order_id": tag,
    }
    save_state(state)
    reply = http_json(API_ROOT + "/v1/orders", key=key, payload=payload)
    order = reply.get("order", reply)
    print(f"order {symbol} {'buy' if delta_usd > 0 else 'sell'} "
          f"${abs(delta_usd):,.2f} tag={tag} status={order.get('status')}")
    return order


def run_cycle():
    key = os.environ.get("CT_API_KEY", "")
    if not key:
        raise SystemExit("CT_API_KEY is not set")
    state = load_state()
    account = read_with_retries(API_ROOT + "/v1/account", key, "account")
    equity = equity_of(account)
    positions = position_values(
        read_with_retries(API_ROOT + "/v1/positions", key, "positions"))
    peak = max(float(state.get("peak_equity", 0.0)), equity)
    state["peak_equity"] = peak
    save_state(state)
    gross_now = sum(abs(v) for v in positions.values())
    net_now = sum(positions.values())
    print(f"equity ${equity:,.2f} gross {gross_now / equity:.2%} "
          f"net {net_now / equity:+.2%} positions {len(positions)}")

    flattening = FLATTEN or (peak > 0 and equity < peak * (1 - DRAWDOWN_STOP))
    if flattening:
        print("flatten mode: closing every open coin position")
        weights = {symbol: 0.0 for symbol in COINS}
        prices = {}
        for symbol, pair in COINS.items():
            closes = candle_closes(pair)
            prices[symbol] = closes[-1] if closes else 0.0
    else:
        scores, prices = {}, {}
        for symbol, pair in COINS.items():
            try:
                score, price = coin_score(candle_closes(pair))
            except Exception as err:  # one dead feed must not kill the cycle
                print(f"skip {symbol}: price history failed ({err})")
                continue
            if price > 0:
                scores[symbol] = score
                prices[symbol] = price
                print(f"score {symbol} {score:+.3f} price {price:g}")
        if len(scores) < 3:
            raise SystemExit("too few price feeds answered; no orders sent")
        weights = target_weights(scores)

    sent = 0
    for symbol in COINS:
        if symbol not in prices or prices[symbol] <= 0:
            continue
        target_usd = weights.get(symbol, 0.0) * equity
        delta = target_usd - positions.get(symbol, 0.0)
        if abs(delta) < MIN_TRADE_USD and not flattening:
            continue
        if abs(delta) < 25.0:
            continue
        delta = max(-MAX_ORDER_USD, min(MAX_ORDER_USD, delta))
        try:
            place_order(key, state, symbol, delta, prices[symbol])
            sent += 1
        except Exception as err:
            # The order may or may not have landed; never resend it.
            print(f"order {symbol} outcome unconfirmed: {err}")
    print(f"cycle done, orders sent {sent}")


if __name__ == "__main__":
    run_cycle()
