#!/usr/bin/env python3
"""
roadmap.py — render an "AI Model Delivery Roadmap" Gantt chart (SVG + PNG)
from a models CSV, in the style of chart-reference.png / CHART_SPEC.md.

Single-file. Reads a CSV (see CHART_SPEC.md §8), derives the marks, builds a
self-contained SVG (fonts embedded), and rasterizes it to PNG via cairosvg.

Usage:
    uv run python roadmap.py --csv models.csv --out out.png
    uv run python roadmap.py --csv models.csv --out out.png --today 2026-06-28 \
        --title "AI Model Delivery Roadmap"

Everything visual is driven by the CSV + a handful of CLI knobs; defaults
reproduce the reference. Writes both <out>.svg and <out> (png).
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path

# --------------------------------------------------------------------------
# Geometry constants (ported 1:1 from GanttFlex.dc.html / the embedded JS)
# --------------------------------------------------------------------------
MW = 48                      # month column width (px)
GUTTER = 196                 # left label gutter width
PLOT_W = 912                 # plot area width (19 months * 48)
ROW_H = 50                   # row height
N_ROWS_HINT = 7

PAGE_PAD_T = 48
PAGE_PAD_X = 40
PAGE_PAD_B = 56
CARD_PAD_T = 22
CARD_PAD_X = 26
CARD_PAD_B = 16

CARD_W = GUTTER + PLOT_W + CARD_PAD_X * 2          # 1160
PAGE_W = CARD_W + PAGE_PAD_X * 2                    # 1240

# absolute origins
CARD_LEFT = PAGE_PAD_X                              # 40
CONTENT_LEFT = CARD_LEFT + CARD_PAD_X              # 66
PLOT_LEFT = CONTENT_LEFT + GUTTER                  # 262  (x of month slot 0)

# --------------------------------------------------------------------------
# Palette (oklch source values, matching CHART_SPEC §7)
# --------------------------------------------------------------------------
OKLCH = {
    "prod":  (0.60, 0.10, 150),
    "labs":  (0.72, 0.12, 72),
    "plan":  (0.62, 0.02, 255),
    "dep":   (0.60, 0.13, 35),
}
INK = "#6f6a62"           # gray ink for filled approval markers / pills
QBAND = (0.975, 0.004, 95)
FUTURE = (0.93, 0.006, 250)   # future wash, alpha .45

MON = ["Dec", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep",
       "Oct", "Nov", "Dec", "Jan", "Feb", "Mar", "Apr", "May", "Jun"]

FONT_URLS = {
    "HankenGrotesk-VF.ttf":
        "https://raw.githubusercontent.com/google/fonts/main/ofl/hankengrotesk/HankenGrotesk%5Bwght%5D.ttf",
    "IBMPlexMono-Regular.ttf":
        "https://raw.githubusercontent.com/google/fonts/main/ofl/ibmplexmono/IBMPlexMono-Regular.ttf",
    "IBMPlexMono-Medium.ttf":
        "https://raw.githubusercontent.com/google/fonts/main/ofl/ibmplexmono/IBMPlexMono-Medium.ttf",
    "IBMPlexMono-SemiBold.ttf":
        "https://raw.githubusercontent.com/google/fonts/main/ofl/ibmplexmono/IBMPlexMono-SemiBold.ttf",
}

HANKEN = "Hanken Grotesk"
PLEX = "IBM Plex Mono"


# ==========================================================================
# Color math:  oklch -> sRGB hex, and color-mix(in oklch, C p%, #fff)
# ==========================================================================
def _oklch_to_rgb(L: float, C: float, H_deg: float) -> tuple[int, int, int]:
    h = math.radians(H_deg)
    a, b = C * math.cos(h), C * math.sin(h)
    l_ = L + 0.3963377774 * a + 0.2158037573 * b
    m_ = L - 0.1055613458 * a - 0.0638541728 * b
    s_ = L - 0.0894841775 * a - 1.2914855480 * b
    l, m, s = l_ ** 3, m_ ** 3, s_ ** 3
    r = 4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s
    g = -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s
    bl = -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s

    def gam(x: float) -> int:
        x = min(1.0, max(0.0, x))
        x = 12.92 * x if x <= 0.0031308 else 1.055 * x ** (1 / 2.4) - 0.055
        return round(255 * x)

    return gam(r), gam(g), gam(bl)


def oklch_hex(L: float, C: float, H: float) -> str:
    r, g, b = _oklch_to_rgb(L, C, H)
    return f"#{r:02x}{g:02x}{b:02x}"


def tint(key: str, pct: float) -> str:
    """color-mix(in oklch, OKLCH[key] pct%, #fff) -> hex.

    White is achromatic (chroma 0, powerless hue), so the mix keeps the
    source hue, and scales L toward 1 and C toward 0 by (1-pct).
    """
    L, C, H = OKLCH[key]
    f = pct / 100.0
    Lm = f * L + (1 - f) * 1.0
    Cm = f * C
    return oklch_hex(Lm, Cm, H)


def rgba(L: float, C: float, H: float, alpha: float) -> str:
    r, g, b = _oklch_to_rgb(L, C, H)
    return f"rgba({r},{g},{b},{alpha})"


# precomputed solid hues
C_PROD = oklch_hex(*OKLCH["prod"])
C_LABS = oklch_hex(*OKLCH["labs"])
C_PLAN = oklch_hex(*OKLCH["plan"])
C_DEP = oklch_hex(*OKLCH["dep"])


# ==========================================================================
# Data model
# ==========================================================================
@dataclass
class Phase:
    status: str   # "Labs" | "Prod"
    a: float      # start month index
    b: float      # end month index


@dataclass
class Net:
    name: str
    a: float      # activation month index


@dataclass
class Roadmap:
    letter: str   # "B" | "C"
    m: float      # month index


@dataclass
class Model:
    name: str
    type: str
    level: str
    deliver: float
    phases: list[Phase] = field(default_factory=list)
    deprec: float | None = None
    nets: list[Net] = field(default_factory=list)
    roadmap: list[Roadmap] = field(default_factory=list)


def month_index(ym: str, start_year: int, start_month: int) -> float | None:
    """Convert 'YYYY-MM' to months-since-start (0-based). Blank -> None."""
    ym = (ym or "").strip()
    if not ym:
        return None
    y, m = ym.split("-")
    return (int(y) - start_year) * 12 + (int(m) - start_month)


def load_models(csv_path: Path, start_year: int, start_month: int,
                end_idx: float) -> list[Model]:
    models: list[Model] = []
    with csv_path.open(newline="") as fh:
        for row in csv.DictReader(fh):
            if not (row.get("model") or "").strip():
                continue
            mi = lambda col: month_index(row.get(col, ""), start_year, start_month)
            labs, prod, dep = mi("labs_start"), mi("prod_start"), mi("deprecation_date")
            ad, jw = mi("ad_available"), mi("jw_available")
            b_t, c_t = mi("approval_b_target"), mi("approval_c_target")

            deliver_candidates = [x for x in (labs, prod) if x is not None]
            deliver = min(deliver_candidates) if deliver_candidates else 0.0

            phases: list[Phase] = []
            if labs is not None:
                labs_end = prod if prod is not None else (dep if dep is not None else end_idx)
                phases.append(Phase("Labs", labs, labs_end))
            if prod is not None:
                prod_end = dep if dep is not None else end_idx
                phases.append(Phase("Prod", prod, prod_end))

            nets = [Net(n, a) for n, a in (("AD", ad), ("JW", jw)) if a is not None]
            roadmap = [Roadmap(l, m) for l, m in (("B", b_t), ("C", c_t)) if m is not None]

            models.append(Model(
                name=row["model"].strip(),
                type=(row.get("model_type") or "").strip(),
                level=(row.get("approval_level") or "").strip(),
                deliver=deliver, phases=phases, deprec=dep,
                nets=nets, roadmap=roadmap,
            ))
    return models


def status_color(status: str) -> str:
    return C_PROD if status == "Prod" else (C_LABS if status == "Labs" else C_PLAN)


def current_status(m: Model, today: float) -> str:
    if m.deliver > today:
        return "Planned"
    for ph in m.phases:
        if ph.a <= today < ph.b:
            return ph.status
    return m.phases[-1].status if m.phases else "Planned"


# ==========================================================================
# SVG building helpers
# ==========================================================================
class SVG:
    def __init__(self) -> None:
        self.parts: list[str] = []

    def add(self, s: str) -> None:
        self.parts.append(s)

    def rect(self, x, y, w, h, *, fill="none", rx=0, stroke=None, sw=1.0,
             dash=None, opacity=None, fill_opacity=None):
        a = [f'x="{x:.2f}"', f'y="{y:.2f}"', f'width="{max(w,0):.2f}"',
             f'height="{max(h,0):.2f}"', f'fill="{fill}"']
        if rx:
            a.append(f'rx="{rx}"')
        if stroke:
            a.append(f'stroke="{stroke}"')
            a.append(f'stroke-width="{sw}"')
        if dash:
            a.append(f'stroke-dasharray="{dash}"')
        if opacity is not None:
            a.append(f'opacity="{opacity}"')
        if fill_opacity is not None:
            a.append(f'fill-opacity="{fill_opacity}"')
        self.add(f'<rect {" ".join(a)}/>')

    def line(self, x1, y1, x2, y2, stroke, sw=1.0, dash=None, opacity=None,
             cap=None):
        a = [f'x1="{x1:.2f}"', f'y1="{y1:.2f}"', f'x2="{x2:.2f}"', f'y2="{y2:.2f}"',
             f'stroke="{stroke}"', f'stroke-width="{sw}"']
        if dash:
            a.append(f'stroke-dasharray="{dash}"')
        if opacity is not None:
            a.append(f'opacity="{opacity}"')
        if cap:
            a.append(f'stroke-linecap="{cap}"')
        self.add(f'<line {" ".join(a)}/>')

    def circle(self, cx, cy, r, *, fill="none", stroke=None, sw=1.0, dash=None,
               filt=None):
        a = [f'cx="{cx:.2f}"', f'cy="{cy:.2f}"', f'r="{r:.2f}"', f'fill="{fill}"']
        if stroke:
            a.append(f'stroke="{stroke}"')
            a.append(f'stroke-width="{sw}"')
        if dash:
            a.append(f'stroke-dasharray="{dash}"')
        if filt:
            a.append(f'filter="url(#{filt})"')
        self.add(f'<circle {" ".join(a)}/>')

    def text(self, x, y, s, *, family=HANKEN, size=12, weight=400, fill="#000",
             anchor="start", spacing=0.0, upper=False):
        """Outline `s` to a vector <path> at baseline (x, y)."""
        if upper:
            s = s.upper()
        if not s:
            return
        sh = get_shaper(family, weight)
        spacing = spacing or 0.0
        if anchor in ("middle", "end"):
            w = sh.measure(s, size, spacing)
            x = x - w / 2 if anchor == "middle" else x - w
        d = sh.path(s, size, x, y, spacing)
        if d:
            self.add(f'<path d="{d}" fill="{fill}"/>')

    def svg(self) -> str:
        return "\n".join(self.parts)


# --------------------------------------------------------------------------
# Text shaping: outline glyphs to vector paths.
#
# cairosvg renders text through cairo's "toy" API, which supports only
# NORMAL/BOLD and cannot drive a variable font's weight axis (nor some
# glyphs like U+2192). So we outline every string to <path> ourselves via
# fonttools: faithful weights, faithful glyphs, renderer-independent SVG.
# --------------------------------------------------------------------------
FONT_DIR: Path = Path(__file__).parent / ".fonts"
_SHAPERS: dict[tuple[str, int], "Shaper"] = {}

# Hanken Grotesk is variable (instanced per weight); Plex Mono ships statics.
_PLEX_BY_WEIGHT = {400: "IBMPlexMono-Regular.ttf", 500: "IBMPlexMono-Medium.ttf",
                   600: "IBMPlexMono-SemiBold.ttf"}


class Shaper:
    """Outlines text in one (family, weight) to SVG path data + advances."""

    def __init__(self, family: str, weight: int):
        from fontTools.ttLib import TTFont
        if family == HANKEN:
            from fontTools.varLib.instancer import instantiateVariableFont
            font = instantiateVariableFont(
                TTFont(str(FONT_DIR / "HankenGrotesk-VF.ttf")),
                {"wght": weight}, inplace=False)
        else:
            # nearest available Plex static weight
            key = min(_PLEX_BY_WEIGHT, key=lambda w: abs(w - weight))
            font = TTFont(str(FONT_DIR / _PLEX_BY_WEIGHT[key]))
        self.upem = font["head"].unitsPerEm
        self.cmap = font.getBestCmap()
        self.hmtx = font["hmtx"]
        self.glyphset = font.getGlyphSet()
        self._notdef = ".notdef"

    def _gname(self, ch: str) -> str:
        return self.cmap.get(ord(ch), self._notdef)

    def advance(self, ch: str) -> float:
        """Advance width in font units."""
        try:
            return self.hmtx[self._gname(ch)][0]
        except KeyError:
            return self.hmtx[self._notdef][0]

    def measure(self, text: str, size: float, spacing: float = 0.0) -> float:
        s = size / self.upem
        w = sum(self.advance(ch) * s + spacing for ch in text)
        return w - spacing if text else 0.0

    def path(self, text: str, size: float, x: float, y: float,
             spacing: float) -> str:
        from fontTools.pens.svgPathPen import SVGPathPen
        from fontTools.pens.transformPen import TransformPen
        s = size / self.upem
        pen = SVGPathPen(self.glyphset)
        cur = x
        for ch in text:
            gname = self._gname(ch)
            if gname in self.glyphset:
                self.glyphset[gname].draw(TransformPen(pen, (s, 0, 0, -s, cur, y)))
            cur += self.advance(ch) * s + spacing
        return pen.getCommands()


def get_shaper(family: str, weight: int) -> Shaper:
    key = (family, weight)
    sh = _SHAPERS.get(key)
    if sh is None:
        sh = _SHAPERS[key] = Shaper(family, weight)
    return sh


def measure_text(family: str, weight: int, text: str, size: float,
                 spacing: float = 0.0) -> float:
    return get_shaper(family, weight).measure(text, size, spacing)


# ==========================================================================
# Chart renderer
# ==========================================================================
@dataclass
class Layout:
    today: float
    months: int
    end_idx: float
    start_year: int
    start_month: int
    show_approvals: bool = True
    show_networks: bool = True
    shade_future: bool = True
    title: str = "AI Model Delivery Roadmap"
    subtitle: str = "PLANNING VIEW · DEC 2025 → JUN 2027 · SOLID = ACTUAL · GHOSTED = PLANNED"
    card_title: str = "Model roadmap"

    def X(self, i: float) -> float:
        return PLOT_LEFT + i * MW + 24


def quarter_spans(months: int, start_year: int, start_month: int):
    """Yield (label, start_index, n_months) per calendar quarter in range."""
    spans = []
    i = 0
    while i < months:
        y = start_year + (start_month - 1 + i) // 12
        m = (start_month - 1 + i) % 12 + 1
        q = (m - 1) // 3 + 1
        # months remaining in this quarter
        q_start_month = (q - 1) * 3 + 1
        rem_in_q = q_start_month + 3 - m   # months until quarter end inclusive
        n = min(rem_in_q, months - i)
        spans.append((f"Q{q} '{y % 100:02d}", i, n))
        i += n
    return spans


def build_chart(models: list[Model], lay: Layout) -> tuple[str, float]:
    """Return (inner-svg-markup, total_height)."""
    g = SVG()
    today = lay.today
    todayX = lay.X(today)
    n_rows = len(models)

    # ---- vertical layout (absolute y) ----
    title_y = PAGE_PAD_T + 22
    sub_y = title_y + 18
    card_top = PAGE_PAD_T + 66           # title block + margin
    content_top = card_top + CARD_PAD_T
    header_y = content_top + 13
    axis_top = content_top + 20 + 12
    plot_top = axis_top + 28 + 4
    rows_h = n_rows * ROW_H
    rows_bottom = plot_top + rows_h
    legend_top = rows_bottom + 14 + 12
    footnote_y = legend_top + 22
    card_bottom = footnote_y + 10 + CARD_PAD_B
    total_h = card_bottom + PAGE_PAD_B

    def row_top(i: int) -> float:
        return plot_top + i * ROW_H

    def cy_bar(i: int) -> float:      # 46% centerline
        return row_top(i) + 0.46 * ROW_H

    def y_net(i: int) -> float:       # 78% network row
        return row_top(i) + 0.78 * ROW_H

    # ---- page + card chrome ----
    g.rect(0, 0, PAGE_W, total_h, fill="#f4f2ee")
    g.add(f'<rect x="{CARD_LEFT}" y="{card_top}" width="{CARD_W}" '
          f'height="{card_bottom - card_top}" rx="3" fill="#ffffff" '
          f'filter="url(#cardshadow)"/>')

    # ---- page title block ----
    g.text(CARD_LEFT, title_y, lay.title, family=HANKEN, size=28, weight=800,
           fill="#181613", spacing=-0.56)
    g.text(CARD_LEFT, sub_y, lay.subtitle, family=PLEX, size=12, weight=500,
           fill="#8f8980", spacing=0.24)

    # ---- card header ----
    g.text(CONTENT_LEFT, header_y, lay.card_title, family=HANKEN, size=16,
           weight=600, fill="#1c1b1a", spacing=-0.16)
    g.text(CONTENT_LEFT + GUTTER + PLOT_W, header_y, f"{n_rows} MODELS",
           family=PLEX, size=10, weight=500, fill="#9a948c", anchor="end",
           spacing=0.4)

    # ---- quarter bands (behind everything in plot) ----
    spans = quarter_spans(lay.months, lay.start_year, lay.start_month)
    for idx, (label, s, n) in enumerate(spans):
        x0 = PLOT_LEFT + s * MW
        w = n * MW
        if idx % 2 == 1:
            g.rect(x0, plot_top, w, rows_h, fill=oklch_hex(*QBAND))
        if idx > 0:
            g.line(x0, plot_top, x0, rows_bottom, "#f1eee9", 1.0)
        # quarter label (top of axis)
        g.text(x0 + w / 2, axis_top + 8, label, family=PLEX, size=9, weight=600,
               fill="#b6b0a6", anchor="middle", spacing=0.45)

    # ---- month labels ----
    for i in range(lay.months):
        lbl = MON[i] if i < len(MON) else month_label(i, lay)
        g.text(lay.X(i), axis_top + 23, lbl, family=PLEX, size=8, weight=500,
               fill="#c9c3b9", anchor="middle")

    # ---- future wash ----
    if lay.shade_future:
        g.rect(todayX, plot_top, lay.X(lay.end_idx) - todayX, rows_h,
               fill=rgba(*FUTURE, 0.45))

    # ---- row hairlines ----
    for i in range(n_rows):
        yc = row_top(i) + ROW_H / 2
        g.line(PLOT_LEFT, yc, PLOT_LEFT + PLOT_W, yc, "#f1eee8", 1.0)

    # ---- today line + label ----
    g.line(todayX, plot_top, todayX, rows_bottom, C_DEP, 1.5, opacity=0.5)
    g.text(todayX, plot_top - 6, "TODAY", family=PLEX, size=7, weight=600,
           fill=C_DEP, anchor="middle", spacing=0.84)

    # ---- per-row marks ----
    for i, m in enumerate(models):
        _draw_row(g, m, i, lay, today, todayX, row_top, cy_bar, y_net)

    # ---- legend + footnote ----
    _draw_legend(g, legend_top, footnote_y)

    return g.svg(), total_h


def month_label(i: int, lay: Layout) -> str:
    m = (lay.start_month - 1 + i) % 12
    return ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep",
            "Oct", "Nov", "Dec"][m]


def _bar_pieces(g: SVG, ph: Phase, lay: Layout, todayX: float, y: float, h: float):
    x0, x1 = lay.X(ph.a), lay.X(ph.b)
    is_labs = ph.status == "Labs"
    # solid (actual) portion
    if x0 < todayX:
        xa, xb = x0, min(x1, todayX)
        _bar_seg(g, xa, xb, y, h, is_labs, planned=False)
    # ghost (planned) portion
    if x1 > todayX:
        xa = max(x0, todayX)
        _bar_seg(g, xa, x1, y, h, is_labs, planned=True)


def _bar_seg(g: SVG, xa: float, xb: float, y: float, h: float, is_labs: bool,
             planned: bool):
    w = xb - xa
    if w <= 0:
        return
    if is_labs:
        if planned:
            base, stripe, border = tint("labs", 8), tint("labs", 24), tint("labs", 42)
        else:
            base, stripe, border = tint("labs", 16), tint("labs", 50), None
        g.rect(xa, y, w, h, fill=base, rx=3)
        pat = _hatch_id(g, stripe)
        g.rect(xa, y, w, h, fill=f"url(#{pat})", rx=3)
        if border:
            g.rect(xa, y, w, h, fill="none", rx=3, stroke=border, sw=1.0, dash="3,2")
    else:
        if planned:
            base, border = tint("prod", 9), tint("prod", 40)
            g.rect(xa, y, w, h, fill=base, rx=3, stroke=border, sw=1.0, dash="3,2")
        else:
            g.rect(xa, y, w, h, fill=tint("prod", 46), rx=3)


_HATCH_CACHE: dict[str, str] = {}


def _hatch_id(g: SVG, color: str) -> str:
    """Define (once) a 45° diagonal hatch pattern and return its id."""
    if color in _HATCH_CACHE:
        return _HATCH_CACHE[color]
    pid = f"hatch{len(_HATCH_CACHE)}"
    _HATCH_CACHE[color] = pid
    # CSS: repeating-linear-gradient(45deg, color 0 4px, transparent 4px 9px)
    # => 4px stripe / 9px period measured PERPENDICULAR to the 45° axis.
    # A rotated vertical-stripe tile compresses by cos45, so scale by sqrt(2).
    R2 = math.sqrt(2)
    tile = 9 * R2          # ~12.73
    strip = 4 * R2         # ~5.66
    g.add(
        f'<pattern id="{pid}" patternUnits="userSpaceOnUse" '
        f'width="{tile:.3f}" height="{tile:.3f}" patternTransform="rotate(45)">'
        f'<rect x="0" y="0" width="{strip:.3f}" height="{tile:.3f}" fill="{color}"/>'
        f'</pattern>'
    )
    return pid


def _marker(g: SVG, cx: float, cy: float, size: float, fill: bool, color: str,
            letter: str):
    r = size / 2
    fs = 11 if size > 19 else 9
    if fill:
        g.circle(cx, cy, r, fill=color, filt="markershadow")
        g.text(cx, cy + fs * 0.34, letter, family=HANKEN, size=fs, weight=600,
               fill="#ffffff", anchor="middle")
    else:
        g.circle(cx, cy, r, fill="#ffffff", stroke=color, sw=1.5, dash="2.5,2")
        g.text(cx, cy + fs * 0.34, letter, family=HANKEN, size=fs, weight=600,
               fill=color, anchor="middle")


def _draw_row(g, m: Model, i: int, lay: Layout, today: float, todayX: float,
              row_top, cy_bar, y_net):
    rt = row_top(i)
    ycb = cy_bar(i)
    ybar = ycb - 4.5

    # lifecycle bars
    for ph in m.phases:
        _bar_pieces(g, ph, lay, todayX, ybar, 9)

    # transition caption (→ prod / → labs)
    for j in range(1, len(m.phases)):
        if m.phases[j].status != m.phases[j - 1].status:
            g.text(lay.X(m.phases[j].a), rt + 8,
                   "→ " + m.phases[j].status.lower(),
                   family=PLEX, size=7.5, weight=500,
                   fill=status_color(m.phases[j].status),
                   anchor="middle", spacing=0.15)

    # deprecation tick + caption
    if m.deprec is not None:
        dx = lay.X(m.deprec)
        g.line(dx, rt + ROW_H * 0.14, dx, rt + ROW_H * 0.86, C_DEP, 1.5, dash="3,3")
        g.text(dx, rt + 8, "deprecate", family=PLEX, size=7.5, weight=500,
               fill=C_DEP, anchor="middle", spacing=0.15)

    # approval roadmap (dotted connector + B/C markers)
    if lay.show_approvals and m.roadmap:
        lastX = lay.X(m.roadmap[-1].m)
        dx = lay.X(m.deliver)
        g.line(dx, ycb, lastX, ycb, "#cdc7be", 1.5, dash="0.5,3")
        for r in m.roadmap:
            past = r.m <= today
            _marker(g, lay.X(r.m), ycb, 17, past, INK if past else C_PLAN, r.letter)

    # delivery marker
    past = m.deliver <= today
    first_status = m.phases[0].status if m.phases else "Planned"
    dcolor = status_color(first_status) if past else C_PLAN
    _marker(g, lay.X(m.deliver), ycb, 21, past, dcolor, m.level)

    # network pills
    if lay.show_networks:
        groups: dict[float, list[str]] = {}
        for net in m.nets:
            groups.setdefault(net.a, []).append(net.name)
        for a, names in groups.items():
            planned = a > today
            first = abs(a - m.deliver) < 1e-9
            label = ("" if first else "+") + " ".join(names)
            _pill(g, lay.X(a), y_net(i), label, planned)

    # left gutter label
    yc = rt + ROW_H / 2
    dotc = status_color(current_status(m, today))
    g.circle(CONTENT_LEFT + 3.5, yc - 6, 3.5, fill=dotc)
    g.text(CONTENT_LEFT + 13, yc - 2, m.name, family=HANKEN, size=13, weight=600,
           fill="#1c1b1a", spacing=-0.13)
    g.text(CONTENT_LEFT, yc + 12, m.type, family=PLEX, size=9, weight=500,
           fill="#a59f96", spacing=0.09)


def _pill(g: SVG, cx: float, y: float, label: str, planned: bool):
    fs = 8
    tw = measure_text(PLEX, 600, label, fs, 0.24)
    pad = 5
    w = tw + pad * 2
    h = 13
    x = cx - w / 2
    border = "#d8d2c9"
    txtc = "#a9a399" if planned else "#6f6a62"
    g.rect(x, y - h / 2, w, h, fill="#ffffff", rx=3, stroke=border, sw=1.0,
           dash="2.5,2" if planned else None)
    g.text(cx, y + fs * 0.35, label, family=PLEX, size=fs, weight=600, fill=txtc,
           anchor="middle", spacing=0.24)


def _draw_legend(g: SVG, top: float, footnote_y: float):
    # swatch + label pairs, laid out left-to-right with wrapping
    x = CONTENT_LEFT
    y = top
    # top border
    g.line(CONTENT_LEFT, top - 12, CONTENT_LEFT + GUTTER + PLOT_W, top - 12,
           "#efece7", 1.0)
    gap = 18
    sw_h = 8

    def label(text, adv):
        nonlocal x
        g.text(x, y + 4, text, family=HANKEN, size=10, weight=500, fill="#736e66",
               spacing=0.1)
        x += measure_text(HANKEN, 500, text, 10, 0.1) + adv + gap

    def chip_box(fill, stripe=None, border=None, dash=None):
        nonlocal x
        g.rect(x, y - sw_h / 2, 14, sw_h, fill=fill, rx=2,
               stroke=border, sw=1.0, dash=dash)
        if stripe:
            pat = _hatch_id(g, stripe)
            g.rect(x, y - sw_h / 2, 14, sw_h, fill=f"url(#{pat})", rx=2)
        x += 14 + 6

    def dot(fill=None, ring=None):
        nonlocal x
        if fill:
            g.circle(x + 6.5, y, 6.5, fill=fill)
        else:
            g.circle(x + 6.5, y, 6.5, fill="#ffffff", stroke=ring, sw=1.5, dash="2.5,2")
        x += 13 + 6

    def vtick():
        nonlocal x
        g.rect(x, y - 6.5, 2, 13, fill=C_DEP)
        x += 2 + 6

    chip_box(tint("labs", 16), stripe=tint("labs", 50)); label("Labs (actual)", 0)
    chip_box(tint("prod", 46)); label("Prod (actual)", 0)
    chip_box(tint("prod", 9), border=tint("prod", 40), dash="2.5,2"); label("Planned (ghosted)", 0)
    dot(fill=INK); label("Delivered + level", 0)
    dot(ring=C_PLAN); label("Planned milestone (target / B / C)", 0)
    vtick(); label("Deprecation", 0)
    # empty pill swatch (matches reference); the text lives in the label
    g.rect(x, y - 6, 18, 12, fill="#ffffff", rx=3, stroke="#d8d2c9", sw=1.0)
    x += 18 + 6
    label("+AD / +JW = network added", 0)

    g.text(CONTENT_LEFT, footnote_y,
           "Filled marker = delivered (actual) · dashed ring = planned · "
           "the letter is the current approval level.",
           family=PLEX, size=10, weight=500, fill="#b0aaa1", spacing=0.1)


# ==========================================================================
# Fonts
# ==========================================================================
def ensure_fonts(font_dir: Path) -> None:
    font_dir.mkdir(parents=True, exist_ok=True)
    import urllib.request
    for fn, url in FONT_URLS.items():
        p = font_dir / fn
        if p.exists() and p.stat().st_size > 1000:
            continue
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                p.write_bytes(r.read())
        except Exception as e:  # noqa: BLE001
            print(f"warning: could not download {fn}: {e}", file=sys.stderr)


# ==========================================================================
# Document assembly + output
# ==========================================================================
def render_svg(models: list[Model], lay: Layout) -> str:
    inner, total_h = build_chart(models, lay)
    defs = [
        '<filter id="cardshadow" x="-5%" y="-5%" width="110%" height="115%">'
        '<feDropShadow dx="0" dy="1" stdDeviation="1.5" '
        'flood-color="#000000" flood-opacity="0.09"/></filter>',
        '<filter id="markershadow" x="-40%" y="-40%" width="180%" height="180%">'
        '<feDropShadow dx="0" dy="1" stdDeviation="0.8" '
        'flood-color="#000000" flood-opacity="0.18"/></filter>',
    ]
    head = (
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'width="{PAGE_W}" height="{total_h:.0f}" '
        f'viewBox="0 0 {PAGE_W} {total_h:.0f}">'
    )
    return f"{head}\n<defs>\n" + "\n".join(defs) + "\n</defs>\n" + inner + "\n</svg>\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", default="models.csv", type=Path)
    ap.add_argument("--out", default="out.png", type=Path,
                    help="PNG output path; SVG written alongside with .svg suffix")
    ap.add_argument("--today", default="6.93",
                    help="Today marker: a YYYY-MM-DD date or a raw month-index float "
                         "(default 6.93 reproduces the reference)")
    ap.add_argument("--start", default="2025-12",
                    help="First month of the axis, YYYY-MM (default 2025-12)")
    ap.add_argument("--months", type=int, default=19,
                    help="Number of month columns (default 19)")
    ap.add_argument("--title", default="AI Model Delivery Roadmap")
    ap.add_argument("--subtitle", default=None,
                    help="Override the mono subtitle line")
    ap.add_argument("--card-title", default="Model roadmap")
    ap.add_argument("--png-width", type=int, default=None,
                    help="Force PNG pixel width (default: natural page width * scale)")
    ap.add_argument("--scale", type=float, default=2.0,
                    help="PNG device scale factor when --png-width is unset (default 2)")
    ap.add_argument("--no-approvals", action="store_true")
    ap.add_argument("--no-networks", action="store_true")
    ap.add_argument("--no-future-shade", action="store_true")
    ap.add_argument("--font-dir", type=Path, default=Path(__file__).parent / ".fonts",
                    help="Directory holding (or to cache) the TTF fonts")
    args = ap.parse_args()

    start_year, start_month = (int(x) for x in args.start.split("-"))
    end_idx = args.months - 0.6

    # today -> month index (float)
    t = args.today.strip()
    if "-" in t:
        y, mo, *rest = t.split("-")
        day = int(rest[0]) if rest else 15
        from calendar import monthrange
        dim = monthrange(int(y), int(mo))[1]
        today = (int(y) - start_year) * 12 + (int(mo) - start_month) + (day - 0.5) / dim
    else:
        today = float(t)

    subtitle = args.subtitle
    if subtitle is None:
        subtitle = ("PLANNING VIEW · DEC 2025 → JUN 2027 · "
                    "SOLID = ACTUAL · GHOSTED = PLANNED")

    lay = Layout(
        today=today, months=args.months, end_idx=end_idx,
        start_year=start_year, start_month=start_month,
        show_approvals=not args.no_approvals,
        show_networks=not args.no_networks,
        shade_future=not args.no_future_shade,
        title=args.title, subtitle=subtitle, card_title=args.card_title,
    )

    models = load_models(args.csv, start_year, start_month, end_idx)
    if not models:
        print(f"error: no models found in {args.csv}", file=sys.stderr)
        return 1

    global FONT_DIR
    FONT_DIR = args.font_dir
    ensure_fonts(args.font_dir)

    svg_text = render_svg(models, lay)

    if args.out.parent and not args.out.parent.exists():
        args.out.parent.mkdir(parents=True, exist_ok=True)
    svg_path = args.out.with_suffix(".svg")
    svg_path.write_text(svg_text)
    print(f"wrote {svg_path}")

    import cairosvg
    kwargs = {}
    if args.png_width:
        kwargs["output_width"] = args.png_width
    else:
        kwargs["scale"] = args.scale
    cairosvg.svg2png(bytestring=svg_text.encode(), write_to=str(args.out), **kwargs)
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
