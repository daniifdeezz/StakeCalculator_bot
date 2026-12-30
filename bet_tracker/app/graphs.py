"""The stake calculator bot's /summary graphs (📈 Show graphs), for the
tracker: the same six sets and the same look. Where that bot charts data the
tracker doesn't have (the alert's EV, fair odds, evaluation tags), the panel
shows the nearest thing it has: by bookmaker, the odds' implied probability,
CLV, by tipster."""

import io
import logging
import statistics
from collections import OrderedDict
from datetime import datetime, timedelta

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

from .betlogic import MONEY_EPS  # noqa: E402
from .books_fresh import book_name  # noqa: E402
from .config import now_local  # noqa: E402

log = logging.getLogger(__name__)

KINDS = ("overview", "breakdown", "trends", "quality", "clv", "profiles")
CAPTIONS = {
    "overview": "Beneficio acumulado y yield por mes.",
    "breakdown": "Beneficio por rango de cuota y por casa (yield · acierto · n).",
    "trends": "Yield de las últimas 20 apuestas y beneficio por semana.",
    "quality": "Calibración (probabilidad de la cuota vs acierto real) y beneficio esperado (CLV) vs real.",
    "clv": "CLV por apuesta, por rango de cuota, CLV en € vs beneficio real y distribución del CLV.",
    "profiles": "Beneficio por tipster y por deporte (yield · n).",
}
CAPTIONS_EV = dict(CAPTIONS,                       # OddsHub's bets carry the alert's EV and fair odds
                   breakdown="Beneficio por rango de cuota y por EV (yield · acierto · n).",
                   quality="Calibración (probabilidad justa vs acierto real) y beneficio esperado (EV) vs real.",
                   clv="CLV por apuesta, EV declarado vs CLV por rango, EV vs CLV acumulado y distribución del CLV.",
                   profiles="Beneficio por perfil y por deporte (yield · n).")
NAVY, BLUE, GREEN, RED, GREY = "#17212B", "#2B9FD8", "#27AE60", "#E74C3C", "#8A99A8"


def ts(u):
    s = (u.get("date") or "")[:16]
    for fmt, n in (("%Y-%m-%d %H:%M", 16), ("%Y-%m-%d", 10)):
        try:
            return datetime.strptime(s[:n], fmt)
        except ValueError:
            continue
    return None


def period_of(token):
    """'all' | 'YYYY-MM' | 'lastN' -> (start, end, label) or None for all time."""
    token = (token or "all").lower()
    if token.startswith("last") and token[4:].isdigit():
        n = int(token[4:])
        end = now_local().replace(tzinfo=None)
        return end - timedelta(days=n), end, "últimos %d días" % n
    try:
        start = datetime.strptime(token, "%Y-%m")
    except ValueError:
        return None
    nxt = datetime(start.year + (start.month == 12), start.month % 12 + 1, 1)
    return start, nxt - timedelta(minutes=1), start.strftime("%m/%Y")


def in_period(units, token):
    p = period_of(token)
    if not p:
        return units
    return [u for u in units if ts(u) and p[0] <= ts(u) <= p[1]]


def _pnl(u):
    return float(u.get("profit") or 0)


def _won(u):
    return _pnl(u) > MONEY_EPS


