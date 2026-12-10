# src/quantforge/charts/plotter.py
"""
The printable chart: the matplotlib MarketSmith render, ported verbatim from
post_analysis/plotter_annotater.py (2026-12-10). Only the imports changed. The design
constants come from charts.indicators (frozen); the on-screen page copies this render.
"""

import itertools

import matplotlib

matplotlib.use("Agg")                     # no window: the server and the CLI render to files
import matplotlib.pyplot as plt  # noqa: E402
import mplfinance as mpf  # noqa: E402
import pandas as pd  # noqa: E402

from quantforge.charts.indicators import (  # noqa: E402,F401
    UP_COLOR, DOWN_COLOR, BAR_UP_COLOR, BAR_DOWN_COLOR, NIFTY_COLOR, RS_COLOR, VOLUME_AVG_COLOR,
    BUY_COLOR, SELL_COLOR, GRID_COLOR, AXIS_COLOR, MUTED_TEXT, MARKETSMITH_MAS,
    OHLC_TICKSIZE, OHLC_LINEWIDTH, VOLUME_BAR_WIDTH, VOLUME_AVG_DAYS, ARROW_SIZE, A4_LANDSCAPE,
    BENCH_BAND, RS_BAND, BENCH_LINEWIDTH, RS_LINEWIDTH, PRICE_MANTISSAS, VOLUME_MANTISSAS, YEAR_BARS,
    add_marketsmith_indicators, smooth_benchmark, relative_strength,
    humanize_volume as _humanize, num as _num, price_text as _price, log_ticks as _log_ticks,
)


def _marketsmith_style():
    mc = mpf.make_marketcolors(
        up=BAR_UP_COLOR, down=BAR_DOWN_COLOR,
        edge="inherit", wick="inherit", volume="inherit", ohlc="inherit", alpha=1.0,
    )
    return mpf.make_mpf_style(
        base_mpf_style="yahoo",
        marketcolors=mc,
        facecolor="white", figcolor="white",
        gridstyle=":", gridcolor=GRID_COLOR,
        y_on_right=True,
        rc={"font.size": 8, "axes.edgecolor": AXIS_COLOR, "axes.linewidth": 1.0},
    )


def _style_log_axis(ax, lo, hi, mantissas, fmt, hide_near=None, log_label_top=False):
    """Log y-axis with nice ticks. Labels within 3% of `hide_near` are dropped so the price tag stays readable."""
    from matplotlib.ticker import FixedLocator, FuncFormatter, NullLocator
    ax.set_yscale("log")
    ax.set_ylim(lo, hi)
    ax.yaxis.set_major_locator(FixedLocator(_log_ticks(lo * 1.02, hi / 1.02, mantissas)))
    ax.yaxis.set_minor_locator(NullLocator())

    def label(v, _):
        import math
        if hide_near and abs(math.log(v / hide_near)) < 0.05 * math.log(hi / lo):
            return ""
        return fmt(v)

    ax.yaxis.set_major_formatter(FuncFormatter(label))
    if log_label_top:   # panel touches the one above, so keep the label inside its own panel
        ax.text(0.998, 0.96, "LOG", transform=ax.transAxes, ha="right", va="top", fontsize=6, color=MUTED_TEXT)
    else:
        ax.text(1.005, 1.015, "LOG", transform=ax.transAxes, ha="left", va="bottom", fontsize=6)


def _overlay_line(ax, values, f0, f1, color, lw):
    """Draw a line on its own hidden scale so it fills the vertical band [f0, f1] of the price panel."""
    import numpy as np
    inset = ax.inset_axes([0, 0, 1, 1], sharex=ax)
    inset.set_zorder(-5)
    inset.axis("off")
    x = np.arange(len(values))
    inset.plot(x, values, color=color, linewidth=lw)
    m, M = np.nanmin(values), np.nanmax(values)
    total = (M - m) / (f1 - f0)
    lo = m - f0 * total
    inset.set_ylim(lo, lo + total)


def _tag(ax, y, text, color):
    ax.annotate(text, xy=(1.0, y), xycoords=("axes fraction", "data"),
                xytext=(2, 0), textcoords="offset points", va="center", ha="left",
                fontsize=7, color="white", zorder=10, annotation_clip=False,
                bbox=dict(boxstyle="square,pad=0.2", fc=color, ec="none"))


