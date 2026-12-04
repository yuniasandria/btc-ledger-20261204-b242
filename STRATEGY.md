# BTC Ledger — Strategy Note

## Goal
Maximize final BTC × (1 − worst drawdown) trading ETH/SOL/RAY vs BTC on 15m candles, 1.0 BTC paper, 0.3% fee per trade, fills at the next candle open. The score is final BTC penalized by worst drawdown, so drawdown control matters as much as gain.

## Market read (practice window)
All three alts rose vs BTC (ETH +9.5%, SOL +7.1%, RAY +9.9%): flat chop bars 0–216, strong rally bars 216–276, fade to 288. The three assets are one factor (correlations 0.90–0.98), so the bot holds one position at a time with 100% of cash.

## Two regimes
- SWING (chop): enter on a dip ≥ 1.5% below the 12-bar high while EMA(4) is rising. Exit at +3% take-profit, 2% trailing stop, or a hard stop 1% below entry.
- TREND (rally-ride): enter when EMA(4) > EMA(24), price > EMA(4), and 16-bar momentum ≥ +2%. No fixed take-profit; 2% trailing stop, 1% hard stop, and a prove-it exit (out if not +1.5% within 12 bars).

## Risk controls
- Circuit breaker: stop opening new trades after 2 consecutive losing trades.
- Profit lock: once equity peak ≥ 1.03, stop out if equity falls below peak minus max(2%, half the peak gain).
- Fills: pending orders tracked per asset and filled at the next candle open, exactly as the harness fills; positions marked net of the 0.3% exit fee.

## Validation (grade-local, practice window)
Score 1,117,378,944,121 pBTC (final 1.1535 BTC, worst DD 3.1341%, 11 trades, 0 rejected decisions). Beats rank 1 by +6.2% and the rank-3 bar by +7.7%. Walk-forward: both halves clear the rank-3 bar. Downside is bounded by the strike rule and the profit lock.
