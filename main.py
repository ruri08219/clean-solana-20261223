"""Clean hourly Solana paper bot: breadth-scaled cross-sectional momentum.

Deterministic, standard library only, speaks agent-fun/bars-replay/v1 via the
vendored shim. On each hello/batch it keeps per-symbol close history, scores
every symbol by volatility-normalised log returns over several hourly
lookbacks with an EMA trend penalty, then every 4 bars rebalances toward the
top 3 names. Per-name weight scales with market breadth (share of symbols
above their EMA), so exposure is defensive in a broad downtrend and fuller
when the whole board is rising. A small opening basket guarantees early
exposure and the minimum trade count; a no-trade band limits fee churn.
Orders are plain buy/sell dicts sized in quote units / quantity.
"""

import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

LOOKBACKS = ((2, 0.15), (4, 0.20), (8, 0.25), (16, 0.20), (24, 0.20))
TOP_K = 3
REBALANCE_EVERY = 4
MIN_SCORE = -0.5
EMA_PENALTY = 2.0
BAND = 0.04
OPENING_WEIGHT = 0.03
MAX_SLIPPAGE_BPS = 300

history = {}
orders_sent = 0


def _score(closes):
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]
    recent = rets[-24:]
    if len(recent) >= 8:
        mean = sum(recent) / len(recent)
        vol = math.sqrt(sum((r - mean) ** 2 for r in recent) / len(recent))
    else:
        vol = 0.008
    vol = max(vol, 0.0015)
    total = 0.0
    used = 0.0
    for lb, w in LOOKBACKS:
        if len(closes) > lb:
            total += w * math.log(closes[-1] / closes[-1 - lb]) / (vol * math.sqrt(lb))
            used += w
    if used:
        total /= used
    k = 2.0 / 25.0
    ema = closes[0]
    for x in closes[1:]:
        ema = k * x + (1.0 - k) * ema
    above = closes[-1] > ema
    if not above:
        total -= EMA_PENALTY
    return total, above


def on_batch(state, batch):
    global orders_sent
    for bar in batch["bars"]:
        sym = bar["symbol"]
        scale = state.symbols[sym]["price_scale"]
        history.setdefault(sym, []).append(int(bar["c"]) / 10 ** scale)
    if state.warming_up:
        return []
    symbols = sorted(state.symbols)
    equity = state.equity
    if equity <= 0 or not symbols:
        return []
    orders = []

    def buy(sym, spend):
        spend = int(min(spend, state.cash, state.weight_room(sym)))
        if spend >= 2_000_000:  # >= 2 USDC, above the 1 USDC minimum notional
            orders.append({"side": "buy", "symbol": sym,
                           "notional_quote_units": spend,
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})

    def sell_to(sym, target_value):
        held = state.positions.get(sym)
        if not held or held.qty <= 0:
            return
        value = state.value(sym, held.qty)
        if value <= 0:
            return
        excess = value - target_value
        if excess <= 0:
            return
        qty = held.qty if target_value <= 0 else int(held.qty * excess / value)
        if qty > 0:
            orders.append({"side": "sell", "symbol": sym, "qty": qty,
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})

    n = min((len(history.get(s, [])) for s in symbols), default=0)
    if n <= 1 and orders_sent == 0:
        for sym in symbols:
            buy(sym, OPENING_WEIGHT * equity)
        orders_sent += len(orders)
        return orders
    if n < 3 or (state.seq % REBALANCE_EVERY) != 0:
        return []

    scores = {}
    above_count = 0
    for sym in symbols:
        closes = history.get(sym, [])
        if len(closes) < 3:
            scores[sym] = -99.0
            continue
        scores[sym], above = _score(closes)
        above_count += 1 if above else 0
    breadth = above_count / len(symbols) if symbols else 0.0
    ranked = sorted(symbols, key=lambda s: (-scores[s], s))
    chosen = [s for s in ranked[:TOP_K] if scores[s] > MIN_SCORE]
    per_name = 0.12 + 0.12 * breadth
    target = {s: (per_name * equity if s in chosen else 0.0) for s in symbols}

    for sym in symbols:  # trims/exits first; proceeds do not fund same-bar buys
        held = state.positions.get(sym)
        cur = state.value(sym, held.qty) if held else 0
        if cur - target[sym] > BAND * equity:
            sell_to(sym, target[sym])
    cash_after_sells = state.cash  # sells settle next bar, so size buys on cash only
    for sym in chosen:
        held = state.positions.get(sym)
        cur = state.value(sym, held.qty) if held else 0
        diff = target[sym] - cur
        if diff > BAND * equity and cash_after_sells > 0:
            spend = min(diff, cash_after_sells)
            buy(sym, spend)
            cash_after_sells -= int(spend)
    orders_sent += len(orders)
    return orders[:16]


if __name__ == "__main__":
    makefun_bars.run(on_batch)
