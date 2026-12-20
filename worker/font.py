"""Prints the letter shapes in worker.js, drawn from Aileron (public domain, comes with Pillow).

Each letter: its width, its first row of 18 (the baseline is under row 14), then darkness 0-7 of each pixel, row by row."""
import json
import math
import sys
import unicodedata
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

def letters(size, weight, chars):
    font = ImageFont.load_default(size)
    print(f"const {'AMOUNT' if size > 15 else 'NAME'} = {{")
    for c in chars:
        w = round(font.getlength(c) + 2 * weight)
        big = Image.new("L", (w, 18))
        ImageDraw.Draw(big).text((weight, 15), c, fill=255, font=font, anchor="ls", stroke_width=weight)
        rows = ["".join(str(round(p / 255 * 7)) for p in big.crop((0, y, w, y + 1)).tobytes()).rstrip("0") for y in range(18)]
        top = next((y for y, row in enumerate(rows) if row), 0)
        key = '"\\""' if c == '"' else f'"{c}"'
        print(f"  {key}: [{w}, {top}, \"{' '.join(rows[top:]).rstrip()}\"],")
    print("};")

def signs(chars, size=18, weight=.45, reach=3, fine=8):
    """The letters of the ski run names: how far each pixel is from the edge of the letter (inside is above the middle),
    so they can be turned and enlarged. Each: its width, its first row, its pixel width, and the pixels as ( to [."""
    import numpy as np
    font = ImageFont.load_default(size * fine)
    marks = {"\u0301": [(-1, 1, 2, -2)], "\u0300": [(1, 1, -2, -2)], "\u0302": [(-2.4, 1, 0, -1.6), (0, -1.6, 2.4, 1)], "\u0308": [(-2, -.4, -2, -.3), (2, -.4, 2, -.3)],
             "\u030a": [(-1.4, -1, 0, -2.4), (0, -2.4, 1.4, -1), (1.4, -1, 0, .4), (0, .4, -1.4, -1)]}
    print("const SIGNS = {")
    for c in chars:
        base, mark = (unicodedata.normalize("NFD", c) + " ")[:2]
        base = {"\u00d8": "O", "\u00f8": "o"}.get(c, base)
        wide = font.getlength(base) / fine + 2 * weight
        w, h = math.ceil(wide) + 2 * reach, 28   # the baseline is under row 20
        big = Image.new("L", (w * fine, h * fine))
        d = ImageDraw.Draw(big)
        d.text(((reach + weight) * fine, 21 * fine), base, fill=255, font=font, anchor="ls", stroke_width=weight * fine)
        x, top = reach + wide / 2, 21 - (14.9 if base.isupper() else 11.6)
        if base == "i" and mark in marks:
            d.rectangle((0, 0, w * fine, 10.2 * fine), fill=0)   # its dot
        lines = [(x + a, top + b, x + e, top + f) for a, b, e, f in marks.get(mark, [])]
        if mark == "\u0327":
            lines = [(x, 20.5, x + .6, 22.6), (x + .6, 22.6, x - 1.2, 23.6)]
        if c in "\u00d8\u00f8":
            lines = [(reach + 1, 21, reach + wide - 1, top + 1)]
        for a, b, e, f in lines:
            d.line([v * fine for v in (a, b, e, f)], fill=255, width=round(1.9 * fine))
            for p, q in ((a, b), (e, f)):
                d.ellipse([v * fine for v in (p - .95, q - .95, p + .95, q + .95)], fill=255)
        ink = np.asarray(big) > 127
        edge = np.argwhere((ink[1:, 1:] != ink[:-1, 1:]) | (ink[1:, 1:] != ink[1:, :-1])) + 1
        py, px = np.mgrid[0:h, 0:w] * fine + fine // 2
        far = np.full((h, w), 99.) if not len(edge) else np.sqrt(((np.stack([py, px], -1)[:, :, None] - edge) ** 2).sum(-1).min(-1)) / fine
        v = np.clip(np.round((np.where(ink[py, px], far, -far) / reach + 1) * 25.5), 0, 51).astype(int)
        used = np.flatnonzero(v.any(axis=1))
        a, b = (used[0], used[-1] + 1) if len(used) else (0, 0)
        key = {'"': "'\"'"}.get(c, f'"{c}"')
        print(f"  {key}: [{wide:.1f}, {a}, {w}, \"{''.join(chr(40 + n) for n in v[a:b].ravel())}\"],")
    print("};")

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf8")
    letters(18, .6, '0123456789"<')
    letters(13, .35, "0123456789dECGFSMIXDPAT()- ")
    signs(sorted({c for f in Path(__file__).parent.parent.glob("runs/*_*.json") for r in json.loads(f.read_text(encoding="utf8")) for c in r[0]} - {"\u00bd"}))
