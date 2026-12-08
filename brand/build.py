"""Build every ExtraLytro brand asset from one geometry definition.

The mark is "Honeycomb in a lens": seven hexagonal microlens cells inside an
aperture ring. Which cells are lit (amber) tells the three apps apart:

    ExtraLytro      the centre cell       (the core: research, firmware)
    ExtraStudio     centre + E + SE       (the bench: desktop app)
    ExtraCompanion  NE only               (the remote: phone app)

Run from the repo root with the project venv (needs Pillow only):

    .venv/Scripts/python brand/build.py

Writes brand/svg, brand/png, brand/ico, brand/android and brand/github. Everything is
regenerated; edit this file, not the outputs.
"""
import math
import os
import shutil

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------- palette
INK = "#15171A"         # mark and text on light grounds
FOG = "#EDEEF0"         # mark and text on dark grounds
PAPER = "#FFFFFF"
MIST = "#F4F3EF"        # light tile / light surface
NIGHT = "#111317"       # dark ground
TILE = "#1C1F25"        # dark tile / raised dark surface
AMBER = "#E9A23B"       # lit cell on dark grounds and on the app icon
AMBER_DEEP = "#C07A14"  # lit cell on light grounds
UNLIT_ALPHA = 1.0       # unlit cells are plain ink; only the amber cells stand out

APPS = {
    "extralytro": ("ExtraLytro", "Lytro", {"C"}),
    "extrastudio": ("ExtraStudio", "Studio", {"C", "E", "SE"}),
    "extracompanion": ("ExtraCompanion", "Companion", {"NE"}),
}

# ---------------------------------------------------------------- geometry (viewBox 0 0 64 64)
RING_R, RING_W, RING_W_SMALL = 29.5, 3.0, 4.5   # thicker ring at 24 px and below
HEX_R = 7.73                                     # circumradius, pointy-top
CELLS = {"C": (32, 32), "E": (47.6, 32), "W": (16.4, 32), "NE": (39.8, 18.5),
         "NW": (24.2, 18.5), "SE": (39.8, 45.5), "SW": (24.2, 45.5)}


def hex_points(cx, cy, r=HEX_R):
    return [(cx + r * math.cos(math.radians(30 + 60 * k)),
             cy + r * math.sin(math.radians(30 + 60 * k))) for k in range(6)]


def cell_style(key, lit):
    """(is_lit, alpha) for one cell."""
    if key in lit:
        return True, 1.0
    return False, UNLIT_ALPHA


# ---------------------------------------------------------------- SVG
def svg_mark_body(lit, ink, amber, ring_w=RING_W, mono=False):
    parts = [f'<circle cx="32" cy="32" r="{RING_R}" fill="none" stroke="{ink}" stroke-width="{ring_w}"/>']
    for key, (cx, cy) in CELLS.items():
        is_lit, a = cell_style(key, lit)
        pts = " ".join(f"{x:.2f},{y:.2f}" for x, y in hex_points(cx, cy))
        if mono:  # one colour: lit cells solid, unlit cells faded
            op = 1.0 if is_lit else 0.4
            parts.append(f'<polygon points="{pts}" fill="{ink}"' + ('' if op == 1 else f' fill-opacity="{op}"') + '/>')
        else:
            fill = amber if is_lit else ink
            parts.append(f'<polygon points="{pts}" fill="{fill}"' + ('' if a == 1 else f' fill-opacity="{a}"') + '/>')
    return "".join(parts)


def svg_doc(w, h, body, title, vb=None):
    vb = vb or f"0 0 {w} {h}"
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb}" width="{w}" height="{h}" role="img" '
            f'aria-label="{title}"><title>{title}</title>{body}</svg>\n')


def svg_icon(lit, title, light=False):
    bg, ink, amber = (MIST, INK, AMBER_DEEP) if light else (INK, FOG, AMBER)
    # 64-unit tile, mark scaled to 72 % and centred
    s = 0.72
    off = 32 * (1 - s)
    body = (f'<rect width="64" height="64" rx="14.4" fill="{bg}"/>'
            f'<g transform="translate({off:.2f} {off:.2f}) scale({s})">{svg_mark_body(lit, ink, amber)}</g>')
    return svg_doc(64, 64, body, title)


# rough advance widths for Space Grotesk, used only to size lockup viewBoxes
def text_width(s, size, bold_from):
    return sum(size * (0.60 if i >= bold_from else 0.56) for i, _ in enumerate(s))


def svg_lockup(lit, suffix, title, dark=False):
    ink, amber = (FOG, AMBER) if dark else (INK, AMBER_DEEP)
    size, gap = 40, 18
    w = math.ceil(64 + gap + text_width("Extra" + suffix, size, 5) + 8)
    font = "'Space Grotesk', 'Segoe UI', system-ui, sans-serif"
    body = (svg_mark_body(lit, ink, amber) +
            f'<text x="{64 + gap}" y="46" font-family="{font}" font-size="{size}" letter-spacing="-0.8" fill="{ink}">'
            f'<tspan font-weight="500">Extra</tspan><tspan font-weight="700">{suffix}</tspan></text>')
    return svg_doc(w, 64, body, title)


