import os
import glob
from PIL import Image, ImageDraw

ws = os.environ.get("GITHUB_WORKSPACE", ".")
candidates = []
for ext in ("*.png", "*.jpg", "*.jpeg", "*.webp"):
    candidates.extend(glob.glob(os.path.join(ws, ext)))

if not candidates:
    print("Repo me koi icon image nahi mili.")
    raise SystemExit(0)

candidates.sort(
    key=lambda p: (
        0 if any(k in os.path.basename(p).lower() for k in ("circle", "icon", "logo", "apna")) else 1,
        p,
    )
)
src_path = candidates[0]
print("Round icon set ho raha hai:", src_path)

img = Image.open(src_path).convert("RGBA")
w, h = img.size
side = min(w, h)
left = (w - side) // 2
top = (h - side) // 2
img = img.crop((left, top, left + side, top + side))

# Sirf gola wala hissa rakhna aur bahar ka kala hissa transparent karna
mask = Image.new("L", (side, side), 0)
draw = ImageDraw.Draw(mask)
pad = max(2, int(side * 0.015))
draw.ellipse((pad, pad, side - pad, side - pad), fill=255)

circle_img = Image.new("RGBA", (side, side), (0, 0, 0, 0))
circle_img.paste(img, (0, 0), mask)

res_dir = "android/app/src/main/res"
densities = {
    "mipmap-mdpi": (48, 108),
    "mipmap-hdpi": (72, 162),
    "mipmap-xhdpi": (96, 216),
    "mipmap-xxhdpi": (144, 324),
    "mipmap-xxxhdpi": (192, 432),
}

for folder, (legacy_sz, fg_sz) in densities.items():
    out_dir = os.path.join(res_dir, folder)
    os.makedirs(out_dir, exist_ok=True)

    legacy = circle_img.resize((legacy_sz, legacy_sz), Image.LANCZOS)
    legacy.save(os.path.join(out_dir, "ic_launcher.png"))
    legacy.save(os.path.join(out_dir, "ic_launcher_round.png"))

    fg_canvas = Image.new("RGBA", (fg_sz, fg_sz), (0, 0, 0, 0))
    inner_sz = int(fg_sz * 0.72)
    inner = circle_img.resize((inner_sz, inner_sz), Image.LANCZOS)
    off = (fg_sz - inner_sz) // 2
    fg_canvas.paste(inner, (off, off), inner)
    fg_canvas.save(os.path.join(out_dir, "ic_launcher_foreground.png"))

bg_xml = os.path.join(res_dir, "values", "ic_launcher_background.xml")
os.makedirs(os.path.dirname(bg_xml), exist_ok=True)
with open(bg_xml, "w", encoding="utf-8") as f:
    f.write(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<resources>\n"
        '    <color name="ic_launcher_background">#0D0B26</color>\n'
        "</resources>\n"
    )

print("Sirf gola wala app icon set ho gaya!")
