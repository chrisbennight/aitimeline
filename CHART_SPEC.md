# AI Model Delivery Roadmap — Chart Specification

A build spec for recreating the "AI Model Delivery Roadmap" Gantt chart from `models.csv`.
Pair this document with `chart-reference.png` (a rendered screenshot of the target output).
The chart can be rebuilt in any medium (SVG, Canvas, matplotlib, D3, PowerPoint, etc.) — this
describes the visual language and the rules that map CSV data to marks, not any specific framework.

---

## 1. Purpose

A single-glance planning timeline for program/delivery managers. Each row is one AI model.
The horizontal axis is time. The chart shows, per model: when it was/will be delivered, its
lifecycle (Labs → Prod → deprecation), its approval level (A/B/C) and upcoming approval
milestones, and which networks (AD / JW) it is available on and when each came online.

The central design idea is **actual vs. planned**, expressed purely by date relative to *today*:
anything **before today is solid** (it happened); anything **after today is ghosted / dashed**
(it is planned). There is deliberately **no separate status column** — status is derived from dates.

---

## 2. Time axis

- **Span:** 19 months, Dec 2025 → Jun 2027 inclusive. (In the reference: "back ~6 months,
  forward ~12" from a *today* of late June 2026.)
- **Unit:** one month = one column slot of fixed width. In the reference, month width `MW = 48px`,
  and a marker for month index `i` is centered at `x = i * MW + 24` (i.e. mid-month).
- **Month indexing:** index 0 = Dec '25, 1 = Jan '26, … 6 = Jun '26, … 12 = Dec '26, … 18 = Jun '27.
  Convert any `YYYY-MM` to an index = `(year-2025)*12 + (month-12)` … simplest: months since Dec 2025.
- **Today line:** a thin vertical line at the current date (reference uses month index ≈ 6.93,
  i.e. ~end of Jun '26), colored terracotta/red, ~45–50% opacity, labeled "TODAY" at the top.
- **Gridlines & labels (top, two tiers):**
  - **Quarter labels** (upper, larger, mono font, light gray): `Q4 '25, Q1 '26, Q2 '26, Q3 '26,
    Q4 '26, Q1 '27, Q2 '27`. Quarter boundaries get a faint vertical divider; alternating quarter
    bands get a barely-there warm-gray fill (`oklch(0.975 0.004 95)`) for visual rhythm.
  - **Month labels** (lower, tiny, very light): `Dec Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov
    Dec Jan Feb Mar Apr May Jun`, centered under each month slot.
- **Planning-horizon shade:** everything to the right of the today line is overlaid with a faint
  cool-gray wash (`oklch(0.93 0.006 250 / .45)`) to reinforce "this part is the future."

---

## 3. Layout

- **Left label gutter:** fixed width (~196px). Per row, two lines:
  - Line 1: a small status dot (color = current lifecycle status, see §6) + the **model name**
    (bold, ~13px).
  - Line 2: the **model_type** ("Self-hosted" / "Cloud") in tiny gray mono.
- **Plot area:** to the right of the gutter, fixed width (reference 912px for 19 months).
- **Row height:** ~50px. Rows stack vertically, one per model, in CSV order.
- **Card:** the whole chart sits on a white card with a soft shadow; outer page background is a
  warm light gray (`#f4f2ee`).

---

## 4. Per-row marks (the core encoding)

Within each row, all marks are positioned by month index → x. Vertically:
the **lifecycle bar + milestone markers sit on the row's centerline (~46%)**, and **network
badges sit below them (~78% of row height)**.

### 4a. Lifecycle bar
A rounded bar (~9px tall) spanning the model's life, drawn as one or two phase segments:
- **Labs segment:** from `labs_start` to (`prod_start` if it graduates, else `deprecation_date`,
  else chart end). Rendered as an **amber/ochre hatched bar** (45° diagonal stripes).
- **Prod segment:** from `prod_start` to (`deprecation_date` if set, else chart end). Rendered as
  a **solid green bar**.
- A model may have only one of these (Prod-only, or Labs-only that never graduates).

**Actual vs planned split:** every segment is clipped at the today line. The portion left of today
uses the **solid/strong** fill; the portion right of today uses a **ghosted** fill (much lower
opacity/tint) **with a dashed outline**. A single segment straddling today is drawn as two pieces.

Colors:
- Labs actual: amber base `oklch(0.72 0.12 72)` at ~16% over white, stripes at ~50%.
- Labs planned: same hue ~8% fill, ~24% stripes, dashed amber border.
- Prod actual: green `oklch(0.6 0.1 150)` at ~46% over white.
- Prod planned: green ~9% fill, dashed green border.

### 4b. Lifecycle transition caption
Where the status changes (Labs→Prod), draw a small caption just **above** the bar at the
transition month: `→ prod` (or `→ labs`), in the destination status color, tiny mono.

### 4c. Delivery marker (the primary milestone)
A **circle (~21px)** at the model's **delivery month** = the earliest of `labs_start` / `prod_start`.
The **letter inside is the current `approval_level`** (A/B/C).
- If delivery month ≤ today → **filled** circle (color = the status it launched into: amber if it
  started in Labs, green if straight to Prod), white letter, subtle drop shadow. ("Delivered/actual")
- If delivery month > today → **hollow white circle with a dashed blue-gray ring**
  (`oklch(0.62 0.02 255)`), colored letter. ("Planned")

### 4d. Approval milestones (B / C targets)
From `approval_b_target` / `approval_c_target` (blank if the model is already at/above that level):
- A **dotted horizontal connector** runs from the delivery marker to the last approval target.
- Each target is a **smaller circle (~17px)** at its month with the letter B or C.
  - ≤ today → filled gray (`#6f6a62`), white letter.
  - > today → hollow white, dashed blue-gray ring, colored letter (same "planned" style as 4c).

### 4e. Deprecation
If `deprecation_date` is set: a short **dashed vertical tick** in terracotta
(`oklch(0.6 0.13 35)`) at that month, with a tiny `deprecate` caption above it.

### 4f. Network badges
From `ad_available` / `jw_available` (blank = never on that network). Group networks by the month
they activate, and at each such month draw a small **pill below the bar**:
- If the activation month **equals the delivery month** (available at launch), the pill reads the
  bare network name(s): e.g. `AD JW`, `JW`, `AD`.
- If the network comes online **later** than launch, the pill is prefixed with `+`: e.g. `+AD`,
  `+JW` — meaning "this network was added here."
- Pills before/at today: solid white fill, gray text/border. Pills after today: dashed border,
  lighter gray text ("planned access").

---

## 5. Legend (below the plot)

A horizontal wrap of swatch + label pairs:
- Amber hatched chip — "Labs (actual)"
- Green chip — "Prod (actual)"
- Faint dashed chip — "Planned (ghosted)"
- Filled gray dot — "Delivered + level"
- Dashed blue-gray ring — "Planned milestone (target / B / C)"
- Terracotta vertical tick — "Deprecation"
- Bordered pill `+AD / +JW` — "network added"

Plus a footnote line: *"Filled marker = delivered (actual) · dashed ring = planned · the letter is
the current approval level."*

---

## 6. Derived "current status" (for the left status dot)

Computed, not stored:
- If delivery month **> today** → **Planned** (gray-blue dot `oklch(0.62 0.02 255)`).
- Else find the phase segment containing today: **Labs** → amber dot; **Prod** → green dot.
- If today is past the last phase, use the last phase's status.

---

## 7. Typography & palette

- **Fonts:** "Hanken Grotesk" for names/labels (400–800); "IBM Plex Mono" for dates, axis ticks,
  network pills, captions (small, slightly tracked-out, often uppercase).
- **Core palette:**
  - Ink / text: `#1c1b1a`, secondary `#6f6a62`, faint `#a59f96`.
  - Prod green: `oklch(0.6 0.1 150)`
  - Labs amber: `oklch(0.72 0.12 72)`
  - Planned blue-gray: `oklch(0.62 0.02 255)`
  - Deprecation terracotta: `oklch(0.6 0.13 35)`
  - Page bg `#f4f2ee`, card `#fff`, quarter band `oklch(0.975 0.004 95)`, future wash
    `oklch(0.93 0.006 250 / .45)`.
- Tone: calm, operational, minimal. No heavy gridlines, no saturated blocks — restraint is the point.

---

## 8. CSV schema (`models.csv`)

One row per model. Dates are `YYYY-MM` (month granularity). **Blank = not applicable / none.**

| Column | Type | Meaning |
|---|---|---|
| `model` | string | Display name (row label). |
| `model_type` | `Self-hosted` \| `Cloud` | Sub-label under the name. |
| `classification` | `Mission` \| `Commercial` | Mission- vs commercial-enabled. (Not drawn in this view; available for tooltips/variants.) |
| `approval_level` | `A` \| `B` \| `C` | Current level achieved — the letter shown inside the delivery marker. |
| `approval_b_target` | `YYYY-MM` \| blank | Planned date to reach level B. Blank if already ≥ B. → dashed "B" milestone. |
| `approval_c_target` | `YYYY-MM` \| blank | Planned date to reach level C. Blank if already = C. → dashed "C" milestone. |
| `labs_start` | `YYYY-MM` \| blank | Enters Labs. Blank if it launches straight to Prod. |
| `prod_start` | `YYYY-MM` \| blank | Promoted to / launches in Prod. Blank if it never graduates. |
| `deprecation_date` | `YYYY-MM` \| blank | End of life. Blank if none set. |
| `ad_available` | `YYYY-MM` \| blank | Month available on AD network. Blank = never on AD. |
| `jw_available` | `YYYY-MM` \| blank | Month available on JW network. Blank = never on JW. |

### Derivation rules (CSV → marks)
1. **delivery_month** = min(`labs_start`, `prod_start`) (ignoring blanks).
2. **actual vs planned** for *any* mark = (its month ≤ today) ? actual/solid : planned/ghosted-dashed.
   `today` is a parameter supplied at render time (reference uses late Jun 2026).
3. **Lifecycle bar** = Labs segment (`labs_start` → `prod_start` ?? `deprecation_date` ?? chart_end)
   + Prod segment (`prod_start` → `deprecation_date` ?? chart_end). Clip each at today for the
   solid/ghost split. Emit a `→ prod` caption at `prod_start` when both phases exist.
4. **Network pill** at month M lists every network whose available-date = M; prefix `+` if
   M > delivery_month, otherwise show the bare name(s).
5. Models that are entirely in the future have *every* mark in the planned style — by design there
   is no visual distinction between "target delivery" and "B/C approval target" beyond the letter.

### Worked examples (from the shipped data; today ≈ Jun 2026)
- **Atlas-7** — Labs Feb '26 → Prod May '26 (solid green from May), deprecates Apr '27 (dashed
  tick). Level C marker filled at Feb. Launched on JW (`JW` pill at Feb), added AD Mar (`+AD` pill).
- **Sable** — Labs Mar '26 → deprecates Jun '26; never graduated (Labs-only bar, deprecate tick).
  On AD+JW at launch.
- **Orion-LM** — Labs Apr '26 → Prod Jul '26 (Prod portion is *future* → ghosted green). Level A
  now, dashed B (Aug) and C (Dec) milestones with a dotted connector. AD at launch, `+JW` Sep '26.
- **Vesta-3 / Meridian-2 / Lumen-X** — delivery is after today, so the whole row renders in the
  planned (ghosted/dashed) language.
