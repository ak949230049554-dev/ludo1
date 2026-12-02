import os
from PIL import Image, ImageDraw

# Repo me icon image dhoondhna (icon.png / logo.png)
candidates = ["icon.png", "logo.png", "app-icon.png", "public/icon.png", "www/icon.png"]
src = next((p for p in candidates if os.path.exists(p)), None)

if src:
    sizes = {
        "mipmap-mdpi": 48,
        "mipmap-hdpi": 72,
        "mipmap-xhdpi": 96,
        "mipmap-xxhdpi": 144,
        "mipmap-xxxhdpi": 192,
    }
    res_base = "android/app/src/main/res"
    img = Image.open(src).convert("RGBA")
    for folder, sz in sizes.items():
        out_dir = os.path.join(res_base, folder)
        if os.path.isdir(out_dir):
            resized = img.resize((sz, sz), Image.LANCZOS)
            resized.save(os.path.join(out_dir, "ic_launcher.png"))
            mask = Image.new("L", (sz, sz), 0)
            ImageDraw.Draw(mask).ellipse((0, 0, sz, sz), fill=255)
            round_img = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
            round_img.paste(resized, (0, 0), mask)
            round_img.save(os.path.join(out_dir, "ic_launcher_round.png"))
    print("Round app icon updated.")
else:
    print("No custom icon image found, keeping default icon.")
