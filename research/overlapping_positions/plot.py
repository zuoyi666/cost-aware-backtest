"""Generate article SVGs from results.json using only the Python standard library."""

from html import escape
from pathlib import Path
import json

root = Path(__file__).resolve().parent
import sys

results = Path(sys.argv[1]) if len(sys.argv) > 1 else root / "results"
assets = results / "figures"
assets.mkdir(exist_ok=True)
data = json.loads((results / "results.json").read_text(encoding="utf-8"))
toy, sim = data["example"], data["simulation"]
INK, SUB, RULE, BLUE, RUST, PAPER = "#141e33", "#4e5e75", "#d2d7e0", "#2447bc", "#b84827", "#faf9f5"
parts = []


def start(height, title, alt):
    parts.clear()
    parts.extend(
        [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="680" height="{height}" viewBox="0 0 680 {height}" role="img" aria-labelledby="tit desc">',
            '<title id="tit">'
            + escape(title)
            + '</title><desc id="desc">'
            + escape(alt)
            + "</desc>",
        ]
    )
    box(0, 0, 680, height, PAPER)


def finish(name):
    (assets / (name + ".svg")).write_text("\n".join(parts + ["</svg>"]) + "\n", encoding="utf-8")


def box(x, y, w, h, fill, rounding=0):
    parts.append(
        f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" fill="{fill}" rx="{rounding}"/>'
    )


def txt(x, y, text, size=18, color=INK, anchor="start", weight=400):
    parts.append(
        f'<text x="{x:.2f}" y="{y:.2f}" font-family="Arial, Helvetica, sans-serif" font-size="{size}" fill="{color}" text-anchor="{anchor}" font-weight="{weight}">{escape(text)}</text>'
    )


def line(x1, y1, x2, y2, c=RULE, w=1.2, dash=""):
    dashed = f' stroke-dasharray="{dash}"' if dash else ""
    parts.append(
        f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" stroke="{c}" stroke-width="{w}"{dashed}/>'
    )


def dot(x, y, r, fill, stroke="none", sw=1.7):
    parts.append(
        f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{r}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>'
    )


def num(n):
    if n == 0:
        return "0"
    return ("+" if n > 0 else "−") + f"{abs(n):g}"


start(
    446,
    "Four two-day trades, two daily ledgers",
    "Each line runs from purchase to sale. Shares close at 100, 104, 102, 105, 104 and 108 dollars. On day two, daily marks show a two-dollar loss, while one trade closes at a one-dollar profit.",
)
xs = [55 + i * 114 for i in range(6)]
box(xs[2] - 49, 10, 98, 165, "#e7ebfa", 6)
for i, x in enumerate(xs):
    txt(x, 35, "Day " + str(i), 17, BLUE if i == 2 else SUB, "middle", 700 if i == 2 else 400)
    txt(x, 62, "$" + str(int(toy["closes"][i])), 22, INK, "middle", 700)
    line(x, 77, x, 165)
for i in range(4):
    y = 84 + i * 25
    line(xs[i], y, xs[i + 2], y, INK, 2.4)
    dot(xs[i], y, 6, PAPER, INK, 2.6)
    dot(xs[i + 2], y, 6.6, INK)
dot(40, 196, 5.6, PAPER, INK, 2.4)
txt(54, 202, "Buy ½ share", 17, INK)
dot(195, 196, 6.1, INK)
txt(209, 202, "Sell", 17)
box(324, 189, 15, 15, BLUE)
txt(347, 202, "Daily marks", 17, INK, "start", 700)
box(509, 189, 15, 15, RUST)
txt(532, 202, "Exit only", 17, INK, "start", 700)
line(22, 219, 658, 219)
zero = 332
unit = 26
box(xs[2] - 49, 227, 98, 209, "#e7ebfa", 6)
for tick in (-2, 0, 2):
    y = zero - unit * tick
    line(
        98,
        y,
        663,
        y,
        "#939daf" if not tick else "#c6cedb",
        1.45 if not tick else 1,
        "5 4" if tick else "",
    )
    txt(75, y + 6, ("−" if tick < 0 else "") + "$" + str(abs(tick)), 17, SUB, "end")
