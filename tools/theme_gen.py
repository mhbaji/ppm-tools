"""Generate the dark theme block in tokens.css from the light palette.

Run from the project root after editing light tokens: python tools/theme_gen.py
Everything between the DARK markers is rewritten; hand-tuned semantic dark values
live in DARK_SEMANTIC below.
"""
import colorsys
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
css = (Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "frontend" / "css") / "tokens.css"
text = css.read_text(encoding="utf-8")
START, END = "/* DARK:START (dibuat oleh theme_gen.py) */", "/* DARK:END */"

DARK_SEMANTIC = {
    "--ink": "#e3eaf4",
    "--muted": "#9aa9bd",
    "--line": "#2a3547",
    "--surface": "#161e2b",
    "--page-bg": "#0d131d",
    "--soft-blue": "#172b46",
    "--blue": "#2a6dbf",
    "--blue-dark": "#245fa8",
    "--accent": "#6fb1f7",
    "--accent-strong": "#94c5fa",
    "--shadow-rgb": "0 0 0",
    "--backdrop-rgb": "0 0 0",
    "--shadow-blue-rgb": "0 0 0",
    "--focus-rgb": "111 177 247",
    "--shadow-menu": "0 14px 36px rgb(0 0 0 / 45%)",
    "--chart-achievement": "#6fb1f7",
    "--chart-1": "#fb923c",
    "--chart-2": "#a78bfa",
    "--chart-3": "#2dd4bf",
    "--chart-4": "#f87171",
    "--chart-5": "#a3e635",
    "--fg-white": "#ffffff",
    "--line-white": "#161e2b",
}


def hex_to_hls(h):
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return colorsys.rgb_to_hls(r, g, b)


def hls_to_hex(hh, l, s):
    r, g, b = colorsys.hls_to_rgb(hh, max(0, min(1, l)), max(0, min(1, s)))
    return "#" + "".join(f"{round(v * 255):02x}" for v in (r, g, b))


def darken(name, value):
    if not value.startswith("#"):
        return None
    h, l, s = hex_to_hls(value)
    role = name.lstrip("-").split("-")[0]
    if role == "bg":
        if l >= 0.8:            # light tints: page/card/badge backgrounds
            return hls_to_hex(h, 0.10 + (1 - l) * 0.55, min(s, 0.45))
        if l >= 0.6:
            return hls_to_hex(h, 0.30, min(s, 0.5))
        return value   # solid fills (buttons, badges with white text) keep their color
    if role == "fg":
        if l <= 0.5:            # dark text becomes light text of the same hue
            return hls_to_hex(h, 0.90 - l * 0.4, min(s, 0.8))
        if l >= 0.8:
            return value
        return hls_to_hex(h, 0.76, s)
    if role == "line":
        if l >= 0.7:
            return hls_to_hex(h, 0.19 + (1 - l) * 0.55, min(s, 0.35))
        return hls_to_hex(h, min(l + 0.12, 0.6), s)
    return None


body = text.split(START)[0]
tokens = re.findall(r"^\s*(--[\w-]+):\s*([^;]+);", body.split(":root {", 1)[1].split("\n}", 1)[0], re.M)
lines = [START, ':root[data-theme="dark"] {', "  color-scheme: dark;"]
for name, value in tokens:
    if name in DARK_SEMANTIC:
        lines.append(f"  {name}: {DARK_SEMANTIC[name]};")
        continue
    dark = darken(name, value.strip())
    if dark:
        lines.append(f"  {name}: {dark};")
lines += ["}", END]
block = "\n".join(lines)
if START in text:
    text = text.split(START)[0].rstrip() + "\n\n" + block + text.split(END, 1)[1]
else:
    text = text.rstrip() + "\n\n" + block + "\n"
css.write_text(text, encoding="utf-8")
print(len(lines) - 4, "dark tokens")
