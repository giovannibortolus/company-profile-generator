"""Per-company visual theme.

Every profile gets its own accent colour so that a reader flipping through ten profiles can tell them
apart at a glance, while the frame (layout, typography, neutrals) stays identical, as house style requires.

1. Brand colour: the dominant saturated colour of the company's official logo (Wikimedia Commons).
2. Fallback: a sector colour (deep blue for technology, petrol for healthcare, bordeaux for consumer
   discretionary, olive for staples, steel for industrials).
3. Harmony and legibility: the brand colour is only an accent. The header is a deep shade of it, tints are
   used for fills, and every text/background pair is checked against WCAG 2.x contrast (4.5:1 for text,
   3:1 for graphical objects); colours are darkened until they pass.
"""
import base64
import colorsys
import io

SECTOR_COLORS = {
    "Technology": "#1F4E8C", "Information Technology": "#1F4E8C", "Communication Services": "#3B3F8C",
    "Healthcare": "#0F6E6E", "Health Care": "#0F6E6E",
    "Consumer Cyclical": "#8C1C3A", "Consumer Discretionary": "#8C1C3A",
    "Consumer Defensive": "#3E6B3A", "Consumer Staples": "#3E6B3A",
    "Industrials": "#44546A", "Basic Materials": "#6B4E2E", "Energy": "#7A4B12",
}
DEFAULT = "#1F4E8C"


def _hex(rgb):
    return "#%02X%02X%02X" % tuple(int(max(0, min(255, round(c)))) for c in rgb)


def _rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def luminance(h):
    def ch(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(c) for c in _rgb(h))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def mix(a, b, t):
    """t=0 -> a, t=1 -> b"""
    ra, rb = _rgb(a), _rgb(b)
    return _hex(tuple(x + (y - x) * t for x, y in zip(ra, rb)))


def darken_until(color, against, ratio, step=0.06):
    c = color
    for _ in range(30):
        if contrast(c, against) >= ratio:
            return c
        c = mix(c, "#000000", step)
    return c


def brand_color_from_logo(data_uri):
    """Dominant saturated colour of a logo image (ignores transparent, white, grey and black pixels)."""
    if not data_uri:
        return None
    try:
        from PIL import Image
        raw = base64.b64decode(data_uri.split(",", 1)[1])
        im = Image.open(io.BytesIO(raw)).convert("RGBA")
        im.thumbnail((160, 160))
        buckets = {}
        for r, g, b, a in im.getdata():
            if a < 200:
                continue
            h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
            if s < 0.35 or l > 0.85 or l < 0.12:
                continue
            key = (round(h * 24) % 24, round(l * 4))
            w = s                                   # favour saturated pixels
            acc = buckets.setdefault(key, [0, 0, 0, 0])
            acc[0] += r * w; acc[1] += g * w; acc[2] += b * w; acc[3] += w
        if not buckets:
            return None
        best = max(buckets.values(), key=lambda v: v[3])
        if best[3] < 15:                            # too few coloured pixels: monochrome logo
            return None
        return _hex((best[0] / best[3], best[1] / best[3], best[2] / best[3]))
    except Exception:
        return None


def tame(color, max_sat=0.48, light_range=(0.26, 0.38)):
    """Keep the brand's hue but bring saturation and lightness into a sober, professional range."""
    r, g, b = (c / 255 for c in _rgb(color))
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    s = min(s, max_sat)
    l = min(max(l, light_range[0]), light_range[1])
    return _hex(tuple(255 * c for c in colorsys.hls_to_rgb(h, l, s)))


def build_theme(logo_uri=None, sector=None):
    brand = brand_color_from_logo(logo_uri)
    source = "logo"
    if not brand:
        brand, source = SECTOR_COLORS.get(sector or "", DEFAULT), "sector"
    brand = tame(brand)
    accent = darken_until(brand, "#FFFFFF", 4.5)                 # text-safe on white
    header = darken_until(mix(brand, "#101820", 0.55), "#FFFFFF", 10.0)
    second = mix(accent, "#9AA5B1", 0.55)                        # quiet companion series
    return {
        "brand": brand, "source": source,
        "header": header,                                       # deep shade for the title band
        "accent": accent,                                       # lines, key numbers, primary series
        "accent2": darken_until(second, "#FFFFFF", 3.0),        # secondary series (3:1 graphics)
        "tint": mix(mix(brand, "#8A949E", 0.5), "#FFFFFF", 0.88),                    # quadrant headers, tiles
        "tint2": mix(brand, "#FFFFFF", 0.75),
        "ink": "#1E2530", "muted": "#5E6875", "rule": "#D9DDE3", "paper": "#FFFFFF", "warm": "#FBFAF7",
        "contrast_accent_on_white": round(contrast(accent, "#FFFFFF"), 2),
        "contrast_white_on_header": round(contrast("#FFFFFF", header), 2),
    }
