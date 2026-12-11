"""Генерация иконки приложения icon.ico (разные размеры)."""
import os

from PIL import Image, ImageDraw, ImageFont

SIZE = 256
img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
draw = ImageDraw.Draw(img)

# Скруглённый синий квадрат
radius = 56
draw.rounded_rectangle([8, 8, SIZE - 8, SIZE - 8], radius=radius, fill=(37, 99, 235, 255))

# Белая "страница" — документ
page = [70, 52, 186, 204]
draw.rounded_rectangle(page, radius=14, fill=(255, 255, 255, 255))

# Горизонтальные "строки" текста
line_color = (37, 99, 235, 255)
for i, y in enumerate(range(92, 176, 26)):
    right = 160 if i != 3 else 120
    draw.rounded_rectangle([92, y, right, y + 10], radius=5, fill=line_color)

# Стрелка вниз (скачивание) — оранжевая
arrow_color = (255, 145, 0, 255)
draw.polygon([(176, 168), (206, 198), (176, 228)], fill=arrow_color)
draw.rectangle([170, 168, 182, 204], fill=arrow_color)

ico_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.ico")
img.save(ico_path, format="ICO",
         sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("saved", ico_path, os.path.getsize(ico_path), "bytes")
