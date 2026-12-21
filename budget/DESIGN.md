---
name: Budget
description: A calm household budget in rounded cards, phone first, with one green accent for progress and a light, dark or automatic look.
colors:
  ground: "#f3f5f2"
  surface: "#ffffff"
  surface-2: "#f5f7f5"
  ink: "#16201b"
  ink-2: "#44524a"
  ink-3: "#5b6a62"
  rule: "#e2e8e4"
  rule-strong: "#c3cec7"
  track: "#e3eae5"
  accent: "#1f7a52"
  accent-tint: "#e3f1e9"
  info-blue: "#2f63b5"
  warn-bg: "#fdf0df"
  warn-ink: "#8a4300"
  bad: "#b3261e"
  bad-bg: "#fbe9e7"
  dark-ground: "#0f1512"
  dark-surface: "#19221d"
  dark-surface-2: "#1f2a24"
  dark-ink: "#e8efea"
  dark-ink-3: "#93a29a"
  dark-rule: "#26332c"
  dark-track: "#2a3730"
  dark-accent: "#4fbf88"
  dark-accent-text: "#6fd3a1"
  dark-bad: "#ff8a80"
typography:
  font: "system-ui, -apple-system, Segoe UI, Roboto, Helvetica Neue, sans-serif"
  hero: "40px / 700 (36px on phones)"
  title: "24px / 700 page title in the top bar"
  card-title: "18px / 650; small-card labels 15px / 600 in ink-3"
  body: "16px / 1.45"
  meta: "13-14px in ink-3"
radius:
  card: "16px"
  control: "10px"
---

# Design System: Budget

## Overview

Budget is checked on a phone, in the Home Assistant app, a few times a week: how much is left this month, what's safe to spend this week, what needs a look. The design is **calm cards**: a soft ground, rounded cards with one hairline border and no shadow, big plain numbers, and thin progress bars. One green accent carries progress and primary actions. Red means over budget or an error, amber means something needs attention, and nothing else is colored. (Before 0.10.0 the app used a "Guide Sign" look with a green shell and Overpass; that is gone.)

Every color is a CSS custom property in `web/src/styles.css`. Light is the default. Dark follows the device (`prefers-color-scheme`) unless the user picks Light or Dark under **More › Appearance**, which sets `html[data-theme]` and is kept per device in `localStorage` (`pref` key `theme`). New colors must be added to all three blocks: `:root`, the `prefers-color-scheme: dark` block and `:root[data-theme='dark']`.

## Colors

- **Accent green** (`--sign`): progress bar fills, the active nav item, primary buttons, safe-to-spend figures. In dark it lightens to stay readable.
- **Bad red** (`--bad`, `--bad-bg`): over budget (figure and bar), errors. Never decoration.
- **Amber** (`--warn-bg`, `--orange-ink`): Needs attention, low checking, cautions. Soft tint backgrounds, never a loud fill.
- **Blue** (`--blue-text`): links and charts' second series only.
- **Neutrals**: `--ink` for figures and names, `--ink-3` for labels and meta lines, `--rule` hairlines, `--track` for empty bar tracks.

The old token names (`--sign`, `--sign-tint`, `--orange-ink`) are kept so existing classes keep working; `--sign` now just means "accent".

## Typography

System fonts, no web font requests. Numbers use tabular figures. The month's "left to spend" is the one hero number (40px). Small cards put their figure at 24-30px under a 15px muted label. Headings are sentence case; no uppercase labels.

## Layout

- **Phones (under 900px)**: sticky top bar with the page title (and the month picker on Home, Activity and Budget), content in cards with 12px gutters, and a fixed bottom tab bar: Home, Activity, Budget, Plan, More. More lists Recurring, Debt, Year, Accounts and Ask, plus Appearance. Pages under More show a "‹ More" back button. Leave room under the content for the tab bar (`--nav-h`) and the safe-area inset.
- **Computers (900px and up)**: a left sidebar lists every page, with Appearance at its foot; no bottom bar.
- **Home**: the month card (what's left, pace bar with today's marker), then safe to spend, until payday and "to check" cards, then categories and the plan. From 1100px the small cards sit in a right-hand column.
- **Budget**: totals card, then one row per category (name, what's left, bar, figures). Tapping a row opens its target, rollover and Show on Home settings in place.
- Phones (640px and under) still restack the Transactions, Debt, Recurring, Plan goals and month-by-month tables. Check every screen at 375px in light and dark.

## Components

- **Cards**: `section`, 16px radius, 1px `--rule` border, no shadow.
- **Progress bars**: `.bar` / `.pace-rule`, 8px tall, `--track` behind an accent (or red when over) fill. The pace marker is a 2px `--ink-3` tick.
- **Segmented controls**: a `--track` pill with the active choice as a raised surface chip.
- **Buttons**: outlined on the surface by default; `.primary` filled accent; `.mini` for row actions; `.link` for inline text actions.
- **Notices**: `.notice.warn` amber tint; `.error` red tint; plain `.notice` is a card.
- **Bulk bar and toasts**: ink background on ground text, sitting above the bottom tab bar on phones.
- **Icons**: only from `web/src/Icon.tsx` (24px stroke icons), never text glyphs.

## Do's and Don'ts

Do:
- Keep one hero number per screen and let the rest be quiet.
- Use red only for over and errors, amber only for attention.
- Put confirmations in an inline panel, never `window.confirm`.
- Let text wrap; never truncate with an ellipsis or fix column widths.

Don't:
- Add shadows, gradients or a second accent color.
- Use uppercase labels or letter-spaced headings.
- Hard-code a color in a component; add a token in all three theme blocks.
