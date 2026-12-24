"""Computes WCAG contrast ratios for the theme tokens in style.css and prints a markdown table.
Exits 1 if any pair is below its target (4.5 for text, 3 for borders and focus rings)."""
import re, sys
from pathlib import Path

css = Path(__file__).with_name("style.css").read_text()
blocks = {}
for name in ("concierge", "command"):
    m = re.search(rf"/\* THEME {name}.*?\*/(.*?)/\* END THEME \*/", css, re.S)
    blocks[name] = dict(re.findall(r"--([a-z-]+):light-dark\((#[0-9a-f]{6}),(#[0-9a-f]{6})\)", m.group(1)) and
                        {k: (a, b) for k, a, b in re.findall(r"--([a-z-]+):light-dark\((#[0-9a-f]{6}),(#[0-9a-f]{6})\)", m.group(1))})

def lum(h):
    c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [x / 12.92 if x <= .03928 else ((x + .055) / 1.055) ** 2.4 for x in c]
    return .2126 * c[0] + .7152 * c[1] + .0722 * c[2]

def ratio(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + .05) / (lb + .05)

PAIRS = [  # fg, bg, minimum, what
    ("text", "bg", 4.5, "body text on page"), ("text", "surface", 4.5, "text on cards"), ("text", "side", 4.5, "text on sidebar"),
    ("text", "code", 4.5, "text on code and hover"), ("muted", "bg", 4.5, "secondary text on page"),
    ("muted", "surface", 4.5, "secondary text on cards"), ("muted", "side", 4.5, "secondary text on sidebar"),
    ("muted", "code", 4.5, "secondary text on code"), ("accent", "bg", 4.5, "links on page"), ("accent", "side", 4.5, "links on sidebar"),
    ("accent", "code", 4.5, "links on code"), ("on-accent", "accent", 4.5, "text on primary button"), ("bg", "warn", 4.5, "count badge text"),
    ("ok", "surface", 4.5, "OK chip"), ("warn", "surface", 4.5, "waiting chip"), ("danger", "surface", 4.5, "Refuse and danger"),
    ("danger", "bg", 4.5, "Refuse on sheet"), ("warn", "side", 4.5, "waiting group title"),
    ("strong", "bg", 3.0, "control border on page"), ("strong", "surface", 3.0, "control border on cards"), ("accent", "bg", 3.0, "focus ring"),
]
bad = 0
print("| Theme | Mode | Pair | Ratio | Needs | Result |\n|---|---|---|---|---|---|")
for theme, tok in blocks.items():
    for i, mode in enumerate(("light", "dark")):
        for fg, bg, need, what in PAIRS:
            r = ratio(tok[fg][i], tok[bg][i])
            ok = r >= need
            bad += not ok
            print(f"| {theme} | {mode} | {what} (`{fg}` on `{bg}`) | {r:.1f} | {need} | {'pass' if ok else 'FAIL'} |")
sys.exit(1 if bad else 0)