# ---------------------------------------------------------------- raster
def hex_rgba(h, a=1.0):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) + (round(255 * a),)


def draw_mark(size, lit, ink, amber, mono=False, ss=4):
    """Transparent RGBA mark, size x size px, supersampled."""
    S = size * ss
    k = S / 64
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    rw = (RING_W if size > 24 else RING_W_SMALL) * k
    r = RING_R * k
    d.ellipse([32 * k - r - rw / 2, 32 * k - r - rw / 2, 32 * k + r + rw / 2, 32 * k + r + rw / 2],
              outline=hex_rgba(ink), width=max(1, round(rw)))
    for key, (cx, cy) in CELLS.items():
        is_lit, a = cell_style(key, lit)
        if mono:
            col = hex_rgba(ink, 1.0 if is_lit else 0.4)
        else:
            col = hex_rgba(amber if is_lit else ink, a)
        d.polygon([(x * k, y * k) for x, y in hex_points(cx, cy)], fill=col)
    return img.resize((size, size), Image.LANCZOS)


def draw_icon(size, lit, light=False, ss=4):
    bg, ink, amber = (MIST, INK, AMBER_DEEP) if light else (INK, FOG, AMBER)
    S = size * ss
    tile = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(tile).rounded_rectangle([0, 0, S - 1, S - 1], radius=round(S * 0.225), fill=hex_rgba(bg))
    tile = tile.resize((size, size), Image.LANCZOS)
    m = max(1, round(size * 0.72))
    mark = draw_mark(m, lit, ink, amber)
    o = (size - m) // 2
    tile.alpha_composite(mark, (o, o))
    return tile


# Android: legacy launcher sizes (48 dp) and adaptive-icon layers (108 dp)
DENSITIES = {"mdpi": 1, "hdpi": 1.5, "xhdpi": 2, "xxhdpi": 3, "xxxhdpi": 4}


