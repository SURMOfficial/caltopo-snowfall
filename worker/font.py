"""Prints the letter shapes in worker.js, drawn from Aileron (public domain, comes with Pillow).

Each letter: its width, its first row of 18 (the baseline is under row 14), then darkness 0-7 of each pixel, row by row."""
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

if __name__ == "__main__":
    letters(18, .6, '0123456789"<')
    letters(13, .35, "0123456789dECGFSMIXDPAT()- ")
