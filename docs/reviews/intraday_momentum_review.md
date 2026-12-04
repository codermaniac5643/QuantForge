# Manual Review: Beat the Market, an intraday momentum strategy

| | |
|---|---|
| Authors | Zarattini, Aziz and Barbon (SSRN 4824172, version of 22 September 2025) |
| Approved spec | version 1, `04909e59-be9e-44db-86ea-923b09af2609` (approved 2026-12-04 by Claude on your delegation; corrected by hand and formulas compared with the PDF) |
| Paper ID | `2744d852-ef53-461c-ae9e-4696cfe16a4f` |
| Instrument | SPY (S&P 500 ETF) |
| Direction | Long and short |
| Timeframe | 1-minute bars; decisions on the hour and half hour; flat overnight |

Page numbers refer to the PDF. Rule IDs in brackets point to the spec.

## 1. The normal range ("Noise Area"), pp.6-7

For each time of day, take the average absolute move from the day's open to that time over the last 14 days `[entry_1, entry_2]`.

- Upper boundary = the higher of today's open and yesterday's 16:00 close, plus that average move.
- Lower boundary = the lower of the two, minus that average move `[entry_5]`.

## 2. Buy and sell short, p.9

- Price above the range: go long. Below it: go short `[entry_6]`.
- Only at HH:00 and HH:30 `[entry_7]`.

## 3. Stop and exit, pp.9 and 13

- Long: close below the higher of the upper boundary and VWAP. Short: close above the lower of the lower boundary and VWAP `[exit_6]`.
- Stops act only at HH:00 and HH:30 `[exit_3]`.
- Everything is closed at 16:00 `[exit_1]`.

## 4. Position size, p.15

Shares = yesterday's equity × the smaller of 4 and (2% ÷ SPY's daily volatility over 14 days), divided by today's open `[size_3 to size_6]`.

## 5. Costs and test, pp.6 and 10

$0.0035 commission and $0.001 slippage per share, $100,000 starting capital, May 2007 to April 2024.

## 6. Paper's results (Tables 1-4)

| | Final version | Current band + VWAP, full size | Opposite band, full size | SPY held |
|---|---|---|---|---|
| Total return | 1,985% | 380% | 178% | 227% |
| Yearly return | 19.6% | 9.7% | 6.2% | 7.2% |
| Volatility | 14.3% | 7.7% | 10.9% | 20.2% |
| Sharpe | 1.33 | 1.24 | 0.61 | 0.45 |
| Worst drawdown | 25% | 12% | 21% | 56% |
| Trades | 7,668 | 7,668 | 5,494 | |

## 7. Open before a backtest (your choices)

| # | Question | Why |
|---|---|---|
| 1 | How is VWAP calculated? | No formula in the paper; footnote 2, p.13: market-hours data only |
| 2 | Which instrument and which futures month? | You plan Nifty futures with volume; the paper trades SPY |
| 3 | Indian market times in place of 9:30 and 16:00 | The paper uses US hours |
| 4 | Costs | The paper's per-share charges don't apply to futures |
| 5 | Does your 2% stop apply? | The paper has a trailing stop and a daily exit but no stop from the buy price |
| 6 | A day with no price at a decision time, or an exact touch of a boundary | Not stated |

The paper's parameters were studied on the same history (Section 4.4 finds a wider range gives a better Sharpe in hindsight).

### Decided by the user (2026-12-04), for the NIFTYBEES test

| Question | Decision |
|---|---|
| Bad opening prices ([data notes](../spec/BACKTEST_DATA.md)) | The day's open is the **closing price of the first (09:15) minute**. This departs from the paper's rule |
| Special short sessions | **Skipped** |

Both must be recorded as decisions in the contract when it is written. Not built yet.

Result of the NIFTYBEES test (2026-12-04): profitable before costs, losing at Indian retail costs. See [backtest runs](../spec/BACKTEST_RUNS.md).

## 8. What was corrected by hand

The first extraction (2026-12-04, about $0.04) mixed three versions of the strategy in the base rules, missed the drawdowns and the SPY comparison, and flagged "VM" and "Short" as undefined. The final version is now the base; earlier stages are modifications.
