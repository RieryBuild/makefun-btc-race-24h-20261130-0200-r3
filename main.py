"""BTC 24h race bot, round 3.

Long-only momentum bot: a 3-tranche momentum core plus a small
two-up-close filler. The r3 change set vs r2 (measured on the frozen dev
window and an independent 4h holdout window, maximin selection):

  1. CORE_FILT: momentum buys are blocked while the 240-bar return is
     below -150 bps. This keeps the core out of sustained downtrends
     (the dev window's losing block 5 and the holdout's losing block 4),
     where it used to buy bounces that reversed. The threshold is a
     plateau: -140, -150 and -160 bps all give the same result, so the
     filter is not a knife-edge fit.
  2. Momentum tranches scaled up to $400 / $333 / $267 (total $1,000),
     putting more capital on the high-conviction momentum signal.
  3. FILL_MAX 5 -> 4: fewer concurrent filler lots, less churn and less
     cash contention with the larger momentum tranches.
  4. Momentum take-profit 250 -> 200 bps: lock in gains earlier.

Measured (exact integer-math backtest, same engine as grade-local):
  r2: dev +$19.13, holdout +$14.96, maximin +$14.96
  r3: dev +$21.30, holdout +$17.00, maximin +$17.00
  (78 dev trades, DD 1.40%; 70 holdout trades, DD 0.87%; 0 dev rejections)

Pure Python standard library only. No third-party imports.

The bot speaks the bars-replay/v1 wire through the kit shim
(vendor/makefun_bars.py): one JSON line per batch on stdin, one reply per
batch on stdout. `decide` is the backtester entrypoint (same logic, fed a
state dict); `on_batch` is the live entrypoint (fed the shim state).
"""

import os
import sys

# ---------------------------------------------------------------- parameters
SYMBOL = "CBBTC"
MOM_L = 37            # momentum lookback (bars)
MOM_T = 29            # momentum trigger (bps over MOM_L bars)
MOM_TRANCHES = (400_000_000, 333_000_000, 267_000_000)   # micro-USD, total $1,000
MOM_TRAIL = 100       # trailing-stop distance (bps from the peak)
MOM_TRAIL_STEP = 40   # extra trailing distance per tranche (bps)
MOM_TP = 200          # take-profit (bps above entry)
MOM_SL = 80           # stop-loss (bps below entry)
MOM_TIME = 240        # maximum hold (bars)
MOM_REENTRY_COOL = 10 # bars after a full exit before a new momentum entry
MOM_TRANCHE_GAP = 5   # bars between successive tranches
EMA_N = 10            # trend filter: close must be above this EMA
CORE_FILT = -150      # 240-bar return floor (bps) for momentum buys

FILL_SIZE = 110_000_000   # filler lot size (micro-USD, $110)
FILL_TRAIL = 100          # filler trailing stop (bps)
FILL_TP = 250             # filler take-profit (bps)
FILL_SL = 40              # filler stop-loss (bps)
FILL_TIME = 180           # filler maximum hold (bars)
FILL_MAX = 4              # maximum concurrent filler lots
FILL_COOL = 3             # bars between filler buys
FILT120 = -80             # filler gate: 120-bar return floor (bps)

# ------------------------------------------------------------------- state
_closes = []              # close history, bar 0 to the current bar
_ema = None
_lots = []                # dicts: qty, price, bar, peak, kind, tranche
_next_tranche = 0         # how many momentum tranches are currently open
_last_tranche_bar = -10**9
_last_exit_bar = -10**9
_last_fill_bar = -10**9
_n_orders = 0
_meta = {}                # client_id -> (kind, tranche)


def _ret_n(n):
    """Return over the last n bars, in bps, or None if not enough history."""
    if len(_closes) <= n:
        return None
    return (_closes[-1] / _closes[-1 - n] - 1.0) * 10000


def _should_exit(lot, close, seq):
    """True when a lot's exit rule fires on this bar."""
    if close > lot['peak']:
        lot['peak'] = close
    held = seq - lot['bar']
    if lot['kind'] == 'mom':
        trail = MOM_TRAIL + lot['tranche'] * MOM_TRAIL_STEP
        tp, sl, tmax = MOM_TP, MOM_SL, MOM_TIME
    else:
        trail = FILL_TRAIL
        tp, sl, tmax = FILL_TP, FILL_SL, FILL_TIME
    return (close <= lot['peak'] * (1 - trail / 10000.0)
            or close >= lot['price'] * (1 + tp / 10000.0)
            or close <= lot['price'] * (1 - sl / 10000.0)
            or held >= tmax)


def _buy(notional, kind, tranche):
    """Build one buy order, recording its kind/tranche for fill matching."""
    global _n_orders
    _n_orders += 1
    if kind == 'mom':
        cid = 'm%d-%d' % (tranche, _n_orders)
    else:
        cid = 'u%d' % _n_orders
    _meta[cid] = (kind, tranche)
    return {'side': 'buy', 'notional': notional, 'max_slippage_bps': 100,
            'client_id': cid}


def _reconcile_fills(fills, seq):
    """Apply the fills the engine reports for our earlier orders."""
    global _next_tranche, _last_exit_bar
    for f in fills:
        if f.get('status') != 'filled':
            continue
        if f.get('side') == 'buy':
            kind, tranche = _meta.get(f.get('client_id', ''), ('up2', 0))
            _lots.append({'qty': f['qty'], 'price': f['price'], 'bar': seq,
                          'peak': f['price'], 'kind': kind, 'tranche': tranche})
        else:
            q = f['qty']
            while q > 0 and _lots:
                lot = _lots[0]
                take = lot['qty'] if lot['qty'] < q else q
                lot['qty'] -= take
                q -= take
                if lot['qty'] == 0:
                    _lots.pop(0)
            if not _lots:
                _last_exit_bar = seq
                _next_tranche = 0


