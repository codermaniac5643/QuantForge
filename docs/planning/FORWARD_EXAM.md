# Forward exam for the paper accounts

**Audience:** the project owner, and anyone judging the project later.
**Written:** 2026-12-07, before the accounts were opened. It is not edited after that except to record results and dated amendments, each marked as one.

Paper trading is the only unseen test left: 2023-2026 has been seen for every strategy.

## The accounts

| Account | Strategy | Role |
|---|---|---|
| `paper_mix` | Half Momentum 30 rebuild, half Low Volatility 30 rebuild | The strategy under test |
| `paper_momentum` | Momentum 30 rebuild alone | Comparison |
| `paper_lowvol` | Low Volatility 30 rebuild alone | Comparison |
| Nifty 200 with dividends | Not an account: the index cannot be bought in the simulator, so it is a benchmark line computed from NSE's total-return index | Benchmark |

Rules for all of them: simulated ₹25,00,000 each, Dhan delivery costs (`india_dhan_delivery`), dividends counted before tax, decisions at the close of a review day and trades at the next trading day's open, whole shares. The rules and experiment files are fixed by a hash at opening; a change means a new account.

## Start

The accounts start on 2026-12-04 (the last day with data) holding cash. The first review is the close of 2026-12-31, traded at the open of the next trading day. Reviews follow the quarter ends, June and December for momentum.

## What is judged

For each account, from the start to each checkpoint, the same four marks used in every backtest, against the benchmark:

1. Worst drawdown within 35%.
2. Yearly return above the benchmark's.
3. Sharpe ratio above the benchmark's.
4. Return for each unit of drawdown above the benchmark's.

On top of the four marks, every report shows: the share of the exam elapsed, the number of reviews seen, costs paid, how far each account's day-by-day record sits from the backtest's own, and the tuning counter below.

## Checkpoints

6 months (about 4 June 2027) and 12 months (about 3 December 2027), as agreed. At a checkpoint the result is reported against the four marks. Nothing is stopped, changed or tuned because of it.

**A caution the owner raised and the figures support:** these strategies beat their index in about 55% of one-year windows and about 90% of five-year windows in the backtests. A single year, and especially six months with only two reviews, is weak evidence either way. I propose adding checkpoints at 24 and 36 months and treating the 36-month result as the real exam. This is a proposal until the owner agrees.

## Rules for the exam

- No account's rules, costs or fill price change. A change is made in a new account with a new start date, and its own exam.
- Chat can change operating settings and risk overlays (see the bot plan). Each risk change counts as a tuning change and the count appears in every report.
- A failure (stale data, a ledger that no longer matches) freezes the account and is reported; frozen days are not skipped silently.
- Results are reported whether good or bad.

## Amendment 1 (2026-12-07): two more checkpoints

Agreed by the owner on 2026-12-07, before the first trade. The original text above is unchanged.

| Checkpoint | About | Status |
|---|---|---|
| 6 months | 4 June 2027 | Progress report: too early to conclude |
| 12 months | 4 December 2027 | Progress report: too early to conclude |
| **24 months** | 4 December 2028 | Exam checkpoint |
| **36 months** | 4 December 2029 | **The exam: this is the result to show as the verdict** |

Why: in the 2011-2022 backtest the mix beat the Nifty 200 in about 54% of one-year, 78% of three-year and 91% of five-year windows, so a year is close to a coin flip and three years is a fair test. The four pass marks, the benchmark and the exam rules are unchanged. Early results may be shown, labelled as not conclusive.