def build(settled, which="all", tipsters=None, unit="€", marks=()):
    """PNG BytesIOs (each named '<kind>.png') for `which`, or (None, reason).
    Units carrying `ev` / `fair` / `profile` (OddsHub's) get the EV panels.
    marks: [('YYYY-MM-DD[ HH:MM]', label)] drawn on the cumulative profit (the unit going up)."""
    dated = sorted([u for u in settled if ts(u)], key=ts)
    if len(dated) < 2:
        return None, "no_dates"
    if which == "clv" and not any(u.get("clv") is not None for u in dated):
        return None, "no_clv"
    tipsters = tipsters or {}
    has_ev = any(u.get("ev") is not None for u in dated)
    has_fair = any(u.get("fair") for u in dated)
    has_profile = any(u.get("profile") for u in dated)
    plt.rcParams.update({"font.size": 10, "axes.edgecolor": GREY, "axes.grid": True,
                         "grid.color": "#E4EBF1", "grid.linewidth": 0.6})

    def save(fig, name):
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=130, bbox_inches="tight")
        plt.close(fig)
        buf.seek(0)
        buf.name = name
        return buf

    def bar_groups(ax, groups, title, hit=False):
        """groups: label -> {pnl, stake, n, wins}: profit bars with yield (· hit) · n."""
        usedg = [(lbl, g) for lbl, g in groups.items() if g["n"] > 0]
        if not usedg:
            ax.text(0.5, 0.5, "Sin datos todavía", ha="center", va="center",
                    transform=ax.transAxes, color=GREY)
            ax.set_title(title, color=NAVY, fontweight="bold")
            return
        pnls = [g["pnl"] for _, g in usedg]
        ax.bar(range(len(usedg)), pnls, color=[GREEN if p >= 0 else RED for p in pnls], alpha=0.85)
        ax.axhline(0, color=GREY, linewidth=0.8)
        ax.set_xticks(range(len(usedg)))
        ax.set_xticklabels([lbl for lbl, _ in usedg])
        span = (max(pnls) - min(pnls)) or 1
        for i, (_, g) in enumerate(usedg):
            roi = g["pnl"] / g["stake"] * 100 if g["stake"] else 0
            txt = ("%+.0f%%\n%.0f%% acierto\nn=%d" % (roi, g["wins"] / g["n"] * 100, g["n"]) if hit
                   else "%+.0f%%\nn=%d" % (roi, g["n"]))
            p = pnls[i]
            ax.text(i, p + (span * 0.03 if p >= 0 else -span * 0.03), txt,
                    ha="center", va="bottom" if p >= 0 else "top", fontsize=8, color=NAVY)
        ax.margins(y=0.22)
        ax.set_title(title, color=NAVY, fontweight="bold")
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: "%.0f" % v))

    def grouped(key, top=6, width=10):
        by = {}
        for u in dated:
            g = by.setdefault(key(u) or "Otro", {"pnl": 0.0, "stake": 0.0, "n": 0, "wins": 0})
            g["pnl"] += _pnl(u)
            g["stake"] += u.get("stake") or 0
            g["n"] += 1
            g["wins"] += _won(u)
        out, rest = OrderedDict(), {"pnl": 0.0, "stake": 0.0, "n": 0, "wins": 0}
        for i, (k, g) in enumerate(sorted(by.items(), key=lambda kv: -kv[1]["n"])):
            if i < top:
                out[k[:width]] = g
            else:
                for f in rest:
                    rest[f] += g[f]
        if rest["n"]:
            out["resto"] = rest
        return out

    def rotate(ax):
        for lbl in ax.get_xticklabels():
            lbl.set_rotation(30)
            lbl.set_ha("right")

    out = []
    try:
        if which in ("all", "overview"):
            fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5))
            cum, running, xs = [], 0.0, []
            for u in dated:
                running += _pnl(u)
                cum.append(running)
                xs.append(ts(u))
            ax1.plot(xs, cum, color=BLUE, linewidth=2)
            ax1.axhline(0, color=GREY, linewidth=0.8, linestyle="--")
            ax1.fill_between(xs, cum, 0, where=[c >= 0 for c in cum], color=GREEN, alpha=0.12)
            ax1.fill_between(xs, cum, 0, where=[c < 0 for c in cum], color=RED, alpha=0.12)
            # the unit going up: a small mark on the line where it changed
            for when, text in marks:
                at = ts({"date": when})
                if not at or not xs[0] <= at <= xs[-1]:
                    continue
                k = max(i for i, x in enumerate(xs) if x <= at)
                ax1.plot([at], [cum[k]], marker="v", markersize=7, color=NAVY, zorder=5)
                ax1.annotate("1u = " + text, (at, cum[k]), xytext=(0, 9), textcoords="offset points",
                             ha="center", fontsize=8, color=NAVY,
                             bbox=dict(boxstyle="round,pad=0.2", fc="white", ec=GREY, lw=0.6))
            ax1.set_title("Beneficio acumulado  (%d apuestas resueltas)" % len(dated),
                          color=NAVY, fontweight="bold")
            ax1.yaxis.set_major_formatter(FuncFormatter(lambda v, _: "%.0f" % v))
            rotate(ax1)

            months = OrderedDict()
            for u in dated:
                m = months.setdefault(ts(u).strftime("%Y-%m"), [0.0, 0.0])
                m[0] += u.get("stake") or 0
                m[1] += _pnl(u)
            mlabels = list(months)
            rois = [(v[1] / v[0] * 100) if v[0] else 0 for v in months.values()]
            ax2.bar(range(len(mlabels)), rois, color=[GREEN if r >= 0 else RED for r in rois], alpha=0.85)
            ax2.axhline(0, color=GREY, linewidth=0.8)
            ax2.set_xticks(range(len(mlabels)))
            ax2.set_xticklabels(mlabels)
            ax2.set_title("Yield por mes", color=NAVY, fontweight="bold")
            ax2.yaxis.set_major_formatter(FuncFormatter(lambda v, _: "%.0f%%" % v))
            ax2.margins(y=0.15)
            for i, r in enumerate(rois):
                ax2.text(i, r, "%+.0f%%" % r, ha="center", va="bottom" if r >= 0 else "top", fontsize=9)
            fig.tight_layout(pad=2.0)
            out.append(save(fig, "overview.png"))

        if which in ("all", "breakdown"):
            fig, (ax3, ax4) = plt.subplots(1, 2, figsize=(13, 5))
            ob = OrderedDict((k, [0.0, 0]) for k in ("<2.0", "2-3", "3-3.5", "3.5-6", "6+"))
            for u in dated:
                o = u.get("odds") or 0
                k = "<2.0" if o < 2 else "2-3" if o < 3 else "3-3.5" if o < 3.5 else "3.5-6" if o < 6 else "6+"
                ob[k][0] += _pnl(u)
                ob[k][1] += 1
            blabels = ["%s\n(n=%d)" % (k, v[1]) for k, v in ob.items()]
            bpnl = [v[0] for v in ob.values()]
            ax3.bar(range(len(blabels)), bpnl, color=[GREEN if p >= 0 else RED for p in bpnl], alpha=0.85)
            ax3.axhline(0, color=GREY, linewidth=0.8)
            ax3.set_xticks(range(len(blabels)))
            ax3.set_xticklabels(blabels)
            ax3.set_title("Beneficio por rango de cuota", color=NAVY, fontweight="bold")
            ax3.yaxis.set_major_formatter(FuncFormatter(lambda v, _: "%.0f" % v))
            if has_ev:
                ev_defs = [("<3%", 0, 3), ("3-6%", 3, 6), ("6-10%", 6, 10),
                           ("10-15%", 10, 15), ("15-20%", 15, 20), ("20%+", 20, 1e9)]
                evb = OrderedDict((lbl, {"pnl": 0.0, "stake": 0.0, "n": 0, "wins": 0}) for lbl, _, _ in ev_defs)
                for u in dated:
                    ev = u.get("ev")
                    for lbl, lo, hi in ev_defs:
                        if ev is not None and lo <= ev < hi:
                            d = evb[lbl]
                            d["pnl"] += _pnl(u)
                            d["stake"] += u.get("stake") or 0
                            d["n"] += 1
                            d["wins"] += _won(u)
                            break
                bar_groups(ax4, evb, "Beneficio por EV  (yield · acierto · n)", hit=True)
            else:
                bar_groups(ax4, grouped(lambda u: book_name(u.get("book")) or "Sin casa", width=12),
                           "Beneficio por casa  (yield · acierto · n)", hit=True)
            fig.tight_layout(pad=2.0)
            out.append(save(fig, "breakdown.png"))

        if which in ("all", "trends"):
            fig, (ax5, ax6) = plt.subplots(1, 2, figsize=(13, 5))
            W = 20
            if len(dated) >= W:
                r_x, r_y = [], []
                for i in range(W, len(dated) + 1):
                    win = dated[i - W:i]
                    st = sum(u.get("stake") or 0 for u in win)
                    r_x.append(i)
                    r_y.append(sum(_pnl(u) for u in win) / st * 100 if st else 0)
                ax5.plot(r_x, r_y, color=BLUE, linewidth=2)
                ax5.axhline(0, color=GREY, linewidth=0.8, linestyle="--")
                ax5.fill_between(r_x, r_y, 0, where=[v >= 0 for v in r_y], color=GREEN, alpha=0.12)
                ax5.fill_between(r_x, r_y, 0, where=[v < 0 for v in r_y], color=RED, alpha=0.12)
                ax5.set_xlabel("apuesta nº")
            else:
                ax5.text(0.5, 0.5, "Hacen falta %d+ apuestas resueltas" % W, ha="center",
                         va="center", transform=ax5.transAxes, color=GREY)
            ax5.set_title("Yield móvil (últimas %d apuestas)" % W, color=NAVY, fontweight="bold")
            ax5.yaxis.set_major_formatter(FuncFormatter(lambda v, _: "%.0f%%" % v))

            weeks = OrderedDict()
            for u in dated:
                iso = ts(u).isocalendar()
                key = "%dS%02d" % (iso[0] % 100, iso[1])
                weeks[key] = weeks.get(key, 0.0) + _pnl(u)
            wl = list(weeks)
            wp = [weeks[k] for k in wl]
            ax6.bar(range(len(wl)), wp, color=[GREEN if p >= 0 else RED for p in wp], alpha=0.85)
            ax6.axhline(0, color=GREY, linewidth=0.8)
            ax6.set_xticks(range(len(wl)))
            ax6.set_xticklabels(wl, rotation=30, ha="right")
            ax6.set_title("Beneficio por semana", color=NAVY, fontweight="bold")
            ax6.yaxis.set_major_formatter(FuncFormatter(lambda v, _: "%.0f" % v))
            fig.tight_layout(pad=2.0)
            out.append(save(fig, "trends.png"))

        if which in ("all", "quality"):
            fig, (ax7, ax8) = plt.subplots(1, 2, figsize=(13, 5))
            # calibration: actual hit rate vs the probability the odds imply
            cal_defs = [("<20%", 0, 20), ("20-35%", 20, 35), ("35-50%", 35, 50),
                        ("50-65%", 50, 65), ("65%+", 65, 101)]
            cal = OrderedDict((lbl, {"n": 0, "wins": 0, "impsum": 0.0}) for lbl, _, _ in cal_defs)
            for u in dated:
                o = (u.get("fair") or 0) if has_fair else (u.get("odds") or 0)
                if o <= 1 or abs(_pnl(u)) <= MONEY_EPS or u.get("push"):      # pushes say nothing
                    continue
                imp = 100.0 / o
                for lbl, lo, hi in cal_defs:
                    if lo <= imp < hi:
                        c = cal[lbl]
                        c["n"] += 1
                        c["impsum"] += imp
                        c["wins"] += _won(u)
                        break
            usedc = [(lbl, c) for lbl, c in cal.items() if c["n"] > 0]
            if usedc:
                xs2 = range(len(usedc))
                exp = [c["impsum"] / c["n"] for _, c in usedc]
                act = [c["wins"] / c["n"] * 100 for _, c in usedc]
                w = 0.38
                ax7.bar([x - w / 2 for x in xs2], exp, width=w, color=GREY, alpha=0.7,
                        label="justa (fair)" if has_fair else "implícita (cuota)")
                ax7.bar([x + w / 2 for x in xs2], act, width=w,
                        color=[GREEN if a >= e else RED for a, e in zip(act, exp)],
                        alpha=0.9, label="acierto real")
                ax7.set_xticks(list(xs2))
                ax7.set_xticklabels(["%s\n(n=%d)" % (lbl, c["n"]) for lbl, c in usedc])
                for x, a in enumerate(act):
                    ax7.text(x + w / 2, a + 1, "%.0f%%" % a, ha="center", fontsize=8)
                ax7.legend(fontsize=8)
            else:
                ax7.text(0.5, 0.5, "Sin cuotas todavía", ha="center", va="center",
                         transform=ax7.transAxes, color=GREY)
            ax7.set_title("Calibración — probabilidad %s vs acierto real" % ("justa" if has_fair else "implícita"),
                          color=NAVY, fontweight="bold")
            ax7.yaxis.set_major_formatter(FuncFormatter(lambda v, _: "%.0f%%" % v))

            # expected (EV, or else CLV) vs actual cumulative profit; the
            # expected line starts at the first bet with it, from the actual
            # profit there, so the gap after is like for like
            edge = "ev" if has_ev else "clv"
            act_cum, xs3, a_r, first = [], [], 0.0, None
            for i, u in enumerate(dated, 1):
                a_r += _pnl(u)
                act_cum.append(a_r)
                xs3.append(i)
                if first is None and u.get(edge) is not None:
                    first = i - 1
            ax8.plot(xs3, act_cum, color=BLUE, linewidth=2, label="real")
            if first is not None:
                anchor = act_cum[first]
                exp_cum, xs_exp, e_r = [], [], anchor
                for i, u in enumerate(dated[first:], first + 1):
                    if u.get(edge) is not None:
                        e_r += (u.get("stake") or 0) * u[edge] / 100.0
                    exp_cum.append(e_r)
                    xs_exp.append(i)
                ax8.plot(xs_exp, exp_cum, color=GREY, linewidth=2, linestyle="--", label="esperado (EV declarado)" if has_ev else "esperado (CLV)")
                tail = act_cum[first:]
                ax8.fill_between(xs_exp, tail, exp_cum, where=[a < e for a, e in zip(tail, exp_cum)],
                                 color=RED, alpha=0.10)
                ax8.fill_between(xs_exp, tail, exp_cum, where=[a >= e for a, e in zip(tail, exp_cum)],
                                 color=GREEN, alpha=0.10)
                if first > 0:
                    ax8.axvline(first + 1, color=GREY, linewidth=0.8, linestyle=":", alpha=0.7)
                    ax8.text(first + 1, anchor, " empieza el " + edge.upper(), fontsize=7, color=GREY, va="bottom")
            else:
                ax8.text(0.5, 0.92, "Sin CLV: solo el beneficio real", ha="center", va="center",
                         transform=ax8.transAxes, color=GREY, fontsize=8)
            ax8.axhline(0, color=GREY, linewidth=0.8)
            ax8.set_xlabel("apuesta nº")
            ax8.legend(fontsize=8)
            ax8.set_title("Beneficio esperado vs real" + (" — el hueco del EV inflado" if has_ev else ""),
                          color=NAVY, fontweight="bold")
            ax8.yaxis.set_major_formatter(FuncFormatter(lambda v, _: "%.0f" % v))
            fig.tight_layout(pad=2.0)
            out.append(save(fig, "quality.png"))

        withclv = [u for u in dated if u.get("clv") is not None]
        if which in ("all", "clv") and withclv:
            fig, ((ax9, ax10), (ax11, ax12)) = plt.subplots(2, 2, figsize=(13, 9))
            vals = [u["clv"] for u in withclv]
            ax9.bar(range(len(vals)), vals, color=[GREEN if c > 0 else RED for c in vals], alpha=0.85, width=0.85)
            window = max(3, len(vals) // 10)
            roll = [statistics.mean(vals[max(0, i - window + 1):i + 1]) for i in range(len(vals))]
            ax9.plot(range(len(vals)), roll, color=BLUE, linewidth=2, label="media móvil (%d)" % window)
            ax9.axhline(0, color=NAVY, linewidth=0.8)
            ax9.set_title("CLV por apuesta  (bate el cierre %d/%d)" % (sum(1 for c in vals if c > 0), len(vals)),
                          color=NAVY, fontweight="bold")
            ax9.set_ylabel("CLV %")
            ax9.legend(fontsize=8, loc="upper left")

            # stated EV vs realized CLV by EV bucket (OddsHub); else mean CLV by odds range
            paired = [u for u in withclv if u.get("ev") is not None]
            if paired:
                ev_defs = [("<6%", 0, 6), ("6-10%", 6, 10), ("10-15%", 10, 15), ("15-20%", 15, 20), ("20%+", 20, 1e9)]
                bk = OrderedDict((lbl, [0, 0.0, 0.0]) for lbl, _, _ in ev_defs)
                for u in paired:
                    for lbl, lo, hi in ev_defs:
                        if lo <= u["ev"] < hi:
                            bk[lbl][0] += 1
                            bk[lbl][1] += u["ev"]
                            bk[lbl][2] += u["clv"]
                            break
                used = [(lbl, d) for lbl, d in bk.items() if d[0]]
                xs9 = range(len(used))
                stated = [d[1] / d[0] for _, d in used]
                real = [d[2] / d[0] for _, d in used]
                w = 0.38
                ax10.bar([x - w / 2 for x in xs9], stated, width=w, color=GREY, alpha=0.7, label="EV declarado")
                ax10.bar([x + w / 2 for x in xs9], real, width=w, color=[GREEN if r > 0 else RED for r in real],
                         alpha=0.9, label="CLV real")
                ax10.axhline(0, color=NAVY, linewidth=0.6)
                ax10.set_xticks(list(xs9))
                ax10.set_xticklabels(["%s\n(n=%d)" % (lbl, d[0]) for lbl, d in used])
                for x, r in enumerate(real):
                    ax10.text(x + w / 2, r, "%.1f%%" % r, ha="center", va="bottom" if r >= 0 else "top", fontsize=8)
                ax10.legend(fontsize=8)
                ax10.set_title("EV declarado vs CLV real, por rango de EV", color=NAVY, fontweight="bold")
                ax10.yaxis.set_major_formatter(FuncFormatter(lambda v, _: "%.0f%%" % v))
            else:
                o_defs = [("<2.0", 0, 2), ("2-3", 2, 3), ("3-3.5", 3, 3.5), ("3.5-6", 3.5, 6), ("6+", 6, 1e9)]
                ob = OrderedDict((lbl, []) for lbl, _, _ in o_defs)
                for u in withclv:
                    o = u.get("odds") or 0
                    for lbl, lo, hi in o_defs:
                        if lo <= o < hi:
                            ob[lbl].append(u["clv"])
                            break
                used = [(lbl, v) for lbl, v in ob.items() if v]
                means = [statistics.mean(v) for _, v in used]
                ax10.bar(range(len(used)), means, color=[GREEN if m > 0 else RED for m in means], alpha=0.9)
                ax10.axhline(0, color=NAVY, linewidth=0.6)
                ax10.set_xticks(range(len(used)))
                ax10.set_xticklabels(["%s\n(n=%d)" % (lbl, len(v)) for lbl, v in used])
                for x, m in enumerate(means):
                    ax10.text(x, m, "%+.1f%%" % m, ha="center", va="bottom" if m >= 0 else "top", fontsize=8)
                ax10.margins(y=0.2)
                ax10.set_title("CLV medio por rango de cuota", color=NAVY, fontweight="bold")
                ax10.yaxis.set_major_formatter(FuncFormatter(lambda v, _: "%.1f%%" % v))

            # OddsHub: the value claimed (EV) vs what the closing line gave
            # (CLV), cumulative; else the CLV against what results gave
            if len(paired) >= 3:
                exp_e, real_e, xs11, ce, cr = [], [], [], 0.0, 0.0
                for i, u in enumerate(paired, 1):
                    ce += (u.get("stake") or 0) * u["ev"] / 100.0
                    cr += (u.get("stake") or 0) * u["clv"] / 100.0
                    exp_e.append(ce)
                    real_e.append(cr)
                    xs11.append(i)
                ax11.plot(xs11, exp_e, color=GREY, linewidth=2, linestyle="--", label="EV declarado")
                ax11.plot(xs11, real_e, color=BLUE, linewidth=2, label="CLV real")
                ax11.fill_between(xs11, real_e, exp_e, where=[r < e for r, e in zip(real_e, exp_e)],
                                  color=RED, alpha=0.10)
                ax11.fill_between(xs11, real_e, exp_e, where=[r >= e for r, e in zip(real_e, exp_e)],
                                  color=GREEN, alpha=0.10)
                ax11.axhline(0, color=GREY, linewidth=0.8)
                surv = (cr / ce * 100) if ce > 0 else 0
                ax11.set_title("EV declarado vs CLV real  (%s, acumulado) — sobrevive el %d%%" % (unit, round(surv)),
                               color=NAVY, fontweight="bold")
                ax11.set_xlabel("apuesta nº (con EV y CLV)")
                ax11.legend(fontsize=8)
                ax11.yaxis.set_major_formatter(FuncFormatter(lambda v, _: "%.0f" % v))
            elif len(withclv) >= 3:
                clv_e, real_e, xs11, ce, cr = [], [], [], 0.0, 0.0
                for i, u in enumerate(withclv, 1):
                    ce += (u.get("stake") or 0) * u["clv"] / 100.0
                    cr += _pnl(u)
                    clv_e.append(ce)
                    real_e.append(cr)
                    xs11.append(i)
                ax11.plot(xs11, clv_e, color=GREY, linewidth=2, linestyle="--", label="CLV en " + unit)
                ax11.plot(xs11, real_e, color=BLUE, linewidth=2, label="beneficio real")
                ax11.fill_between(xs11, real_e, clv_e, where=[r < e for r, e in zip(real_e, clv_e)],
                                  color=RED, alpha=0.10)
                ax11.fill_between(xs11, real_e, clv_e, where=[r >= e for r, e in zip(real_e, clv_e)],
                                  color=GREEN, alpha=0.10)
                ax11.axhline(0, color=GREY, linewidth=0.8)
                ax11.set_title("CLV en %s vs beneficio real  (acumulado)" % unit, color=NAVY, fontweight="bold")
                ax11.set_xlabel("apuesta nº (con CLV)")
                ax11.legend(fontsize=8)
                ax11.yaxis.set_major_formatter(FuncFormatter(lambda v, _: "%.0f" % v))
            else:
                ax11.text(0.5, 0.5, "Hacen falta más apuestas con CLV", ha="center", va="center",
                          transform=ax11.transAxes, color=GREY)
                ax11.set_title("CLV en %s vs beneficio real" % unit, color=NAVY, fontweight="bold")

            if len(vals) >= 5:
                lo_c, hi_c = min(vals), max(vals)
                span = max(1e-6, hi_c - lo_c)
                nbins = min(30, max(6, len(vals) // 5))
                counts = [0] * nbins
                for c in vals:
                    counts[min(nbins - 1, int((c - lo_c) / span * nbins))] += 1
                centers = [lo_c + span * (k + 0.5) / nbins for k in range(nbins)]
                ax12.bar(centers, counts, width=span / nbins * 0.95,
                         color=[GREEN if c > 0 else RED for c in centers], alpha=0.85)
                m, med = statistics.mean(vals), statistics.median(vals)
                ax12.axvline(0, color=NAVY, linewidth=1)
                ax12.axvline(m, color=BLUE, linewidth=2, label="media %+.1f%%" % m)
                ax12.axvline(med, color=BLUE, linewidth=1.5, linestyle="--", label="mediana %+.1f%%" % med)
                neg = sum(1 for c in vals if c < 0)
                ax12.set_title("Distribución del CLV — %d/%d cerraron en contra" % (neg, len(vals)),
                               color=NAVY, fontweight="bold")
                ax12.set_xlabel("CLV %")
                ax12.legend(fontsize=8)
                ax12.xaxis.set_major_formatter(FuncFormatter(lambda v, _: "%.0f%%" % v))
            else:
                ax12.text(0.5, 0.5, "Hacen falta más datos de CLV", ha="center", va="center",
                          transform=ax12.transAxes, color=GREY)
                ax12.set_title("Distribución del CLV", color=NAVY, fontweight="bold")
            fig.tight_layout(pad=2.0)
            out.append(save(fig, "clv.png"))

        if which in ("all", "profiles"):
            fig, (ax13, ax14) = plt.subplots(1, 2, figsize=(13, 5))
            if has_profile:
                bar_groups(ax13, grouped(lambda u: (u.get("profile") or "Sin perfil").split(":")[-1].strip(), width=12),
                           "Beneficio por perfil  (yield · n)")
            else:
                bar_groups(ax13, grouped(lambda u: tipsters.get(u.get("tipster_id")) or "Sin tipster"),
                           "Beneficio por tipster  (yield · n)")
            bar_groups(ax14, grouped(lambda u: u.get("sport") or "Otro"), "Beneficio por deporte  (yield · n)")
            fig.tight_layout(pad=2.0)
            out.append(save(fig, "profiles.png"))
        return out, None
    except Exception as e:
        plt.close("all")
        log.exception("graphs failed")
        return None, str(e)[:150]
