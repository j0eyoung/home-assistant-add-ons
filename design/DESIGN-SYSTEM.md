# Add-on design system

One set of basics for every add-on page, so a release doesn't re-decide spacing, type sizes, tap targets, dark
mode, sheets or toasts. Each add-on keeps its own look: it sets the colour and font tokens in its own `app.css`
and the shared components follow. Meal Planner's "Recipe card", Budget's look and the rest stay theirs.

| File | What it is |
|---|---|
| `design/ds.css` | Tokens (spacing, type scale, radius, hit areas, motion, light and dark colours) and the components. |
| `design/ds.js` | `window.DS`: safe element building, the ingress API call, toasts with Undo, sheets, confirm, the tab bar, money and date formatting. Plain script, no build step. |
| `design/style.html` | The living style page: every token and component, light or dark, in the shared defaults or the theme of an add-on that uses it (House Projects today). Serve the repo root (`python -m http.server`) and open `/design/style.html`. |
| `design/adopters.json` | Which add-ons use it and where their copy lives. |
| `scripts/sync_design.py` | Copies `ds.css` and `ds.js` into an add-on; `--check` reports copies that were edited by hand. |
| `scripts/check_contrast.py` | Checks every text/background token pair is at least 4.5:1, in light and dark, for the defaults or an add-on's theme. |

Version: the header of `ds.css` and `ds.js` (`Add-on design system 1.0.0`). Patch: fixes that don't change how a page
looks. Minor: new tokens or components. Major: a renamed or removed token or class (adopters must change).

## How the shared files reach each add-on's Docker build

Home Assistant and `.github/workflows/build.yml` both build an add-on with its own folder as the Docker build context,
so a Dockerfile can only `COPY` files inside that folder. The shared files are therefore **copied into each add-on**
(`<addon>/static/ds/ds.css`, `ds.js`) by `scripts/sync_design.py` and committed with the add-on. The add-on's
existing `COPY . .` brings them in; nothing else changes in the Dockerfile.

Why a copy and not the repo root as the build context (or a buildx named context): the image for a given add-on
version then always contains the design system it was tested with. A change to `design/` reaches an add-on only when
that add-on is synced, bumped and released with its own changelog line, so one design tweak can't silently change
another add-on's pages under unchanged version numbers. It also keeps every add-on buildable on its own by Home
Assistant. The repo has nine add-ons today: eight with pages (House Projects, which uses the design system, and the
seven under "Still to adopt" below) and IB Gateway, which has no pages.

The `design-check` job in `build.yml` runs `sync_design.py --check` on every push. It fails only when a copy was
edited by hand (same version as `design/`, different content) or is missing; a copy on an older version is listed as
"behind" and is fine until that add-on's next release. It does not block the image builds.

## Rules

**Put `class="ds"` on `<body>`** and load `static/ds/ds.css` before the add-on's `app.css`, `static/ds/ds.js` before
its scripts. Base styles only apply inside `.ds`, so an add-on can adopt it one page at a time.

**Cascade layers.** Everything in `ds.css` sits in `@layer ds.*`, so any rule in an add-on's own `app.css` wins
without `!important` or specificity tricks.

**Tokens, not values.** Components only read tokens. An add-on themes itself by setting, in `app.css`:

- colours: `--ds-bg`, `--ds-surface`, `--ds-surface-2`, `--ds-line`, `--ds-line-strong`, `--ds-ink`, `--ds-ink-2`,
  `--ds-ink-3`, `--ds-accent`, `--ds-on-accent`, `--ds-accent-ink`, `--ds-accent-soft`, `--ds-ok(-soft)`,
  `--ds-warn(-soft)`, `--ds-bad(-soft)`, `--ds-on-bad`, `--ds-focus`, `--ds-backdrop`, `--ds-shadow-1/2`;
- fonts: `--ds-font-sans`, `--ds-font-display`, `--ds-font-mono`.

Set them in three places, as `house_projects/static/app.css` does: `:root, [data-theme="light"]`,
`[data-theme="dark"]`, and `@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) }`. Pages follow the
phone's light or dark setting; `data-theme` forces one (the style page uses it). Then run
`python scripts/check_contrast.py <addon>/static/app.css`.

