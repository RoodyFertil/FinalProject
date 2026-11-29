# Backtest results (synthetic data)

Seed 7, 40 ingredients, 150 days each, 35-day warm-up not scored.
Command: `python -m ingredient_runway backtest`. Re-running with the same seed gives the same numbers.

**This is a test of the rules against a data generator I wrote. It is not evidence about real restaurants.** The generator and the rules were written by the same author; see docs/LIMITATIONS.md.

## Headline

| Measure | Value |
|---|---|
| Delivery cycles scored | 1147 |
| Cycles with a stock-out | 103 |
| Stock-outs on the first morning of the cycle (nothing earlier to warn on; excluded from the target) | 1 |
| Catchable stock-outs | 102 |
| Catchable stock-outs flagged on an earlier morning | 97 (95.1%) |
| Median / min lead time before the stock-out (days) | 2 / 1 |
| Cycles flagged but no stock-out occurred | 96 of 1044 stock-out-free cycles (9.2%) |
| Mornings where the system would say Needs Verification | 0 of 4327 |

Target from the Solution Design Report: at least 80% of catchable stock-outs flagged. **Met on this data.**

## By demand profile

| Profile | Cycles | Stock-outs | Catchable | Caught | Recall | Flag with no stock-out |
|---|---|---|---|---|---|---|
| stable | 325 | 7 | 7 | 7 | 100.0% | 9 |
| surging | 311 | 79 | 78 | 73 | 93.6% | 51 |
| volatile | 251 | 9 | 9 | 9 | 100.0% | 19 |
| weekend | 260 | 8 | 8 | 8 | 100.0% | 17 |

## How to read this

- Recall is measured only on catchable stock-outs. Stock-outs already present on the first morning of a cycle are reported but cannot be warned about by a morning count.
- Counts are assumed correct and entered every morning. The product works with less frequent counts; this backtest does not model that, so real recall is likely lower.
- Usage during a stock-out is censored (you cannot use what you do not have), as in a real kitchen.
- Flagged-with-no-stock-out cycles are not all false alarms: a flag may have led staff to act. The synthetic cooks here never act, so the measure is an upper bound on alert noise.
