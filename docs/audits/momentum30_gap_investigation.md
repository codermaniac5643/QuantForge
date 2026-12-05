# Momentum 30 rebuild: why it trails the official index

**Date:** 2026-12-05. **Question:** run `momentum30_rebuild_2011_2022_759cc3b5b221` made 13.9% a year; the official total-return index made 19.4%. Why, and is something broken? No strategy rule was changed and no new run was logged.

## Where the gap is

Half-year holding periods, our return minus the official one (points). Official figures include dividends; ours do not.

| Period | Gap | Period | Gap |
|---|---|---|---|
| 2012 H2 | -6.9 | 2016 H1 | -5.0 |
| 2013 H1 | -3.5 | 2016 H2 | -5.2 |
| 2014 H1 | -5.2 | 2017 H1 | -6.5 |
| 2014 H2 | **-17.1** | 2017 H2 | -7.5 |

From 2019 the gap in any half-year is no larger than 3.0 points.

## What was checked

| Check | Result |
|---|---|
| Simulation against a plain buy-and-hold of the same picks | Within about 1.4 points in every period. Trading mechanics are not the cause |
| Our picks against the official holdings on 31 December 2020 (listed in the [UTI fund document](https://doc.utimf.com/v1/AUTH_5b9dd00b-8132-4a21-a800-711111810cee/UTIContainer/SID+-+UTI+Nifty+200+Momentum+30+Index+Fund20210209-111945.pdf), page 14) | **29 of 30 the same.** They hold M&M, we hold COFORGE (our ranks 24 and 30; COFORGE was already held). 15% of the portfolio is weighted differently |
| Official list and weights held through our price data, January-June 2021 | 30.9% against the official 31.2% with dividends. Prices agree |
| F&O requirement removed (all periods) | Closer in 9 of 23 half-years, further on average (mean gap size 5.1 against 3.2). It closes 2014 H2 (19.9% against 21.6%) but not the rest. Rule kept |
| Real index members and free-float value, 2011-2012, from the `ffix` file in NSE's daily zips (CNX 100 plus CNX Midcap: they overlap, giving 170-179 names, not 200) | Mean gap size 2.7 points over four half-years, the same as with our stand-ins. 2012 H2 stays 5.3 behind |
| Large unexplained price moves in held shares | All moves over 20% are listed; those in held shares in 2014 and 2017 are too few to explain gaps this size |

## Conclusion

- No bug was found in selection, scoring, simulation or prices on the checks above.
- **The 2012-2017 gap is not explained.**
- Not ruled out: the real 200-stock list in 2013-2017 differing from ours (in 2014 H2 our losers included heavily traded names such as HDIL, RELINFRA, GMRAIRPORT and JISLJALEQS; whether the index could hold them is unknown); the official history, calculated after the fact for years before August 2020, applying rules or data we have not seen; dividends (a part of every period's gap).
- NSE's September 2020 white paper could not be fetched (the site timed out).

## What this cost in honesty

The F&O and real-member checks computed holding-period returns of alternative portfolios inside 2011-2022. They are not in the trial log. Neither was adopted. 2023 onwards was not looked at.

## Not done

Official holdings for any date before December 2020; a true CNX 200 member list; free-float value after early 2013; the official price-only index history.
