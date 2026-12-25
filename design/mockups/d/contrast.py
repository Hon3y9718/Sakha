"""Checks the theme tokens in style.css: every theme defines every token, and every colour pair
meets WCAG AA (4.5 for text, 3 for control borders and focus rings). Prints a markdown table and
exits 1 on any missing token or failing pair."""
import re, sys
from pathlib import Path

THEMES = ("concierge", "command", "studio", "midnight", "clear", "atelier", "grove", "signal")
COLOURS = ("bg", "surface", "side", "text", "muted", "rule", "strong", "accent", "on-accent", "ok", "warn", "danger", "code")
OTHER = ("font-display", "font-detail", "root", "fs", "lh", "measure", "tap", "h-weight", "h-size", "h-track", "radius",
         "radius-sm", "btn-radius", "border-w", "gap", "pad", "label-case", "label-track", "shadow", "motion",
         "wm-case", "wm-weight", "wm-track", "wm-suffix", "wm-b-style", "wm-b-color")

css = Path(__file__).with_name("style.css").read_text()
blocks, bad = {}, 0
for name in THEMES:
    m = re.search(rf"/\* THEME {name}\b.*?\*/(.*?)/\* END THEME \*/", css, re.S)
    body = m.group(1) if m else ""
    blocks[name] = {k: (a, b) for k, a, b in re.findall(r"--([a-z-]+):light-dark\((#[0-9a-f]{6}),(#[0-9a-f]{6})\)", body)}
    defined = set(re.findall(r"--([a-z-]+):", body))
    for tok in COLOURS:
        if tok not in blocks[name]:
            print(f"MISSING colour token --{tok} (light-dark pair) in theme {name}"); bad += 1
    for tok in OTHER:
        if tok not in defined:
            print(f"MISSING token --{tok} in theme {name}"); bad += 1
if bad:
    sys.exit(1)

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
    ("strong", "bg", 3.0, "control border on page"), ("strong", "surface", 3.0, "control border on cards"),
    ("strong", "side", 3.0, "control border on sidebar"), ("accent", "bg", 3.0, "focus ring on page"),
    ("accent", "surface", 3.0, "focus ring on cards"), ("accent", "side", 3.0, "focus ring on sidebar"),
]
print("| Theme | Mode | Pair | Ratio | Needs | Result |\n|---|---|---|---|---|---|")
for theme, tok in blocks.items():
    for i, mode in enumerate(("light", "dark")):
        for fg, bg, need, what in PAIRS:
            r = ratio(tok[fg][i], tok[bg][i])
            ok = r >= need
            bad += not ok
            print(f"| {theme} | {mode} | {what} (`{fg}` on `{bg}`) | {r:.1f} | {need} | {'pass' if ok else 'FAIL'} |")
sys.exit(1 if bad else 0)
