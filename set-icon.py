import os, glob, shutil
from PIL import Image, ImageDraw

ws = os.environ.get("GITHUB_WORKSPACE", ".")
candidates = [
    "cropped_circle_image.png",
    os.path.join(ws, "cropped_circle_image.png"),
    "../cropped_circle_image.png",
    "icon.png",
    os.path.join(ws, "icon.png"),
]
src = next((p for p in candidates if os.path.exists(p)), None)

# android/app/src/main/res folder dhoondhna
res_candidates = glob.glob("**/android/app/src/main/res", recursive=True) + ["android/app/src/main/res"]
res_base = next((p for p in res_candidates if os.path.isdir(p)), None)

if src and res_base:
    # Adaptive icon XML hatana taaki aapka exact PNG icon dikhe
    anydpi = os.path.join(res_base, "mipmap-anydpi-v26")
    if os.path.isdir(anydpi):
        shutil.rmtree(anydpi)

    sizes = {
        "mipmap-mdpi": 48,
        "mipmap-hdpi": 72,
        "mipmap-xhdpi": 96,
        "mipmap-xxhdpi": 144,
        "mipmap-xxxhdpi": 192,
    }
    img = Image.open(src).convert("RGBA")
    for folder, sz in sizes.items():
        out_dir = os.path.join(res_base, folder)
        os.makedirs(out_dir, exist_ok=True)

        resized = img.resize((sz, sz), Image.LANCZOS)
        mask = Image.new("L", (sz, sz), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, sz, sz), fill=255)
        round_img = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
        round_img.paste(resized, (0, 0), mask)

        round_img.save(os.path.join(out_dir, "ic_launcher.png"))
        round_img.save(os.path.join(out_dir, "ic_launcher_round.png"))
        round_img.save(os.path.join(out_dir, "ic_launcher_foreground.png"))

    print("Round app icon successfully updated from:", src)
else:
    print("Icon ya res folder nahi mila:", src, res_base)
