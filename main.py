"""clean-solana-20261223 — breadth-scaled cross-sectional momentum.

Hourly bars-replay entry for seven symbols (FARTCOIN, JITOSOL, POPCAT,
RAY, SOL, WETH, WIF) on 10,000 USDC. The dev window is a broad
downtrend (equal-weight buy-and-hold roughly -8.5%), so the strategy is
defensive: it only holds the strongest few names, sizes exposure by
market breadth, and keeps most capital in cash when breadth is weak.

Mechanics:
  * A small opening basket (3% of equity per symbol) guarantees early
    exposure and the minimum trade count.
  * Every 4 bars it rebalances into the top 3 symbols by
    volatility-normalised multi-horizon momentum, provided their score
    clears a floor. Per-name target weight scales with breadth (the
    fraction of symbols trading above their 24-bar EMA).
  * A 4%-of-equity no-trade band avoids churn from fees/slippage.
  * Trims/exits are sent before buys, and buys spend only cash already
    on hand (sale proceeds settle next bar).

Standard library only, fully deterministic.
"""

import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bars  # noqa: E402

# (lookback in hours, weight) for the momentum score.
LOOKBACKS = ((2, 0.15), (4, 0.20), (8, 0.25), (16, 0.20), (24, 0.20))
EMA_PERIOD = 24
EMA_K = 2.0 / (EMA_PERIOD + 1)
MIN_NOTIONAL = 2_000_000  # 2 USDC in quote units
MAX_ORDERS = 16
MAX_SLIPPAGE_BPS = 300

# Close-price history per symbol, accumulated across batches.
_history = {}
_ever_ordered = False


def _ema(closes):
    """Exponential moving average (period 24) over the closes given."""
    ema = closes[0]
    for price in closes[1:]:
        ema += EMA_K * (price - ema)
    return ema


def _volatility(closes):
    """Std-dev of the last 24 hourly log returns, floored.

    Falls back to a neutral 0.008 until there are at least 8 returns.
    """
    returns = [
        math.log(closes[i] / closes[i - 1])
        for i in range(1, len(closes))
        if closes[i] > 0 and closes[i - 1] > 0
    ][-24:]
    if len(returns) < 8:
        return 0.008
    mean = sum(returns) / len(returns)
    var = sum((r - mean) ** 2 for r in returns) / len(returns)
    return max(math.sqrt(var), 0.0015)


def _score(closes):
    """Vol-normalised multi-horizon momentum with a trend penalty."""
    if len(closes) < 3 or closes[-1] <= 0:
        return -99.0
    vol = _volatility(closes)
    total = 0.0
    weight_sum = 0.0
    for lookback, weight in LOOKBACKS:
        if lookback < len(closes) and closes[-1 - lookback] > 0:
            log_ret = math.log(closes[-1] / closes[-1 - lookback])
            total += weight * log_ret / (vol * math.sqrt(lookback))
            weight_sum += weight
    if weight_sum == 0:
        return -99.0
    score = total / weight_sum
    if closes[-1] < _ema(closes):
        score -= 2.0
    return score


def _room_notional(state, symbol, equity):
    """Max buy notional for a symbol, in quote units.

    weight_room is expected to return a notional cap; if it instead
    returns a small fraction (<= 1), treat it as a weight of equity.
    """
    try:
        room = state.weight_room(symbol)
    except Exception:
        return equity
    if room is None:
        return equity
    if isinstance(room, float) and 0.0 <= room <= 1.0:
        return int(equity * room)
    return int(room)


def _position_value(state, symbol):
    """Current position value in quote units (0 when flat)."""
    pos = state.positions.get(symbol) if state.positions else None
    qty = getattr(pos, "qty", 0) or 0
    if qty <= 0:
        return 0, 0
    try:
        value = int(state.value(symbol, qty))
    except Exception:
        value = 0
    return qty, max(value, 0)


def _buy_order(state, symbol, notional, cash, equity):
    """Build a buy order capped by cash and weight room, or None."""
    notional = int(min(notional, cash, _room_notional(state, symbol, equity)))
    if notional < MIN_NOTIONAL:
        return None
    return {
        "side": "buy",
        "symbol": symbol,
        "notional_quote_units": notional,
        "max_slippage_bps": MAX_SLIPPAGE_BPS,
    }


