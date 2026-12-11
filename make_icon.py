"""Иконка: перо для письма на бумаге. Чистые крупные формы, без мелких деталей."""
import math
import os

from PIL import Image, ImageDraw

SIZE = 512
SS = 4
W = SIZE * SS
img = Image.new("RGBA", (W, W), (0, 0, 0, 0))

# фон: вертикальный градиент тёмно-синий -> синий, скруглённый квадрат
grad = Image.new("RGBA", (W, W))
gd = ImageDraw.Draw(grad)
for y in range(W):
    t = y / W
    gd.line([(0, y), (W, y)],
            fill=(int(21 + 18 * t), int(40 + 62 * t), int(78 + 110 * t), 255))
mask = Image.new("L", (W, W), 0)
ImageDraw.Draw(mask).rounded_rectangle([0, 0, W - 1, W - 1], radius=int(W * 0.22), fill=255)
img.paste(grad, (0, 0), mask)

draw = ImageDraw.Draw(img)

# --- перо: классическая форма пера, диагональ из левого-нижнего к правому-верхнему ---
# кончик пера (пишет) — внизу слева
tip = (W * 0.22, W * 0.80)
# основание (конец пера) — вверху справа
top = (W * 0.80, W * 0.20)
# контрольная точка изгиба
ctrl = (W * 0.80, W * 0.66)

def qbez(p0, p1, p2, t):
    return ((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t ** 2 * p2[0],
            (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t ** 2 * p2[1])

# левая (внешняя) сторона пера
outer = [qbez(tip, (W * 0.34, W * 0.52), top, i / 40) for i in range(41)]
# правая (внутренняя) сторона пера — более прямая
inner = [qbez(tip, (W * 0.56, W * 0.52), top, i / 40) for i in range(41)]

# тело пера: янтарное с тёмным контуром
feather = (255, 186, 40, 255)
draw.polygon(outer + inner[::-1], fill=feather, outline=(255, 214, 120, 255))

# прожилки: от центральной оси к внешней стороне
axis = [qbez(tip, ((W * 0.45, W * 0.52)), top, i / 40) for i in range(41)]
for i in range(6, 36, 5):
    draw.line([axis[i], outer[i]], fill=(214, 140, 20, 255), width=int(W * 0.010))

# осевая линия
draw.line(axis, fill=(190, 118, 8, 255), width=int(W * 0.012))

# тёмный кончик пера
n = 6
draw.polygon([tip, outer[n], inner[n]], fill=(150, 90, 10, 255))

# --- маленькая "капля чернил" внизу слева ---
ink = (30, 60, 140, 255)
draw.ellipse([W * 0.14, W * 0.86, W * 0.24, W * 0.94], fill=ink)

img = img.resize((SIZE, SIZE), Image.LANCZOS)
base = os.path.dirname(os.path.abspath(__file__))
img.save(os.path.join(base, "icon.ico"), format="ICO",
         sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
img.save(os.path.join(base, "icon.png"), format="PNG")
print("saved icon.ico", os.path.getsize(os.path.join(base, "icon.ico")), "bytes")
