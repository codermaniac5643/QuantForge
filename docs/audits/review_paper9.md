# Strategy Review Sheet

**Strategy ID:** `c8228a51-fa5a-489e-8d90-0156d500b550`  
**Paper ID:** `8784b5a1-38ee-4833-a234-1819388e82e8`  
**Version:** 9  
**Variant:** `base`  
**Status:** `StrategyStatus.UNDER_REVIEW`  
**Extracted by:** `llm_assisted`  
**File:** `research_library/8784b5a1-38ee-4833-a234-1819388e82e8/strategy/spec_v9.json`  

## Review Checklist

✅ **1.** Every rule has a valid provenance label.
✅ **2.** Every 'inferred' rule has evidence recorded.
✅ **3.** No 'quantforge_added' rules appear in the base spec.
✅ **4.** Missing pillars are recorded in missing_components, not silently skipped.
❌ **5.** The completeness classification matches the actual coverage.
   > Class is 'research_only' but rules were extracted — consider a more specific completeness class.
✅ **6.** The methodology assessment is present and internally consistent.

**Overall:** ❌ CHECKLIST FAILED

## Completeness

**Class:** `research_only`  

| Pillar | Coverage |
|--------|----------|
| `market_regime` | ❌ `absent` |
| `market_eligibility` | ⚡ `partial` |
| `asset_selection` | ✅ `present` |
| `entry_signal` | ✅ `present` |
| `position_sizing` | ✅ `present` |
| `risk_management` | ✅ `present` |
| `exit` | ⚡ `partial` |
| `portfolio` | ✅ `present` |
| `backtesting` | ✅ `present` |

## Extracted Rules

### Market Regime (absent)
*Source:* Section 3, p.4  
*Missing note:* No market-regime classification is provided in the supplied sections.  

*(no rules extracted)*  

### Market Eligibility (partial)
*Source:* Section 3, p.4  
*Missing note:* The supplied sections do not state which market regimes permit new entries or a maximum number of simultaneous positions.  

**eligibility_1** 📗 `explicit`
> Constrain total portfolio exposure to a maximum leverage limit of 200%.
> *Source ref:* Section 3, p.4  
> *Formula:* `N
X
j=1
ωj,t ≤200%.`  

**eligibility_2** 📗 `explicit`
> Set asset weights using volatility scaling, with each asset's volatility measured as 14-day rolling volatility.
> *Source ref:* Section 3, p.4  
> *Formula:* `ωj,t = TargetVol
σj,t`  
> *Data inputs:* 14-day rolling volatility of asset j; the input series for the volatility calculation is not identified.  
> *Notes:* Formula incomplete — TargetVol undefined. Parameter not found: input series for volatility calculation. Parameter not found: volatility calculation method. Parameter not found: smoothing type.  

**eligibility_3** 📗 `explicit`
> If the leverage constraint is violated, rescale weights proportionally.
> *Source ref:* Section 3, p.4  
> *Formula:* `ω∗
j,t =
ωj,t
Exposure · 200%.`  
> *Notes:* Formula incomplete — Exposure undefined.  

### Asset Selection (present)
*Source:* Section 2.1, p.2  

**universe_1** 📗 `explicit`
> Use 48 industry portfolios formed from NYSE, AMEX, and NASDAQ stocks assigned to industries based on their four-digit SIC codes from the previous year.
> *Source ref:* Section 2.1, p.2  

**universe_2** 📗 `explicit`
> Rebalance each industry portfolio annually based on market capitalization.
> *Source ref:* Section 2.1, p.2  

### Entry Signal (present)
*Source:* Section 3, p.4  

**entry_1** 📗 `explicit`
> Initiate a long position when the closing price at t is greater than or equal to the upper band at t−1.
> *Source ref:* Section 3, p.4  
> *Formula:* `Pt,j ≥UpperBandt−1,j.`  
> *Data inputs:* Closing price; UpperBand  
> *Notes:* Formula incomplete — UpperBand undefined. Parameter not found: upper-band indicator type. Parameter not found: lookback period. Parameter not found: input series. Parameter not found: multiplier. Parameter not found: smoothing type.  

### Position Sizing (present)
*Source:* Section 3.1.2, p.5  
*Missing note:* No rule for adding to winners, scaling out, or partial profit-taking is provided in the supplied sections.  

*(no rules extracted)*  

### Risk Management (present)
*Source:* Section 3.1.3, p.5  
*Missing note:* Section 4's closing-condition text is truncated and tagged formula_quality: missing; the supplied text does not provide a complete close-trigger condition.  

**risk_4** 📗 `explicit`
> The trailing stop evolves conservatively by taking the maximum of the previous trailing stop and the current lower band.
> *Source ref:* Section 3.1.3, p.5  
> *Formula:* `TrailingStopt+1,j = max(TrailingStopt,j, LowerBandt,j).`  

### Exit (partial)
*Source:* Section 3, p.4; Section 4, p.5  
*Missing note:* The supplied sections provide a trailing-stop mechanism but do not provide a profit target, rebalancing schedule, or time-based exit. Section 4's supplied closure condition is incomplete.  