**Fixed scales** (don't add in-between values):

| | Tokens |
|---|---|
| Spacing | `--ds-space-1` 4 px, `-2` 8, `-3` 12, `-4` 16, `-5` 20, `-6` 24, `-8` 32, `-10` 40 |
| Type | `--ds-text-xs` 13 px (the floor for anything read), `-s` 14, `-m` 16 (body, and every input so phones don't zoom), `-l` 18, `-xl` 22, `-2xl` 28 |
| Radius | `--ds-radius-s` 8 px, `-m` 12, `-l` 16, `-pill` |
| Hit areas | `--ds-tap` 44 px for anything tapped; `--ds-tap-s` 36 px drawn size for small buttons, which still catch a 44 px tap |
| Motion | `--ds-dur-fast` 120 ms, `--ds-dur` 200 ms, `--ds-dur-slow` 320 ms, `--ds-ease`; all motion is cut to nothing under "reduce motion" |

**Text is never cut off.** No ellipsis, no clipping, no fixed column widths. Names wrap (`overflow-wrap:
break-word` is on by default). Short values, amounts and codes stay on one line with `.ds-num` or `.ds-nowrap`.
A row of options that doesn't fit scrolls sideways (`.ds-segmented`) instead of squeezing its labels.

**Every page works at 375 px and on a desktop.** The tab bar sits at the bottom of a phone and becomes a row under the
header from 900 px; sheets are bottom sheets on a phone and dialogs from 640 px; content is one 720 px column.

**Relative URLs only.** Ingress serves each add-on under its own path, so `DS.api("api/rooms")`, never `/api/rooms`.

**Strings are text.** `DS.h()` turns strings into text nodes, never HTML, so data from the server is always safe to
render. Don't build HTML with `innerHTML` from data.

## Components

| Component | Classes / helper |
|---|---|
| App header | `.ds-header` > `.ds-header__in` > `.ds-header__title` (+ `.ds-header__sub`), icon buttons either side |
| Page and sections | `.ds-page`, `.ds-section`, `.ds-section__head`, `.ds-section__title`, `.ds-section__meta` |
| Buttons | `.ds-btn` + `--primary`, `--quiet`, `--danger`, `--small`, `--block`, `--icon`; `aria-busy="true"` shows a spinner; `.ds-actions` (`--end`, `--stretch`) lays them out |
| Tabs | `<nav>` + `DS.tabbar(nav, tabs, current, onSelect)` (bottom bar on a phone, top row on desktop, arrow keys, counts); `.ds-segmented` + `.ds-segmented__opt` for filters inside a page |
| Sheets | `DS.sheet({title, body, foot, onClose})` returns `{el, body, close}`; `DS.confirm({title, text, ok, danger})` resolves true/false |
| Lists | `.ds-list` (a card of rows), `.ds-list__head`, `.ds-row` (`button.ds-row` for tappable rows) with `.ds-row__main`, `.ds-row__title`, `.ds-row__meta`, `.ds-row__end`; `.ds-row--done` |
| Forms | `.ds-field` > `.ds-field__label` + `.ds-input` / `.ds-select` / `.ds-textarea` + `.ds-field__hint` / `.ds-field__error`; `aria-invalid="true"`; `.ds-field-row` puts fields side by side and stacks them on a narrow phone; `.ds-check` > `input` + `.ds-check__box` is a big checkbox |
| Toasts | `DS.toast(message, {action: "Undo", onAction, kind: "bad"})`; above the tab bar, at most three, an Undo stays 7 s |
| Empty states | `.ds-empty` > `.ds-empty__art` (an icon) + `.ds-empty__title` + `.ds-empty__text` + `.ds-actions` |
| Also | `.ds-card` (`--link`), `.ds-chip` (`--accent`, `--ok`, `--warn`, `--bad`, `--solid`), `.ds-count`, `.ds-banner` (`--warn`, `--bad`, `--ok`), `.ds-stats` / `.ds-stat`, `.ds-meter` (`--ok`, `--warn`, `--bad`), `.ds-kv`, `.ds-table`, `.ds-ic` icons via `DS.icon(name or path)` |
| Helpers | `DS.api(path, {method, body})` (throws `Error` with the server's message, `.status`, or `.offline`), `DS.money(n, {whole})`, `DS.date(iso)`, `DS.today()`, `DS.debounce(fn, ms)`, `DS.esc(s)` |

## Adopting it in an add-on

1. Add the add-on to `design/adopters.json` (`"<addon>": "static/ds"`; for a Vite add-on, a folder Vite serves or
   bundles, e.g. `web/public/ds`) and run `python scripts/sync_design.py <addon>`.
2. In `index.html`: `<body class="ds">`, link `static/ds/ds.css?v=__V__` before `app.css` and
   `static/ds/ds.js?v=__V__` before the add-on's scripts.
3. In `app.css`: move the add-on's colours into the `--ds-*` tokens (light, dark and the media query), delete the
   rules the shared components now cover, keep what is particular to the add-on.
4. Swap hand-made dialogs, toasts, buttons and form fields for the shared ones, one view at a time.
5. Check at 375 px and on a desktop, light and dark; run `scripts/check_contrast.py <addon>/static/app.css`.
6. Bump the add-on's version with a changelog line.

House Projects is the reference: it was built on the design system from the start, so its `app.css` shows exactly
what an add-on adds on top (its theme tokens and the few components particular to it), and its pages use the shared
header, tab bar, sheets, lists, forms, toasts and empty states.

### Still to adopt (not done, to keep each change reviewable)

`design/adopters.json` lists one add-on today, House Projects. These seven have pages but don't use the design
system yet; each goes into `adopters.json` when it adopts it (step 1 above).

| Add-on | Front end | Steps particular to it |
|---|---|---|
| Daily Briefing | `static/`, TV page | Tokens only (type scale and colours); it's a TV dashboard, so no tab bar, sheets or 44 px rules to apply. |
| Meal Planner | `static/`, 38 KB CSS, plain scripts | Keep "Recipe card": map `--paper`→`--ds-bg`, `--card`→`--ds-surface`, `--ink`→`--ds-ink`, `--tomato`→`--ds-accent`, `--herb`→`--ds-ok`, `--serif`→`--ds-font-display`, `--r`/`--tap` to the shared radius and tap tokens. Its sheet, toast and timers move to `DS.sheet` / `DS.toast` after the 0.3.x phone checks. |
| Workout Tracker | `static/`, 36 KB CSS | Keep the "home program" letterhead; tokens first, then its tab bar onto `DS.tabbar`. |
| Ski Assistant | `static/`, 27 KB CSS | Keep the guide-sign look; tokens first, components later. |
| Trading Terminal | `app/web/static/` | Desktop-first; adopt tokens and forms only. |
| Budget | Vite + TypeScript (`web/src/styles.css`, 36 KB) | Sync to `web/src/ds/` and `import "./ds/ds.css"` in the entry so Vite bundles it; `ds.js` can be imported for its helpers or skipped in favour of the existing TS ones. |
| Claude Chat | Vite + TypeScript (`web/src/styles.css`, 29 KB) | Same as Budget. |
