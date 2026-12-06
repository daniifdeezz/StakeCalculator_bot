"""PNG charts for Telegram (matplotlib, light surface).

Colours follow the reference data-viz palette: categorical slots in fixed
order, assigned by tipster (by id, so a tipster keeps its colour whatever the
filter), and the blue/red diverging pair for monthly profit sign."""

import io
from datetime import datetime

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.colors import to_rgb  # noqa: E402
from matplotlib.patches import FancyBboxPatch, Rectangle  # noqa: E402
from matplotlib.ticker import MaxNLocator  # noqa: E402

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


def _style(ax):
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(BASELINE)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(length=0)
    ax.axhline(0, color=BASELINE, linewidth=1)
    ax.yaxis.set_major_formatter(lambda v, _: eur(v, 0))
    ax.margins(x=0.02, y=0.08)


def _png(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=160, bbox_inches="tight")
    plt.close(fig)
    buf.seek(0)
    return buf


def eur(v, decimals=2, sign=True):
    """Spanish money: +1.234,50 €."""
    txt = ("{:,.%df}" % decimals).format(abs(v)).replace(",", "X").replace(".", ",").replace("X", ".")
    return ("+" if v > 0 and sign else "−" if v < 0 else "") + txt + " €"


def _monotone(xs, ys, per_seg=16):
    """Fritsch–Carlson monotone cubic: smooth, passes through every bet and
    never overshoots between two of them. Returns dense (xs, ys)."""
    n = len(xs)
    if n < 3:
        return np.asarray(xs, float), np.asarray(ys, float)
    x, y = np.asarray(xs, float), np.asarray(ys, float)
    h = np.diff(x)
    d = np.diff(y) / h
    m = np.empty(n)
    m[0], m[-1] = d[0], d[-1]
    m[1:-1] = np.where(d[:-1] * d[1:] <= 0, 0.0, (d[:-1] + d[1:]) / 2)
    for i in range(n - 1):
        if d[i] == 0:
            m[i] = m[i + 1] = 0.0
            continue
        a, b = m[i] / d[i], m[i + 1] / d[i]
        q = a * a + b * b
        if q > 9:
            t = 3 / np.sqrt(q)
            m[i], m[i + 1] = t * a * d[i], t * b * d[i]
    per_seg = max(3, min(per_seg, 4000 // n))
    t = np.linspace(0, 1, per_seg, endpoint=False)
    h00, h10 = 2 * t**3 - 3 * t**2 + 1, t**3 - 2 * t**2 + t
    h01, h11 = -2 * t**3 + 3 * t**2, t**3 - t**2
    X, Y = [], []
    for i in range(n - 1):
        X.append(x[i] + t * h[i])
        Y.append(h00 * y[i] + h10 * h[i] * m[i] + h01 * y[i + 1] + h11 * h[i] * m[i + 1])
    X.append([x[-1]])
    Y.append([y[-1]])
    return np.concatenate(X), np.concatenate(Y)


def _wash(ax, X, Y, color):
    """Soft gradient under a single curve, strongest at the line, fading
    towards the zero line (above and below)."""
    lo, hi = min(0.0, Y.min()), max(0.0, Y.max())
    if hi - lo < 1e-9:
        return
    rgb = to_rgb(color)
    rows = 256
    levels = np.linspace(hi, lo, rows)                  # top -> bottom
    alpha = np.where(levels >= 0, levels / (hi or 1), levels / (lo or 1)) * 0.22 + 0.03
    img = np.zeros((rows, 2, 4))
    img[..., :3] = rgb
    img[..., 3] = alpha[:, None]
    poly = ax.fill_between(X, Y, 0, color="none", linewidth=0)
    im = ax.imshow(img, aspect="auto", extent=(X.min(), X.max(), lo, hi), origin="upper", zorder=1,
                   interpolation="bicubic")
    im.set_clip_path(poly.get_paths()[0], transform=ax.transData)


def _plot_curve(ax, points, color, label=None, end_label=False, wash=False):
    """Draw one cumulative line against the number of bets (0 = start);
    returns its end-label annotation (or None)."""
    ys = [v for _, v in points]
    xs = list(range(len(ys)))
    if len(xs) < 2:
        return None
    X, Y = _monotone(xs, ys)
    if wash:
        _wash(ax, X, Y, color)
    ax.plot(X, Y, color=color, linewidth=2.6 if wash else 2.2, label=label,
            solid_capstyle="round", solid_joinstyle="round", zorder=3)
    ax.scatter([xs[-1]], [ys[-1]], s=70, color=color, edgecolors=SURFACE, linewidths=2, zorder=4,
               clip_on=False)
    if end_label:
        return ax.annotate(("%s %s" % (label, eur(ys[-1]))) if label else eur(ys[-1]),
                           (xs[-1], ys[-1]), xytext=(9, 0), textcoords="offset points",
                           va="center", fontsize=9.5, fontweight="bold", color=INK_2)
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
    ys = sorted(((ax.transData.transform((a.xy[0], a.xy[1]))[1], a)
                 for a in labels), key=lambda t: t[0])
    placed = [ys[0][0]]
    for y, _ in ys[1:]:
        placed.append(max(y, placed[-1] + gap_pt * px_per_pt))
    for (y, a), new in zip(ys, placed):
        a.set_position((6, (new - y) / px_per_pt))


def _count_axis(ax):
    """X axis = number of bets: whole numbers only, starting at 0."""
    ax.xaxis.set_major_locator(MaxNLocator(nbins=7, integer=True))
    ax.set_xlim(left=0)
    ax.set_xlabel("Nº de apuestas", color=INK_2, fontsize=9)


def _round_bars(ax, labels, values, slots=6, width=0.55, radius_px=5):
    """Monthly profit bars: rounded data end, square at the zero line, never
    wider than one of `slots` slots (one month alone doesn't fill the chart)."""
    n = len(values)
    if not n:
        return
    xs = np.arange(n)
    pad = (max(n, slots) - n) / 2
    ax.set_xlim(-0.5 - pad, n - 0.5 + pad)
    lo, hi = min(0.0, *values), max(0.0, *values)
    span = (hi - lo) or 1.0
    ax.set_ylim(lo - span * (0.14 if lo < 0 else 0), hi + span * 0.14)
    ax.set_xticks(xs, labels)
    ax.figure.canvas.draw()
    bbox = ax.get_window_extent()
    (x0, x1), (y0, y1) = ax.get_xlim(), ax.get_ylim()
    rx = radius_px * (x1 - x0) / bbox.width                # radius in data units, per axis
    ry = radius_px * (y1 - y0) / bbox.height
    for x, v in zip(xs, values):
        color = POS if v >= 0 else NEG
        h = abs(v)
        r_y = min(ry, h / 2)
        r_x = min(rx, width / 2)
        left, sgn = x - width / 2, 1 if v >= 0 else -1
        if h > 0:
            # square part from the baseline, then a rounded cap at the data end
            ax.add_patch(Rectangle((left, 0), width, sgn * (h - r_y), color=color, linewidth=0, zorder=3))
            ax.add_patch(FancyBboxPatch((left, sgn * (h - 2 * r_y) if sgn > 0 else -h), width, 2 * r_y,
                                        boxstyle="round,pad=0,rounding_size=%f" % r_x,
                                        mutation_aspect=r_y / r_x if r_x else 1,
                                        color=color, linewidth=0, zorder=3))
        ax.annotate(eur(v, 0), (x, v), xytext=(0, 4 if v >= 0 else -12), textcoords="offset points",
                    ha="center", fontsize=8.5, color=INK_2)


def tipster_chart(rep, color_order):
    """One tipster: cumulative profit on top, monthly profit bars below."""
    fig, (top, bottom) = plt.subplots(2, 1, figsize=(8, 6.4),
                                      gridspec_kw={"height_ratios": [3, 2], "hspace": 0.45})
    color = color_for(rep["tipster_id"], color_order)
    _style(top)
    _plot_curve(top, rep["curve"], color, end_label=True, wash=True)
    _count_axis(top)
    top.set_title("%s · beneficio acumulado" % rep["name"], loc="left", color=INK, fontsize=13,
                  fontweight="bold", pad=22)
    t = rep["total"]
    if t["n"]:
        top.text(0, 1.04, "%s  ·  yield %s  ·  %d apuestas" % (
                     eur(t["profit"]), ("%+.1f %%" % t["yield"]).replace(".", ","), t["n"]),
                 transform=top.transAxes, fontsize=9.5, color=INK_2)

    _style(bottom)
    months = [(m, s) for m, s in rep["months"].items() if m != "sin fecha"][-12:]
    labels = [datetime.strptime(m, "%Y-%m").strftime("%m/%y") for m, _ in months]
    values = [s["profit"] for _, s in months]
    _round_bars(bottom, labels, values)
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
    _count_axis(ax)
    _spread_labels(ax, ends)
    ax.set_title("Beneficio acumulado por tipster", loc="left", color=INK, fontsize=13, fontweight="bold")
    if len(series) >= 2:
        leg = ax.legend(loc="upper left", frameon=False, fontsize=9, labelcolor=INK_2)
        for line in leg.get_lines():
            line.set_linewidth(3)
    return _png(fig)
