"""Generate OG share images (1200x630) for DataBrew — one per accent color."""
from PIL import Image, ImageDraw, ImageFont
import os

WIDTH, HEIGHT = 1200, 630
BG_DARK = "#1a1a1a"
TEXT_WHITE = "#ffffff"
TEXT_DIM = "#b0b0b0"

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMG_DIR = os.path.join(BASE_DIR, "static", "img")

ACCENTS = {
    "orange":  {"hex": "#e8740c", "rgb": (232, 116, 12),  "icon": "brand-icon-orange.png"},
    "blue":    {"hex": "#3b82f6", "rgb": (59, 130, 246),   "icon": "brand-icon-blue.png"},
    "emerald": {"hex": "#10b981", "rgb": (16, 185, 129),   "icon": "brand-icon-emerald.png"},
    "violet":  {"hex": "#8b5cf6", "rgb": (139, 92, 246),   "icon": "brand-icon-violet.png"},
    "rose":    {"hex": "#f43f5e", "rgb": (244, 63, 94),    "icon": "brand-icon-rose.png"},
}


def generate_og(accent_name, accent_info):
    r0, g0, b0 = accent_info["rgb"]
    brand_hex = accent_info["hex"]

    img = Image.new("RGB", (WIDTH, HEIGHT), BG_DARK)
    draw = ImageDraw.Draw(img)

    # Accent gradient block on left side (WhatsApp square crop looks branded)
    for x in range(0, 420):
        for y in range(0, HEIGHT):
            ratio = x / 420
            r = int(r0 * (1 - ratio * 0.7))
            g = int(g0 * (1 - ratio * 0.7))
            b = int(b0 * (1 - ratio * 0.3))
            img.putpixel((x, y), (r, g, b))

    # Paste brand icon for this accent
    icon_path = os.path.join(IMG_DIR, accent_info["icon"])
    if os.path.exists(icon_path):
        icon = Image.open(icon_path).convert("RGBA")
        icon = icon.resize((180, 180), Image.LANCZOS)
        icon_x = (420 - 180) // 2
        icon_y = (HEIGHT - 180) // 2
        img.paste(icon, (icon_x, icon_y), icon)

    # Fonts
    try:
        font_name = ImageFont.truetype("arialbd.ttf", 28)
        font_tag = ImageFont.truetype("arial.ttf", 44)
        font_sub = ImageFont.truetype("arial.ttf", 24)
        font_sm = ImageFont.truetype("arial.ttf", 18)
    except OSError:
        font_name = ImageFont.load_default()
        font_tag = font_name
        font_sub = font_name
        font_sm = font_name

    # "DataBrew" text
    text_x = 480
    draw.text((text_x, 160), "Data", fill=TEXT_DIM, font=font_name)
    bbox = draw.textbbox((text_x, 160), "Data", font=font_name)
    draw.text((bbox[2], 160), "Brew", fill=brand_hex, font=font_name)

    # Main tagline
    draw.text((text_x, 220), "Turn Raw Data Into", fill=TEXT_WHITE, font=font_tag)
    draw.text((text_x, 275), "Revenue Intelligence", fill=TEXT_WHITE, font=font_tag)

    # Subtitle
    draw.text((text_x, 360), "AI-powered analytics for restaurants,", fill=TEXT_DIM, font=font_sub)
    draw.text((text_x, 392), "hotels & retail across South Africa", fill=TEXT_DIM, font=font_sub)

    # Accent dots row — shows available colors
    dot_y = 450
    dot_x_start = text_x
    dot_radius = 8
    dot_gap = 28
    for i, (name, info) in enumerate(ACCENTS.items()):
        cx = dot_x_start + i * dot_gap + dot_radius
        cy = dot_y + dot_radius
        draw.ellipse(
            [(cx - dot_radius, cy - dot_radius), (cx + dot_radius, cy + dot_radius)],
            fill=info["hex"],
        )
        # Highlight current accent with a white ring
        if name == accent_name:
            draw.ellipse(
                [(cx - dot_radius - 3, cy - dot_radius - 3),
                 (cx + dot_radius + 3, cy + dot_radius + 3)],
                outline="#ffffff", width=2,
            )

    # Bottom bar
    draw.rectangle([(0, HEIGHT - 4), (WIDTH, HEIGHT)], fill=brand_hex)

    # Domain bottom-right
    draw.text((WIDTH - 200, HEIGHT - 40), "databrew.works", fill=TEXT_DIM, font=font_sm)

    # Save
    out_name = f"og-share-{accent_name}.png"
    out_path = os.path.join(IMG_DIR, out_name)
    img.save(out_path, "PNG", optimize=True)
    print(f"Saved: {out_path} ({img.size})")

    # Also save orange as the default og-share.png
    if accent_name == "orange":
        default_path = os.path.join(IMG_DIR, "og-share.png")
        img.save(default_path, "PNG", optimize=True)
        print(f"Saved: {default_path} (default)")


if __name__ == "__main__":
    for name, info in ACCENTS.items():
        generate_og(name, info)
    print("Done — all 5 accent OG images generated.")
