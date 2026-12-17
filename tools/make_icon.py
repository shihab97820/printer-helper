"""Draws the Printer Helper icon (assets/printer.ico, 16-256 px)."""
import os

from PIL import Image, ImageDraw

S = 1024
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
k = S / 256

def r(box, rad, **kw):
    d.rounded_rectangle([v * k for v in box], rad * k, **kw)

r((66, 16, 190, 112), 10, fill="#ffffff", outline="#8a96a6", width=int(7 * k))   # paper in
r((16, 88, 240, 200), 28, fill="#2563eb")                                           # body
r((16, 88, 240, 132), 28, fill="#3b82f6")                                           # top highlight
r((16, 118, 240, 200), 28, fill="#2563eb")
r((52, 150, 204, 170), 8, fill="#1e3a8a")                                           # output slot
r((68, 160, 188, 244), 10, fill="#ffffff", outline="#8a96a6", width=int(7 * k))  # paper out
d.line([88 * k, 190 * k, 168 * k, 190 * k], fill="#8a96a6", width=int(9 * k))
d.line([88 * k, 216 * k, 146 * k, 216 * k], fill="#8a96a6", width=int(9 * k))
d.ellipse([196 * k, 104 * k, 218 * k, 126 * k], fill="#22c55e")                    # ready light

out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "printer.ico")
os.makedirs(os.path.dirname(out), exist_ok=True)
img.resize((256, 256), Image.LANCZOS).save(out, sizes=[(s, s) for s in (16, 20, 24, 32, 40, 48, 64, 128, 256)])
print("Saved", out)