def on_batch(state, batch):
    """Return a list of orders for one hourly bar batch."""
    global _ever_ordered

    symbols = list(state.symbols.keys()) if state.symbols else []

    # Record this bar's closes first, even while warming up, so the
    # history is ready when trading starts.
    for bar in (batch or {}).get("bars", []):
        symbol = bar.get("symbol")
        if symbol is None or symbol not in state.symbols:
            continue
        scale = state.symbols[symbol].get("price_scale", 0)
        try:
            close = bar["c"] / (10 ** scale)
        except (KeyError, TypeError, ZeroDivisionError):
            continue
        if close > 0:
            hist = _history.setdefault(symbol, [])
            hist.append(close)
            # Bound memory on long runs: keep only the last 256 bars,
            # far beyond the 72h lookback the strategy actually uses.
            if len(hist) > 256:
                del hist[:-256]

    if not symbols:
        return []
    equity = int(state.equity or 0)
    if equity <= 0:
        return []
    if getattr(state, "warming_up", False):
        return []

    cash = int(state.cash or 0)
    max_hist = max((len(_history.get(s, [])) for s in symbols), default=0)

    # Opening basket: first batch, never ordered yet. 3% per symbol
    # guarantees exposure and helps clear the minimum-trades bar.
    if max_hist <= 1 and not _ever_ordered:
        orders = []
        for symbol in symbols:
            if len(orders) >= MAX_ORDERS:
                break
            if not _history.get(symbol):
                continue  # no close seen for it yet; cannot price a buy
            order = _buy_order(state, symbol, equity * 0.03, cash, equity)
            if order is not None:
                orders.append(order)
                cash -= order["notional_quote_units"]
        if orders:
            _ever_ordered = True
        return orders

    # Rebalance every 4 bars once there is a little history. Guard a
    # missing seq rather than crashing the whole run on it.
    seq = state.seq if isinstance(state.seq, int) else 0
    if seq % 4 != 0 or max_hist < 3:
        return []

    scores = {s: _score(_history.get(s, [])) for s in symbols}
    above = sum(
        1
        for s in symbols
        if len(_history.get(s, [])) >= 3
        and _history[s][-1] > _ema(_history[s])
    )
    breadth = above / len(symbols) if symbols else 0.0
    # Clamp defensively: breadth is a fraction, and the per-name target
    # must stay inside the 25% max-weight rule even if inputs drift.
    breadth = min(max(breadth, 0.0), 1.0)
    per_name_weight = min(0.12 + 0.12 * breadth, 0.24)

    ranked = sorted(symbols, key=lambda s: scores[s], reverse=True)
    targets = {}
    for symbol in ranked[:3]:
        # Never target a symbol with no usable price history, whatever
        # its score says.
        if scores[symbol] > -0.5 and len(_history.get(symbol, [])) >= 3:
            targets[symbol] = equity * per_name_weight

    band = equity * 0.04
    sells = []
    buys = []

    # Trims and exits first.
    for symbol in symbols:
        qty, value = _position_value(state, symbol)
        if qty <= 0 or value <= 0:
            continue
        target = targets.get(symbol, 0.0)
        excess = value - target
        if excess < band and target > 0:
            continue
        if target <= 0:
            sell_qty = qty
        else:
            unit_value = value / qty
            sell_qty = int(excess / unit_value) if unit_value > 0 else 0
            sell_qty = min(max(sell_qty, 0), qty)
        if sell_qty > 0:
            sells.append(
                {
                    "side": "sell",
                    "symbol": symbol,
                    "qty": int(sell_qty),
                    "max_slippage_bps": MAX_SLIPPAGE_BPS,
                }
            )

    # Then buys, spending only cash already on hand.
    for symbol, target in targets.items():
        _, value = _position_value(state, symbol)
        shortfall = target - value
        if shortfall < band:
            continue
        order = _buy_order(state, symbol, shortfall, cash, equity)
        if order is not None:
            buys.append(order)
            cash -= order["notional_quote_units"]

    orders = (sells + buys)[:MAX_ORDERS]
    if orders:
        _ever_ordered = True
    return orders


if __name__ == "__main__":
    makefun_bars.run(on_batch)
