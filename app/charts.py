"""PNG charts for Telegram (matplotlib, light surface).

Colours follow the reference data-viz palette: categorical slots in fixed
order, assigned by tipster (by id, so a tipster keeps its colour whatever the
filter), and the blue/red diverging pair for monthly profit sign."""

import io
from datetime import datetime

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402

SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_2 = "#52514e"
MUTED = "#898781"
GRID = "#e1e0d9"
BASELINE = "#c3c2b7"
POS, NEG = "#2a78d6", "#e34948"
OTHER = "#898781"

plt.rcParams.update({
    "font.family": ["DejaVu Sans"], "font.size": 10,
    "axes.edgecolor": BASELINE, "axes.labelcolor": INK_2,
    "xtick.color": MUTED, "ytick.color": MUTED,
    "axes.facecolor": SURFACE, "figure.facecolor": SURFACE,
})


def color_for(tipster_id, color_order):
    """Fixed slot by the tipster's position among all the user's tipsters;
    past the 8th slot a tipster is drawn neutral rather than reusing a hue."""
    try:
        i = color_order.index(tipster_id)
    except ValueError:
        return OTHER
    return SERIES[i] if i < len(SERIES) else OTHER


def _dt(s):
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:16], fmt)
        except ValueError:
            continue
    return None


def _style(ax):
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(BASELINE)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(length=0)
    ax.axhline(0, color=BASELINE, linewidth=1)
    ax.yaxis.set_major_formatter(lambda v, _: ("%+.0f €" % v) if v else "0 €")


def _png(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=160, bbox_inches="tight")
    plt.close(fig)
    buf.seek(0)
    return buf


def _plot_curve(ax, points, color, label=None, end_label=False):
    """Draw one cumulative line; returns its end-label annotation (or None)."""
    xs, ys = [], []
    for d, v in points:
        dt = _dt(d)
        if dt:
            xs.append(dt)
            ys.append(v)
    if not xs:
        return None
    ax.plot(xs, ys, color=color, linewidth=2, label=label, solid_capstyle="round",
            marker="o" if len(xs) <= 30 else None, markersize=4)
    if end_label:
        return ax.annotate("%s %+.2f €" % (label or "", ys[-1]) if label else "%+.2f €" % ys[-1],
                           (xs[-1], ys[-1]), xytext=(6, 0), textcoords="offset points",
                           va="center", fontsize=9, color=INK_2)
    return None


def _spread_labels(ax, labels, gap_pt=12):
    """Nudge end labels vertically so lines that finish close together don't
    print their labels on top of each other."""
    labels = [a for a in labels if a is not None]
    if len(labels) < 2:
        return
    fig = ax.figure
    fig.canvas.draw()
    px_per_pt = fig.dpi / 72.0
    ys = sorted(((ax.transData.transform((mdates.date2num(a.xy[0]), a.xy[1]))[1], a)
                 for a in labels), key=lambda t: t[0])
    placed = [ys[0][0]]
    for y, _ in ys[1:]:
        placed.append(max(y, placed[-1] + gap_pt * px_per_pt))
    for (y, a), new in zip(ys, placed):
        a.set_position((6, (new - y) / px_per_pt))


def _date_axis(ax):
    """Whole-day ticks only (labels are dd/mm, so sub-day ticks would repeat)."""
    lo, hi = ax.get_xlim()
    every = max(1, int((hi - lo) // 6) + 1)
    ax.xaxis.set_major_locator(mdates.DayLocator(interval=every))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d/%m"))


def tipster_chart(rep, color_order):
    """One tipster: cumulative profit on top, monthly profit bars below."""
    fig, (top, bottom) = plt.subplots(2, 1, figsize=(8, 6.4),
                                      gridspec_kw={"height_ratios": [3, 2], "hspace": 0.45})
    color = color_for(rep["tipster_id"], color_order)
    _style(top)
    _plot_curve(top, rep["curve"], color, end_label=True)
    _date_axis(top)
    top.set_title("%s · beneficio acumulado" % rep["name"], loc="left", color=INK, fontsize=12)

    _style(bottom)
    months = [(m, s) for m, s in rep["months"].items() if m != "sin fecha"][-12:]
    labels = [datetime.strptime(m, "%Y-%m").strftime("%m/%y") for m, _ in months]
    values = [s["profit"] for _, s in months]
    bars = bottom.bar(labels, values, width=0.6,
                      color=[POS if v >= 0 else NEG for v in values])
    for b, v in zip(bars, values):
        bottom.annotate("%+.0f" % v, (b.get_x() + b.get_width() / 2, v),
                        xytext=(0, 3 if v >= 0 else -11), textcoords="offset points",
                        ha="center", fontsize=8, color=INK_2)
    bottom.set_title("Beneficio por mes", loc="left", color=INK, fontsize=11)
    return _png(fig)


def compare_chart(rep, color_order, max_series=8):
    """All tipsters: one cumulative-profit line each, legend always, direct
    end labels when there are four or fewer."""
    series = [t for t in rep["tipsters"] if t["curve"]]
    series.sort(key=lambda t: -t["n"])
    series = series[:max_series]
    fig, ax = plt.subplots(figsize=(8, 4.6))
    _style(ax)
    ends = []
    for t in sorted(series, key=lambda t: color_order.index(t["tipster_id"])
                    if t["tipster_id"] in color_order else 99):
        ends.append(_plot_curve(ax, t["curve"], color_for(t["tipster_id"], color_order),
                                label=t["name"], end_label=len(series) <= 4))
    _date_axis(ax)
    _spread_labels(ax, ends)
    ax.set_title("Beneficio acumulado por tipster", loc="left", color=INK, fontsize=12)
    if len(series) >= 2:
        leg = ax.legend(loc="upper left", frameon=False, fontsize=9, labelcolor=INK_2)
        for line in leg.get_lines():
            line.set_linewidth(3)
    return _png(fig)
