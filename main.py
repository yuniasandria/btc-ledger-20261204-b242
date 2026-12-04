#!/usr/bin/env python3
"""BTC ledger bot: dip-bounce swing + trend-ride, with drawdown discipline.

Reads one JSON decision request per line on stdin:
  {"asset": "ETH"|"SOL"|"RAY", "t": <close ms>, "open": "<int>",
   "high": "<int>", "low": "<int>", "close": "<int>", "volume": "0"}
Answers each line with exactly one JSON object:
  {"action": "hold"} | {"action": "buy", "pct": N} | {"action": "sell", "pct": N}

Design (built from the practice window's own structure, not from any other
entry). The three alts move together against BTC and drift in choppy legs,
with occasional sharp dips that bounce and occasional strong multi-hour
rallies. The bot sits in BTC (flat, zero drawdown) most of the time and
only steps in on two shapes:
  * SWING: price fell at least 1.5% below its 12-bar high and the short
    trend average is turning back up. Take profit at +3%, trailing give-back
    2%, hard stop 1% below entry. This is the chop trade.
  * TREND: the short average is above the long average, price is above the
    short average, and the 16-bar momentum is at least +2%. No fixed take
    profit: ride with a 2% trailing give-back and a 1% hard stop, and if the
    trade has not gained 1.5% within 12 bars, exit (prove it or leave).
One position at a time, full cash, because the three assets are one factor.
Two circuit breakers keep a bad window from bleeding the ledger:
  * after 2 consecutive losing trades the bot stops opening new trades;
  * an equity profit lock: once equity peaks above 1.03, the bot stops if
    equity falls below the peak minus the larger of 2% or half the peak gain.
Fills are modelled exactly as the harness does them (next candle open,
0.3% fee each way, open positions marked net of the exit fee), so the bot's
internal bookkeeping tracks pending fills per asset.
No randomness, no clock, no network: the same input stream always yields
the same decisions, byte for byte.
"""
import sys
import json

FAST = 4
SLOW = 24
WIN = 12
DIP = 0.015
TAKE_PROFIT = 0.03
TRAIL = 0.02
SWING_STOP = 0.01
TREND_STOP = 0.01
TREND_MOM = 0.02
PROVE_BARS = 12
PROVE_GAIN = 0.015
COOL = 6
SIZE = 100
LOCK_ARM = 1.03
MAX_STRIKES = 2
FEE = 0.003


def ema_series(values, period):
    k = 2.0 / (period + 1.0)
    out = []
    e = float(values[0])
    for v in values[1:]:
        e = v * k + e * (1.0 - k)
        out.append(e)
    return out


def main():
    closes = {"ETH": [], "SOL": [], "RAY": []}
    last_close = {"ETH": 0.0, "SOL": 0.0, "RAY": 0.0}
    cash = 1.0
    pos = {"ETH": 0.0, "SOL": 0.0, "RAY": 0.0}
    pending = {}
    entry_px = {"ETH": 0.0, "SOL": 0.0, "RAY": 0.0}
    peak_px = {"ETH": 0.0, "SOL": 0.0, "RAY": 0.0}
    cool_until = {"ETH": -1, "SOL": -1, "RAY": -1}
    mode = {"ETH": None, "SOL": None, "RAY": None}
    held = {"ETH": 0, "SOL": 0, "RAY": 0}
    bar = {"ETH": -1, "SOL": -1, "RAY": -1}
    eq_peak = 1.0
    locked = False
    strikes = 0
    out = sys.stdout

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception:
            out.write('{"action":"hold"}\n')
            out.flush()
            continue
        asset = req.get("asset")
        if asset not in closes:
            out.write('{"action":"hold"}\n')
            out.flush()
            continue
        try:
            px = float(req["close"])
            op = float(req["open"])
        except Exception:
            out.write('{"action":"hold"}\n')
            out.flush()
            continue
        bar[asset] += 1
        i = bar[asset]

        # Apply any pending fill for this asset at this candle's open,
        # exactly as the harness fills a decision (next candle open, fee).
        if asset in pending:
            side, frac = pending.pop(asset)
            if side == "buy" and cash > 0.0:
                spend = cash * frac
                if spend > 0.0 and op > 0.0:
                    pos[asset] += spend * (1.0 - FEE) / op
                    cash -= spend
            elif side == "sell" and pos[asset] > 0.0:
                units = pos[asset] * frac
                cash += units * op * (1.0 - FEE)
                pos[asset] -= units

        closes[asset].append(px)
        last_close[asset] = px
        hist = closes[asset]

        # Portfolio value in BTC, open positions marked net of exit fee.
        val = cash
        for a in closes:
            if pos[a] > 0.0 and last_close[a] > 0.0:
                val += pos[a] * last_close[a] * (1.0 - FEE)
        if val > eq_peak:
            eq_peak = val
        if eq_peak >= LOCK_ARM:
            floor = eq_peak - max(0.02, 0.5 * (eq_peak - 1.0))
            if val <= floor:
                locked = True

        action = "hold"
        pct = 0
        if pos[asset] > 0.0:
            held[asset] += 1
            if px > peak_px[asset]:
                peak_px[asset] = px
            gain = px / entry_px[asset] - 1.0 if entry_px[asset] > 0 else 0.0
            give = px / peak_px[asset] - 1.0 if peak_px[asset] > 0 else 0.0
            exit_now = False
            if mode[asset] == "swing":
                if gain >= TAKE_PROFIT or give <= -TRAIL or gain <= -SWING_STOP:
                    exit_now = True
            else:
                if give <= -TRAIL or gain <= -TREND_STOP:
                    exit_now = True
                if held[asset] >= PROVE_BARS and gain < PROVE_GAIN:
                    exit_now = True
            if exit_now or locked:
                if gain * (SIZE / 100.0) < 0:
                    strikes += 1
                else:
                    strikes = 0
                cool_until[asset] = i + COOL
                peak_px[asset] = 0.0
                entry_px[asset] = 0.0
                mode[asset] = None
                held[asset] = 0
                action = "sell"
                pct = 100
        else:
            if not locked and strikes < MAX_STRIKES and i >= cool_until[asset]:
                any_pos = any(pos[a] > 0.0 for a in pos) or any(
                    s == "buy" for (s, _f) in pending.values()
                )
                if not any_pos and len(hist) > 25:
                    f = ema_series(hist, FAST)
                    slow = ema_series(hist, SLOW)[-1]
                    fast_now = f[-1]
                    fast_prev = f[-2]
                    mom16 = px / hist[-17] - 1.0
                    if fast_now > slow and px > fast_now and mom16 >= TREND_MOM:
                        entry_px[asset] = px
                        peak_px[asset] = px
                        mode[asset] = "trend"
                        held[asset] = 0
                        action = "buy"
                        pct = SIZE
                    else:
                        hi = max(hist[-WIN:])
                        dip = px / hi - 1.0
                        if dip <= -DIP and fast_now > fast_prev:
                            entry_px[asset] = px
                            peak_px[asset] = px
                            mode[asset] = "swing"
                            held[asset] = 0
                            action = "buy"
                            pct = SIZE

        if action == "buy":
            out.write('{"action":"buy","pct":%d}\n' % pct)
            pending[asset] = ("buy", pct / 100.0)
        elif action == "sell":
            out.write('{"action":"sell","pct":%d}\n' % pct)
            pending[asset] = ("sell", pct / 100.0)
        else:
            out.write('{"action":"hold"}\n')
        out.flush()


if __name__ == "__main__":
    main()
