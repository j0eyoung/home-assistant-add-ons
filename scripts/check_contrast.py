"""Checks text contrast (WCAG AA, 4.5:1) for the design-system colour tokens, in light and dark.

    python scripts/check_contrast.py                                  the shared defaults in design/ds.css
    python scripts/check_contrast.py house_projects/static/app.css    an add-on's theme on top of the defaults
    python scripts/check_contrast.py <css> --pair --hp-tape-ink,--hp-tape   an extra pair to check

Checked pairs: the text colours on the page and card backgrounds, every --X on --X-soft (chips and banners) and
every --on-X on --X (text on filled buttons and chips). Only #rrggbb values are read.
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
TOKEN = re.compile(r"(--[\w-]+)\s*:\s*(#[0-9a-fA-F]{6})\b")
TEXT_ON = [("--ds-ink", "--ds-bg"), ("--ds-ink", "--ds-surface"), ("--ds-ink-2", "--ds-bg"), ("--ds-ink-2", "--ds-surface"),
           ("--ds-ink-3", "--ds-surface"), ("--ds-ink-2", "--ds-surface-2"), ("--ds-accent-ink", "--ds-surface"),
           ("--ds-accent-ink", "--ds-bg"), ("--ds-ok", "--ds-surface"), ("--ds-warn", "--ds-surface"),
           ("--ds-bad", "--ds-surface")]


def blocks(css):
    """{"light": {token: hex}, "dark": {token: hex}} from the :root / [data-theme] blocks."""
    out = {"light": {}, "dark": {}}
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
        sel, body = m.group(1), m.group(2)
        theme = "dark" if 'data-theme="dark"' in sel or ':not([data-theme="light"])' in sel else \
                "light" if (":root" in sel or 'data-theme="light"' in sel) else None
        if theme:
            out[theme].update(dict(TOKEN.findall(body)))
    return out


def lum(hex_):
    r, g, b = (int(hex_[i:i + 2], 16) / 255 for i in (1, 3, 5))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def ratio(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def main(argv):
    extra, files = [], []
    it = iter(argv)
    for a in it:
        if a == "--pair":
            extra.append(tuple(next(it).split(",")))
        else:
            files.append(a)
    base = blocks((ROOT / "design" / "ds.css").read_text(encoding="utf-8"))
    for f in files:
        over = blocks(pathlib.Path(f).read_text(encoding="utf-8"))
        for t in base:
            base[t].update(over[t])
    failed = 0
    for theme, toks in base.items():
        if theme == "dark":
            toks = {**base["light"], **toks}
        pairs = list(TEXT_ON) + extra
        pairs += [(t[:-5], t) for t in toks if t.endswith("-soft") and t[:-5] in toks]
        pairs += [(t, "--" + t[5:]) for t in toks if t.startswith("--on-") or t.startswith("--ds-on-")]
        pairs = [(fg.replace("--on-ds-", "--ds-on-"), bg) for fg, bg in pairs]
        pairs += [(t, "--ds-" + t[len("--ds-on-"):]) for t in toks if t.startswith("--ds-on-")]
        seen = set()
        for fg, bg in pairs:
            if (fg, bg) in seen or fg not in toks or bg not in toks:
                continue
            seen.add((fg, bg))
            r = ratio(toks[fg], toks[bg])
            if r < 4.5:
                failed += 1
                print(f"FAIL  {theme:5} {fg} {toks[fg]} on {bg} {toks[bg]}: {r:.2f}:1")
        print(f"{theme}: checked {len(seen)} pairs")
    print("All pairs meet 4.5:1." if not failed else f"{failed} pairs below 4.5:1.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