**exit_1** 📗 `explicit`
> Define the lower band as the maximum of the Donchian lower band and the Keltner lower band.
> *Source ref:* Section 3, p.4  
> *Formula:* `LowerBandt,j = max(DonchianDownt,j, KeltnerDownt,j),`  

**exit_2** 📗 `explicit`
> Define the Keltner lower band using EMA(P, n) minus 1.4 times k times the displayed average of absolute price changes.
> *Source ref:* Section 3, p.4  
> *Formula:* `KeltnerDownt,j = EMA(P, n) −1.4 · k · 1
n
n−1
X
i=0
|∆Pt−i,j|,`  
> *Data inputs:* P; price changes ∆Pt−i,j  
> *Notes:* Parameter not found: lookback period n. Parameter not found: input series represented by P. Parameter not found: multiplier k.  

**exit_3** 📗 `explicit`
> Define the Donchian lower band as the minimum of the displayed price observations from t through t−n+1.
> *Source ref:* Section 3, p.4  
> *Formula:* `DonchianDownt,j = min(Pt,j, . . . , Pt−n+1,j).`  
> *Data inputs:* P  
> *Notes:* Parameter not found: lookback period n. Parameter not found: input series represented by P.  

**exit_4** 📗 `explicit`
> Update the trailing stop to the maximum of its prior value and the current lower band.
> *Source ref:* Section 3, p.4  
> *Formula:* `TrailingStopt+1,j = max(TrailingStopt,j, LowerBandt,j).`  

### Portfolio (present)
*Source:* Section 3.1.2, p.5  
*Missing note:* No number of positions, long/short allocation, sector or factor limits, rebalancing frequency, or cash-allocation rule is provided in the supplied sections.  

*(no rules extracted)*  

### Backtesting (present)
*Source:* Sections 2.1–2.2, p.2; Abstract, p.1; Section 7, p.12  
*Missing note:* Transaction cost assumptions and a specifically identified benchmark are not stated in the supplied sections.  

**backtest_data_1** 📗 `explicit`
> The study uses Kenneth French’s Data Library 48 Industry Portfolios, which provide daily total returns for 48 industries, and Fama-French Research Factors, which include daily market risk factors such as the combined market return and risk-free T-bill rates.
> *Source ref:* Section 2.1, p.2  
> *Timeframe:* daily  
> *Data inputs:* 48 Industry Portfolios daily total returns; Fama-French Research Factors including combined market return and risk-free T-bill rates  

**backtest_universe_1** 📗 `explicit`
> The industry portfolio universe contains 48 portfolios. At the start of each year, NYSE, AMEX, and NASDAQ stocks are assigned to industry portfolios based on prior-year four-digit SIC codes; the portfolios are rebalanced annually based on market capitalization.
> *Source ref:* Section 2.1, p.2  

**backtest_period_1** 📗 `explicit`
> The In-sample period is 2000–2015 and is used to train and optimize the strategy.
> *Source ref:* Section 2.2, p.2  

**backtest_period_2** 📗 `explicit`
> The In-sample Validation period is 2016–2020 and is used for validation within the same sample over a later period.
> *Source ref:* Section 2.2, p.2  

**backtest_period_3** 📗 `explicit`
> The Validation period is 2021–2022 and is used to assess generalizability across varying market conditions.
> *Source ref:* Section 2.2, p.2  

**backtest_period_4** 📗 `explicit`
> The Out-of-sample period is 2023–2024 and is used to evaluate real-world applicability under new conditions.
> *Source ref:* Section 2.2, p.2  

**backtest_metrics_1** 📗 `explicit`
> The abstract reports that the long-only trend-following strategy presented by Zarattini and Antonacci achieved an 18.2% annualized return and a Sharpe Ratio of 1.39.
> *Source ref:* Abstract, p.1  

**backtest_variants_1** 📗 `explicit`
> The study explores alternative fallback allocations, momentum signals, optimization of rolling periods and volatility targets, equal-weight allocation, an S&P 500 fallback, industry exclusion, and Walk-Forward Analysis.
> *Source ref:* Section 7, p.12  

## Missing Components

| Pillar | Status | Impact | Recommended Action |
|--------|--------|--------|--------------------|
| `market_regime` | absent | moderate | requires_human_decision |
| `market_eligibility` | partial | minor | requires_human_decision |
| `exit` | partial | minor | requires_human_decision |

## Methodology Assessment

**Implementability:** `research_only`  
**Suitable for backtest:** False  
**Strength:** Not assessed — validation call failed.  
**Weakness:** Not assessed — validation call failed.  
**Reason:** Validation call failed or was skipped due to budget exhaustion.  

## Extraction Audit

**Date:** 2026-11-28T13:35:34.752049+00:00  
**Input tokens:** 16589  
**Output tokens:** 12958  
**Sections used:** [0, 2, 3, 4, 13]  
**Sections skipped:** [1, 12, 14, 15]  
**Sections filtered (too short):** [5, 6, 7, 8, 9, 10, 11]  