def _marketsmith_header(fig, symbol, full, df, market="stock", year_bars=252, oh_ol=None, timeframe="Daily"):
    last, prev = full["Close"].iloc[-1], full["Close"].iloc[-2]
    chg = last - prev
    pct = chg / prev * 100
    col = UP_COLOR if chg >= 0 else DOWN_COLOR
    year = full.iloc[-year_bars:]
    off_high = (last / year["High"].max() - 1) * 100
    avg_vol = full["Volume"].rolling(VOLUME_AVG_DAYS, min_periods=1).mean().iloc[-1]

    fig.text(0.03, 0.968, symbol, fontsize=10.5, fontweight="bold", va="center")
    fig.text(0.03, 0.945, timeframe, fontsize=6.5, color=MUTED_TEXT, va="center")

    mid = [("50-Day Avg Volume", _humanize(avg_vol, market)),
           ("Off 52-Week High", f"{off_high:+.2f} %"),
           ("52-Week Hi-Lo", f"{_price(year['High'].max())} - {_price(year['Low'].min())}")]
    for i, (k, v) in enumerate(mid):
        y = 0.972 - i * 0.017
        fig.text(0.40, y, k, fontsize=6, fontweight="bold", va="center")
        fig.text(0.60, y, v, fontsize=6, va="center", ha="right",
                 color=DOWN_COLOR if k.startswith("Off") and off_high < 0 else "black")

    if oh_ol:   # distance from the window's high / gain from its low
        fig.text(0.64, 0.972, f"OH {oh_ol[0]:+.2f}%", fontsize=6, fontweight="bold", color=DOWN_COLOR, va="center")
        fig.text(0.64, 0.955, f"OL {oh_ol[1]:+.2f}%", fontsize=6, fontweight="bold", color=DOWN_COLOR, va="center")

    fig.text(0.80, 0.962, _price(last), fontsize=10, fontweight="bold", ha="right", va="center")
    fig.text(0.93, 0.966, ("+" if chg >= 0 else "-") + _price(abs(chg)), fontsize=7.5, fontweight="bold", color=col, ha="right", va="center")
    fig.text(0.93, 0.946, f"{pct:+.2f}%", fontsize=7.5, fontweight="bold", color=col, ha="right", va="center")