for j, (key, c) in enumerate([("marked", BLUE), ("exit_only", RUST)]):
    for i, n in enumerate(toy[key]):
        x = xs[i + 1] + (-22 if j == 0 else 22)
        top = zero - n * unit
        box(x - 15, min(top, zero), 30, abs(n) * unit if n else 2, c)
        txt(x, top - 8 if n >= 0 else top + 21, num(n), 17.5, c, "middle", 700)
for i, x in enumerate(xs[1:], 1):
    txt(x, 430, "Day " + str(i), 17, INK if i == 2 else SUB, "middle", 700 if i == 2 else 400)
finish("01-two-ledgers")

start(
    238,
    "Daily volatility of the same simulated book",
    "In basis points, daily volatility is 35.86 for the target basket, 35.87 when marked daily and 15.86 when booked only at exit.",
)
txt(21, 32, "Daily volatility", 20, INK, "start", 700)
txt(655, 32, "basis points", 17, SUB, "end")
base = 181
scale = 9.95
for tick in [0, 10, 20, 30, 40]:
    x = base + tick * scale
    line(x, 50, x, 196, RULE, 1.1)
    txt(x, 220, str(tick), 16, SUB, "middle")
for j, (key, label, c) in enumerate(
    [
        ("reference", "Reference", "#59677e"),
        ("marked", "Daily marks", BLUE),
        ("exit_only", "Exit only", RUST),
    ]
):
    v = sim["summary"][key]["daily_sd_bp"]
    y = 73 + j * 50
    txt(21, y + 6, label, 18.5, INK, "start", 700)
    box(base, y - 11, v * scale, 22, c)
    txt(656, y + 7, f"{v:.2f}", 21, c, "end", 700)
finish("02-daily-risk")

start(
    328,
    "Correlation of daily returns at successive lags",
    "Exit-only returns have a lag-one correlation of 0.795, falling towards zero by lag five. The marked daily returns have near-zero correlations.",
)
txt(21, 33, "Autocorrelation", 20, INK, "start", 700)
dot(346, 27, 6, BLUE)
txt(360, 33, "Daily marks", 17, INK, "start", 700)
box(519, 21, 12, 12, RUST)
txt(540, 33, "Exit only", 17, INK, "start", 700)
xx = lambda i: 96 + i * 105
yy = lambda v: 232 - 194 * v
for v in [0, 0.2, 0.4, 0.6, 0.8]:
    line(67, yy(v), 652, yy(v), "#8f99a9" if not v else RULE, 1.45 if not v else 1)
    txt(53, yy(v) + 6, f"{v:.1f}", 16, SUB, "end")
for key, c in [("exit_only", RUST), ("marked", BLUE)]:
    seq = sim["lag_correlations"][key]
    for i in range(len(seq) - 1):
        line(
            xx(i),
            yy(seq[i]),
            xx(i + 1),
            yy(seq[i + 1]),
            c,
            2.55,
            "7 5" if key == "exit_only" else "",
        )
    for i, v in enumerate(seq):
        x, y = xx(i), yy(v)
        if key == "exit_only":
            box(x - 6, y - 6, 12, 12, c)
        else:
            dot(x, y, 5.2, PAPER, c, 3)
    v = seq[0]
    txt(xx(0) + 1, yy(v) - 13, f"{v:.3f}".replace("-", "−"), 17.5, c, "middle", 700)
for i in range(6):
    txt(xx(i), 277, str(i + 1), 17, INK, "middle")
txt(358, 310, "Days apart", 17, SUB, "middle")
finish("03-shared-days")

start(
    220,
    "A one-day delay passes the volatility check",
    "The delayed series has almost the same volatility but loses its same-day correlation with the reference.",
)
txt(22, 33, "Timing check", 21, INK, "start", 700)
txt(430, 33, "Volatility ratio", 18, SUB, "end")
txt(656, 33, "Same-day correlation", 18, SUB, "end")
line(22, 53, 658, 53)
for j, (key, label, c) in enumerate(
    [
        ("marked", "Daily marks", BLUE),
        ("delayed", "One day late", RUST),
        ("exit_only", "Exit only", INK),
    ]
):
    row = sim["summary"][key]
    y = 89 + j * 50
    txt(22, y, label, 21, c, "start", 700)
    txt(430, y, f"{row['relative_to_reference']:.5f}", 21, c, "end", 700)
    txt(656, y, f"{row['same_day_correlation']:.5f}".replace("-", "−"), 21, c, "end", 700)
finish("04-timing-check")