def android_res(out, lit, name):
    for dens, f in DENSITIES.items():
        dirp = os.path.join(out, f"mipmap-{dens}")
        os.makedirs(dirp, exist_ok=True)
        draw_icon(round(48 * f), lit).save(os.path.join(dirp, "ic_launcher.png"))
        fg = round(108 * f)
        m = round(60 * f)          # inside the 66 dp safe zone
        layer = Image.new("RGBA", (fg, fg), (0, 0, 0, 0))
        layer.alpha_composite(draw_mark(m, lit, FOG, AMBER), ((fg - m) // 2, (fg - m) // 2))
        layer.save(os.path.join(dirp, "ic_launcher_foreground.png"))
        mono = Image.new("RGBA", (fg, fg), (0, 0, 0, 0))
        mono.alpha_composite(draw_mark(m, lit, "#FFFFFF", "#FFFFFF", mono=True), ((fg - m) // 2, (fg - m) // 2))
        mono.save(os.path.join(dirp, "ic_launcher_monochrome.png"))
    any_dir = os.path.join(out, "mipmap-anydpi-v26")
    os.makedirs(any_dir, exist_ok=True)
    with open(os.path.join(any_dir, "ic_launcher.xml"), "w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="utf-8"?>\n'
                '<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">\n'
                '    <background android:drawable="@color/ic_launcher_background"/>\n'
                '    <foreground android:drawable="@mipmap/ic_launcher_foreground"/>\n'
                '    <monochrome android:drawable="@mipmap/ic_launcher_monochrome"/>\n'
                '</adaptive-icon>\n')
    vals = os.path.join(out, "values")
    os.makedirs(vals, exist_ok=True)
    with open(os.path.join(vals, "ic_launcher_background.xml"), "w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="utf-8"?>\n<resources>\n'
                f'    <color name="ic_launcher_background">{INK}</color>\n</resources>\n')


# GitHub: dark README banner and dark social-preview card (Space Grotesk from brand/fonts)
FONT = os.path.join(HERE, "fonts", "SpaceGrotesk[wght].ttf")
TAGLINES = {
    "extralytro": "Research, protocol and firmware for the first-gen Lytro",
    "extrastudio": "The desktop studio for the first-gen Lytro",
    "extracompanion": "The phone remote for the first-gen Lytro",
}


def font(size, weight):
    from PIL import ImageFont
    f = ImageFont.truetype(FONT, size)
    f.set_variation_by_axes([weight])
    return f


def draw_wordmark(d, x, y, suffix, size, fill):
    """'Extra' medium + suffix bold, baseline-aligned; returns the end x."""
    a, b = font(size, 500), font(size, 700)
    d.text((x, y), "Extra", font=a, fill=fill, anchor="ls")
    x += d.textlength("Extra", font=a) - size * 0.02
    d.text((x, y), suffix, font=b, fill=fill, anchor="ls")
    return x + d.textlength(suffix, font=b)


def github_card(w, h, slug, social, ss=2):
    name, suffix, lit = APPS[slug]
    W, H = w * ss, h * ss
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, W - 1, H - 1], radius=0 if social else 28 * ss, fill=hex_rgba(NIGHT))
    fog, dim = hex_rgba(FOG), hex_rgba(FOG, 0.62)
    if social:
        m = 260 * ss
        img.alpha_composite(draw_mark(m, lit, FOG, AMBER, ss=2), ((W - m) // 2, 80 * ss))
        size = 84 * ss
        tmp = ImageDraw.Draw(Image.new("L", (1, 1)))
        tw = tmp.textlength("Extra", font=font(size, 500)) + tmp.textlength(suffix, font=font(size, 700))
        draw_wordmark(d, (W - tw) / 2, 444 * ss, suffix, size, fog)
        d.text((W / 2, 506 * ss), TAGLINES[slug], font=font(32 * ss, 400), fill=dim, anchor="ms")
    else:
        m = 200 * ss
        img.alpha_composite(draw_mark(m, lit, FOG, AMBER, ss=2), (60 * ss, (H - m) // 2))
        x = 60 * ss + m + 52 * ss
        draw_wordmark(d, x, 168 * ss, suffix, 92 * ss, fog)
        d.text((x + 4 * ss, 228 * ss), TAGLINES[slug], font=font(32 * ss, 400), fill=dim, anchor="ls")
    if not social:
        return img.resize((w, h), Image.LANCZOS)
    # social card: the family underneath, three small icons, this app's at full strength
    s, gap = 40 * ss, 14 * ss
    x0 = (W - 3 * s - 2 * gap) // 2
    y0 = 568 * ss
    for i, other in enumerate(APPS):
        ic = draw_icon(s, APPS[other][2])
        if other != slug:
            ic.putalpha(ic.getchannel("A").point(lambda v: v * 45 // 100))
        img.alpha_composite(ic, (x0 + i * (s + gap), y0))
    return img.resize((w, h), Image.LANCZOS)


# ---------------------------------------------------------------- build
ICON_SIZES = [16, 20, 24, 32, 40, 48, 64, 128, 256, 512, 1024]
ICO_SIZES = [16, 20, 24, 32, 40, 48, 64, 128, 256]


def main():
    for sub in ("svg", "png", "ico", "android", "github"):
        shutil.rmtree(os.path.join(HERE, sub), ignore_errors=True)
        os.makedirs(os.path.join(HERE, sub))
    for slug, (name, suffix, lit) in APPS.items():
        svg = os.path.join(HERE, "svg")
        files = {
            f"{slug}-mark-on-light.svg": svg_doc(64, 64, svg_mark_body(lit, INK, AMBER_DEEP), f"{name} mark"),
            f"{slug}-mark-on-dark.svg": svg_doc(64, 64, svg_mark_body(lit, FOG, AMBER), f"{name} mark"),
            f"{slug}-mark-small-on-light.svg": svg_doc(64, 64, svg_mark_body(lit, INK, AMBER_DEEP, RING_W_SMALL), f"{name} mark"),
            f"{slug}-mark-small-on-dark.svg": svg_doc(64, 64, svg_mark_body(lit, FOG, AMBER, RING_W_SMALL), f"{name} mark"),
            f"{slug}-mark-mono.svg": svg_doc(64, 64, svg_mark_body(lit, "currentColor", None, mono=True), f"{name} mark"),
            f"{slug}-icon.svg": svg_icon(lit, f"{name} icon"),
            f"{slug}-icon-light.svg": svg_icon(lit, f"{name} icon", light=True),
            f"{slug}-lockup-on-light.svg": svg_lockup(lit, suffix, name),
            f"{slug}-lockup-on-dark.svg": svg_lockup(lit, suffix, name, dark=True),
        }
        for fn, text in files.items():
            with open(os.path.join(svg, fn), "w", encoding="utf-8") as f:
                f.write(text)
        png = os.path.join(HERE, "png", slug)
        os.makedirs(png)
        for s in ICON_SIZES:
            draw_icon(s, lit).save(os.path.join(png, f"icon-{s}.png"))
        draw_icon(1024, lit, light=True).save(os.path.join(png, "icon-light-1024.png"))
        draw_mark(512, lit, INK, AMBER_DEEP).save(os.path.join(png, "mark-on-light-512.png"))
        draw_mark(512, lit, FOG, AMBER).save(os.path.join(png, "mark-on-dark-512.png"))
        # ICO: each size drawn natively (not downscaled from one big image)
        frames = [draw_icon(s, lit) for s in ICO_SIZES]
        frames[-1].save(os.path.join(HERE, "ico", f"{slug}.ico"), format="ICO",
                        sizes=[(s, s) for s in ICO_SIZES], append_images=frames[:-1])
        android_res(os.path.join(HERE, "android", slug, "res"), lit, name)
        gh = os.path.join(HERE, "github")
        github_card(1280, 320, slug, social=False).save(os.path.join(gh, f"{slug}-banner.png"), optimize=True)
        github_card(1280, 640, slug, social=True).convert("RGB").save(os.path.join(gh, f"{slug}-social.png"), optimize=True)
    print("brand assets written to", HERE)


if __name__ == "__main__":
    main()
