"""Prints the letter shapes in worker.js, drawn from Aileron (public domain, comes with Pillow).

Each letter: its width, then 18 rows of darkness 0-7 per pixel, top to bottom, with the baseline under row 14."""
from PIL import Image, ImageDraw, ImageFont

def letters(size, weight, chars):
    font = ImageFont.load_default(size)
    print(f"const {'AMOUNT' if size > 15 else 'NAME'} = {{")
    for c in chars:
        w = round(font.getlength(c) + 2 * weight)
        big = Image.new("L", (w, 18))
        ImageDraw.Draw(big).text((weight, 15), c, fill=255, font=font, anchor="ls", stroke_width=weight)
        shades = "".join(str(round(p / 255 * 7)) for p in big.tobytes())
        print(f"  {c!r}: [{w}, \"{shades.rstrip('0')}\"],")
    print("};")

if __name__ == "__main__":
    letters(18, .6, '0123456789"<')
    letters(13, .35, "0123456789dECGFSMIXDP()- ")