def plot_symbol_chart(
    symbol,
    price_data,
    symbol_data,
    start_date="2025-05-15",
    show=False,
    chart_style="classic",
    figsize=None,
    benchmark=None,
    benchmark_name="Nifty 50",
    end_date=None,
    market="stock",
    timeframe_label="Daily",
    year_bars=None,
):
    """
    Plots a single symbol chart with buy/sell annotations.
    
    Parameters:
        symbol (str): Stock symbol.
        price_data (pd.DataFrame): OHLCV data for the symbol.
        symbol_data (pd.DataFrame): Portfolio data for that symbol.
        start_date (str): Starting date for chart.
        show (bool): Call plt.show() before returning (blocks; off for batch export).
        chart_style (str): "classic" (EMA21 + SMA55) or "marketsmith" (see MARKETSMITH_MAS).
        figsize (tuple): Figure size in inches, e.g. A4_LANDSCAPE or a wide size for a big screen.
        benchmark_name (str): Legend label for the benchmark line.
        end_date (str): Last date to plot (default: end of data).
        market (str): "stock" (Cr/L volumes, 252-bar year) or "crypto" (B/M volumes, 365-bar year).
        benchmark (pd.Series): Index closes (e.g. Nifty 50) by date. With marketsmith style, draws the
            index line above and the relative-strength line (symbol / index) below.
    """
    # Drop rows before the listing date (all-NaN prices) so the chart starts at real data
    price_data = price_data.dropna(subset=["Open", "High", "Low", "Close"]).copy()
    if end_date:
        price_data = price_data.loc[:end_date]
    marketsmith = chart_style == "marketsmith"
    year_bars = year_bars or YEAR_BARS["crypto" if market == "crypto" else "stock"]
    vol_fmt = lambda v: _humanize(v, market)

    # Indicators are computed on the full history first so long MAs are valid at start_date
    if marketsmith:
        price_data = add_marketsmith_indicators(price_data)

    # Slice data
    df = price_data.loc[start_date:]
    x = df.index

    # Flatten all buy/sell dates
    all_buy_dates = list(itertools.chain.from_iterable(symbol_data["buy_date"]))
    all_sell_dates = list(itertools.chain.from_iterable(symbol_data["sold_date"]))

    extra = {"figsize": figsize} if figsize else {}

    if marketsmith:
        addplots = [mpf.make_addplot(df[f"{k}{n}"], width=1.0, color=c, panel=0)
                    for k, n, c in MARKETSMITH_MAS]
        addplots.append(mpf.make_addplot(df["VolAvg"], width=1.0, color=VOLUME_AVG_COLOR, panel=1))
        fig, axes = mpf.plot(
            df, type="ohlc", style=_marketsmith_style(),
            addplot=addplots, volume=True, panel_ratios=(3.2, 1),
            update_width_config=dict(ohlc_ticksize=OHLC_TICKSIZE, ohlc_linewidth=OHLC_LINEWIDTH,
                                     volume_width=VOLUME_BAR_WIDTH, volume_linewidth=0.8),
            datetime_format="%b %d", xrotation=0, ylabel="", ylabel_lower="",
            returnfig=True, **extra,
        )
    else:
        ema_ap = mpf.make_addplot(df["EMA21"], type="line", width=1.5, linestyle="-", panel=0, color='blue')
        sma_ap = mpf.make_addplot(df["SMA55"], type="line", width=1.5, linestyle="-", panel=0, color='orange')
        fig, axes = mpf.plot(
            df,
            type="ohlc",
            style="charles",
            title=f"{symbol} with EMA21 & SMA55",
            ylabel="Price",
            addplot=[ema_ap, sma_ap],
            returnfig=True,
            volume=True,
            **extra,
        )

    ax = axes[0]  # main price axis

    # Linear style: additive offset; log style: multiplicative offset
    offset = (df["High"].max() - df["Low"].min()) * 0.12

    def nearest_idx(date):
        """Index of the bar nearest to `date`, or None if missing/outside the plotted range."""
        if date is None or pd.isna(date):
            return None
        date = pd.Timestamp(date)
        if date < x[0] or date > x[-1]:
            return None
        return x.get_indexer([date], method="nearest")[0]

    def annotate(date, color):
        """Tail-less arrowhead just below the bar's low, pointing up at that bar."""
        idx = nearest_idx(date)
        if idx is None:
            return
        low = df.iloc[idx]["Low"]
        y = low * 0.985 if marketsmith else low - offset * 0.06
        ax.plot(idx, y, marker="^", color=color, markersize=ARROW_SIZE, markeredgewidth=0,
                linestyle="none", clip_on=False, zorder=6)

    # Buys and sells are annotated independently so open positions (no sell date) still show their buy
    for b_date in all_buy_dates:
        annotate(b_date, BUY_COLOR)
    for s_date in all_sell_dates:
        annotate(s_date, SELL_COLOR)

    lo, hi = ax.get_ylim()
    if marketsmith:
        lo, hi = df["Low"].min() * 0.8, df["High"].max() * 1.06
        last = df["Close"].iloc[-1]
        _style_log_axis(ax, lo, hi, PRICE_MANTISSAS, _num, hide_near=last)

        vax = axes[2]
        # Volume bars use the same up/down rule as the price bars (open < close), solid colours
        for patch, (o, c) in zip(vax.patches, zip(df["Open"], df["Close"])):
            col = UP_COLOR if o < c else DOWN_COLOR
            patch.set_facecolor(col)
            patch.set_edgecolor(col)
            patch.set_alpha(1.0)
        pos = df["Volume"][df["Volume"] > 0]
        _style_log_axis(vax, max(pos.min() * 0.6, 1), df["Volume"].max() * 1.3, VOLUME_MANTISSAS,
                        vol_fmt, hide_near=df["VolAvg"].iloc[-1], log_label_top=True)

        _tag(ax, last, _price(last), "black")
        _tag(vax, df["VolAvg"].iloc[-1], vol_fmt(df["VolAvg"].iloc[-1]), "black")

        # OH / OL: distance from the window's high, and gain from its low
        oh = (last / df["High"].max() - 1) * 100
        ol = (last / df["Low"].min() - 1) * 100
        oh_ol = (oh, ol)

        ax.legend(handles=[plt.Line2D([], [], color=c, label=f"{k} {n}") for k, n, c in MARKETSMITH_MAS],
                  loc="upper left", fontsize=7, frameon=False, ncol=len(MARKETSMITH_MAS))

        for a in (ax, vax):
            a.set_xlim(-2, len(df) + 4)

        legend_extra = []
        if benchmark is not None:
            import numpy as np
            bench = benchmark.sort_index().reindex(df.index, method="ffill")
            if bench.notna().any():
                rs = df["Close"] / bench
                smooth = smooth_benchmark(bench)
                _overlay_line(ax, np.log(smooth.values), *BENCH_BAND, NIFTY_COLOR, BENCH_LINEWIDTH)
                _overlay_line(ax, np.log(rs.values), *RS_BAND, RS_COLOR, RS_LINEWIDTH)
                # Show the real start/end values and the change over the window so the line can be checked
                b0, b1 = bench.dropna().iloc[0], bench.dropna().iloc[-1]
                bench_label = f"{benchmark_name} {_price(b0)} → {_price(b1)} ({(b1 / b0 - 1) * 100:+.1f}%)"
                legend_extra = [plt.Line2D([], [], color=NIFTY_COLOR, label=bench_label),
                                plt.Line2D([], [], color=RS_COLOR, label="Relative Strength")]
        if legend_extra:
            ax.legend(handles=[plt.Line2D([], [], color=c, label=f"{k} {n}") for k, n, c in MARKETSMITH_MAS]
                      + legend_extra, loc="upper left", fontsize=7, frameon=False,
                      ncol=len(MARKETSMITH_MAS) + len(legend_extra))
        # Fixed layout: header on top, price panel, volume panel, date axis at the bottom
        for a in axes[:2]:
            a.set_position([0.03, 0.29, 0.90, 0.63])
        for a in axes[2:4]:
            a.set_position([0.03, 0.08, 0.90, 0.21])
        ax.tick_params(axis="x", length=0)   # panels share one dividing line, no tick stubs between them
        for a_ in axes:
            a_.set_ylabel("")
            a_.yaxis.get_offset_text().set_visible(False)
        _marketsmith_header(fig, symbol, price_data, df, market, year_bars, oh_ol, timeframe_label)
    else:
        ax.set_ylim(min(lo, df["Low"].min() - offset * 1.6), hi)

    if show:
        plt.show()
    return fig