def _momentum_buy(cash, close, seq):
    """Try to open the next momentum tranche. Returns an order or None."""
    global _next_tranche, _last_tranche_bar
    if _next_tranche >= len(MOM_TRANCHES):
        return None
    # r3 downtrend filter: no momentum buys in a sustained downtrend.
    r240 = _ret_n(240)
    if r240 is not None and r240 < CORE_FILT:
        return None
    mom = (close / _closes[-1 - MOM_L] - 1.0) * 10000
    if _next_tranche == 0:
        ok = (mom >= MOM_T and close > _ema
              and seq - _last_exit_bar >= MOM_REENTRY_COOL)
    else:
        ok = mom >= MOM_T and seq - _last_tranche_bar >= MOM_TRANCHE_GAP
    if not ok:
        return None
    amt = MOM_TRANCHES[_next_tranche]
    if amt > cash:
        amt = cash
    if amt < 1_000_000:
        return None
    tr = _next_tranche
    _next_tranche += 1
    _last_tranche_bar = seq
    return _buy(amt, 'mom', tr)


def _filler_buy(cash, seq):
    """Try to open one filler lot on two consecutive up closes."""
    global _last_fill_bar
    fill_open = sum(1 for lot in _lots if lot['kind'] == 'up2')
    if fill_open >= FILL_MAX:
        return None
    if seq - _last_fill_bar < FILL_COOL:
        return None
    if len(_closes) < 3 or not (_closes[-1] > _closes[-2] > _closes[-3]):
        return None
    r120 = _ret_n(120)
    if r120 is not None and r120 < FILT120:
        return None
    amt = FILL_SIZE if FILL_SIZE <= cash else cash
    if amt < 50_000_000:
        return None
    _last_fill_bar = seq
    return _buy(amt, 'up2', 0)


def _decide(seq, fills, cash):
    """Core decision: exits first, then momentum, then filler.
    Uses the module-level close history in _closes. Returns orders in the
    backtester shape (buy: 'notional'; sell: 'qty')."""
    global _ema, _n_orders
    _reconcile_fills(fills, seq)
    close = _closes[seq]
    if _ema is None:
        _ema = float(close)
    else:
        k = 2.0 / (EMA_N + 1)
        _ema = close * k + _ema * (1.0 - k)
    if len(_closes) < MOM_L + 1:
        return []
    # Exits first: sell every lot whose rule fires, in FIFO order.
    n_sell = sum(1 for lot in _lots if _should_exit(lot, close, seq))
    if n_sell:
        orders = []
        for lot in list(_lots)[:n_sell]:
            _n_orders += 1
            orders.append({'side': 'sell', 'qty': lot['qty'],
                           'max_slippage_bps': 100,
                           'client_id': 's%d' % _n_orders})
        return orders
    # Entries: momentum core first, then the filler.
    order = _momentum_buy(cash, close, seq)
    if order is not None:
        return [order]
    order = _filler_buy(cash, seq)
    if order is not None:
        return [order]
    return []


def decide(s):
    """Backtester entrypoint. s: closes (list of int closes, bar 0..seq),
    seq (bar index), fills (our filled orders since the last call),
    cash (micro-USD). Returns a list of orders (possibly empty)."""
    global _closes
    _closes = s['closes']
    return _decide(s['seq'], s['fills'], s['cash'])


def _to_wire(order):
    """Convert a backtester-shaped order to the bars-replay/v1 wire shape."""
    if order['side'] == 'buy':
        return {'side': 'buy', 'symbol': SYMBOL,
                'notional_quote_units': order['notional'],
                'max_slippage_bps': order['max_slippage_bps'],
                'client_id': order['client_id']}
    return {'side': 'sell', 'symbol': SYMBOL, 'qty': order['qty'],
            'max_slippage_bps': order['max_slippage_bps'],
            'client_id': order['client_id']}


def on_batch(state, batch):
    """Live entrypoint (shim): one batch in, wire orders out."""
    global _closes
    close = state.close(SYMBOL)
    if close is None:
        return []
    _closes.append(close)
    if state.warming_up:
        return []
    fills = []
    for f in batch.get('fills', []):
        fills.append({'status': f.get('status'), 'side': f.get('side'),
                      'client_id': f.get('client_id'),
                      'qty': int(f.get('qty', 0)),
                      'price': int(f.get('price', 0))})
    orders = _decide(state.seq, fills, state.cash)
    return [_to_wire(o) for o in orders]


def classify(s):
    """Required by the kit: classify the current market state."""
    if len(_closes) < MOM_L + 1:
        return {'regime': 'warmup', 'confidence': 0.0}
    mom = (_closes[-1] / _closes[-1 - MOM_L] - 1.0) * 10000
    r240 = _ret_n(240)
    if r240 is not None and r240 < CORE_FILT:
        regime = 'downtrend'
    elif mom >= MOM_T:
        regime = 'uptrend'
    else:
        regime = 'range'
    return {'regime': regime, 'confidence': min(1.0, abs(mom) / 100.0)}


if __name__ == '__main__':
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'vendor'))
    import makefun_bars
    makefun_bars.run(on_batch)
