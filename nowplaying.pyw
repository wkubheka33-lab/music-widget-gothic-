import asyncio
import colorsys
import ctypes
import io
import math
import random
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from datetime import datetime, timezone

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageOps, ImageTk
from winrt.windows.media.control import (
    GlobalSystemMediaTransportControlsSessionManager as MediaManager,
)
from winrt.windows.storage.streams import Buffer, DataReader, InputStreamOptions

# =====================================================================
#  Spotify / Windows media session (runs on a background thread)
# =====================================================================
state = {
    "found": False, "title": "", "artist": "", "playing": False,
    "art": None, "pos": 0.0, "dur": 0.0, "stamp": 0.0,
}
lock = threading.Lock()
loop = asyncio.new_event_loop()


async def get_session():
    manager = await MediaManager.request_async()
    for s in manager.get_sessions():
        if "spotify" in s.source_app_user_model_id.lower():
            return s
    return None


async def read_thumbnail(props):
    ref = props.thumbnail
    if not ref:
        return None
    stream = await ref.open_read_async()
    buf = Buffer(stream.size)
    await stream.read_async(buf, stream.size, InputStreamOptions.READ_AHEAD)
    data = bytearray(buf.length)
    DataReader.from_buffer(buf).read_bytes(data)
    return bytes(data)


async def poll():
    last_key, art = None, None
    while True:
        try:
            s = await get_session()
            if s is None:
                with lock:
                    state["found"] = False
            else:
                props = await s.try_get_media_properties_async()
                playing = s.get_playback_info().playback_status == 4
                tl = s.get_timeline_properties()
                pos = tl.position.total_seconds()
                dur = (tl.end_time - tl.start_time).total_seconds()
                if playing:  # Windows reports position as of its last update, so catch up
                    try:
                        pos += (datetime.now(timezone.utc) -
                                tl.last_updated_time).total_seconds()
                    except Exception:
                        pass

                key = (props.title, props.artist)
                if key != last_key:  # only fetch album art when the song changes
                    art = await read_thumbnail(props)
                    last_key = key

                with lock:
                    state.update(found=True, title=props.title, artist=props.artist,
                                 playing=playing, art=art, pos=pos, dur=dur,
                                 stamp=time.monotonic())
        except Exception as e:
            print("Poll error:", e)
        await asyncio.sleep(1)


def send(action):
    """Send play/pause, next or previous to Spotify."""
    async def run():
        s = await get_session()
        if s:
            await getattr(s, action)()
    asyncio.run_coroutine_threadsafe(run(), loop)


def run_loop():
    asyncio.set_event_loop(loop)
    loop.create_task(poll())
    loop.run_forever()


# =====================================================================
#  Layout
# =====================================================================
W, H = 460, 160
KEY_HEX = "#010101"           # this exact colour becomes see-through
KEY = (1, 1, 1)
PANEL = (11, 8, 14)
BONE = "#e8e0ea"
SEED = 1337                   # change for a different pattern of grit / specks

TEXT_X = 142
BAR_X0, BAR_X1, BAR_Y = 142, 404, 98
ROW_Y = 117
ART_BOX = (38, 36, 122, 124)  # x0, y0, x1, y1  (album art, lancet-arch shaped)

PANEL_PTS = [(46, 26), (430, 26), (437, 33), (437, 114), (417, 134),
             (30, 134), (24, 128), (24, 48)]
INNER_PTS = [(50, 31), (428, 31), (432, 35), (432, 112), (415, 129),
             (34, 129), (29, 124), (29, 51)]

S = 4  # supersampling for the ornament drawing


# =====================================================================
#  Ornament drawing helpers (all coordinates in 1x pixels)
# =====================================================================
def bez(p0, p1, p2, n=30):
    pts = []
    for i in range(n + 1):
        t = i / n
        pts.append(((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0],
                    (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1]))
    return pts


def bez3(p0, p1, p2, p3, n=30):
    pts = []
    for i in range(n + 1):
        t = i / n
        u = 1 - t
        pts.append((u ** 3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t ** 3 * p3[0],
                    u ** 3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t ** 3 * p3[1]))
    return pts


def line_pts(a, b, n=8):
    return [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n + 1)]


JIT = random.Random(SEED + 1)


def blade(d, pts, w0, mode="taper"):
    """Filled tapered stroke: a thorn / claw / blade.
    'leaf' is pointed at both ends, 'swoosh' is a sweeping claw that is thickest near its base."""
    n = len(pts)
    left, right = [], []
    for i, (x, y) in enumerate(pts):
        a = pts[max(i - 1, 0)]
        b = pts[min(i + 1, n - 1)]
        tx, ty = b[0] - a[0], b[1] - a[1]
        ln = math.hypot(tx, ty) or 1.0
        nx, ny = -ty / ln, tx / ln
        t = i / (n - 1)
        if mode == "taper":
            w = w0 * (1 - t) ** 0.85
        elif mode == "swoosh":
            w = w0 * math.sin(math.pi * t ** 0.55) ** 0.8
        else:
            w = w0 * math.sin(math.pi * t) ** 0.75
        if w0 > 1.1:
            w *= 1 + JIT.uniform(-0.16, 0.16)      # ragged, hand-cut edges
        left.append(((x + nx * w) * S, (y + ny * w) * S))
        right.append(((x - nx * w) * S, (y - ny * w) * S))
    d.polygon(left + right[::-1], fill=255)


def stroke(d, pts, w=1.0):
    d.line([(x * S, y * S) for x, y in pts], fill=255,
           width=max(1, int(round(w * S))), joint="curve")


def barbs(d, pts, every, length, side="both", w=0.9, sweep=0.55, shrink=0.55, start=2):
    """Hooked thorns growing off a curve, leaning towards its tip."""
    n = len(pts)
    for i in range(start, n - 2, every):
        x, y = pts[i]
        a, b = pts[i - 1], pts[i + 1]
        tx, ty = b[0] - a[0], b[1] - a[1]
        ln = math.hypot(tx, ty) or 1.0
        tx, ty = tx / ln, ty / ln
        nx, ny = -ty, tx
        t = i / (n - 1)
        length_i = length * (1 - shrink * t)
        for sgn in ((1, -1) if side == "both" else (side,)):
            dx = nx * sgn * (1 - sweep) + tx * sweep
            dy = ny * sgn * (1 - sweep) + ty * sweep
            m = math.hypot(dx, dy) or 1.0
            tip = (x + dx / m * length_i, y + dy / m * length_i)
            ctrl = (x + nx * sgn * length_i * 0.28 + tx * length_i * 0.42,
                    y + ny * sgn * length_i * 0.28 + ty * length_i * 0.42)
            blade(d, bez((x, y), ctrl, tip, 8), w)


def dot(d, x, y, r):
    d.ellipse([(x - r) * S, (y - r) * S, (x + r) * S, (y + r) * S], fill=255)


def diamond_big(d, x, y, r):
    d.polygon([(x * S, (y - r) * S), ((x + r * 0.6) * S, y * S),
               (x * S, (y + r) * S), ((x - r * 0.6) * S, y * S)], fill=255)


def dagger(d, cx, cy, up=12, down=7, arm=7, w=1.7):
    d.polygon([(cx * S, (cy - up) * S), ((cx + w) * S, (cy - 1) * S),
               (cx * S, (cy + down) * S), ((cx - w) * S, (cy - 1) * S)], fill=255)
    d.polygon([((cx - arm) * S, (cy - 3.2) * S), (cx * S, (cy - 4.6) * S),
               ((cx + arm) * S, (cy - 3.2) * S), (cx * S, (cy - 1.8) * S)], fill=255)


def sigil(dm, df, cx, cy, r=11):
    """Spiked ring with an eye in the middle."""
    df.ellipse([(cx - r) * S, (cy - r) * S, (cx + r) *
               S, (cy + r) * S], outline=255, width=S)
    for k in range(16):
        ang = math.radians(k * 22.5 - 90)
        long_spike = k % 4 == 0
        reach = r + (12 if long_spike else 5)
        a = (cx + math.cos(ang) * (r - 1), cy + math.sin(ang) * (r - 1))
        b = (cx + math.cos(ang) * reach, cy + math.sin(ang) * reach)
        blade(dm if long_spike else df, line_pts(
            a, b, 6), 1.6 if long_spike else 0.9)
    top = bez((cx - 6.5, cy), (cx, cy - 6.5), (cx + 6.5, cy), 16)
    bot = bez((cx - 6.5, cy), (cx, cy + 6.5), (cx + 6.5, cy), 16)
    dm.polygon([(x * S, y * S) for x, y in top + bot[::-1]], fill=255)
    dm.ellipse([(cx - 2.2) * S, (cy - 2.2) * S,
               (cx + 2.2) * S, (cy + 2.2) * S], fill=0)
    dot(df, cx, cy, 0.9)


def lancet_pts(x0, y0, x1, y1, shoulder=46):
    """Pointed gothic arch outline: straight sides, two curves meeting in a sharp point."""
    xm = (x0 + x1) / 2
    hw = (x1 - x0) / 2
    left = bez3((x0, y0 + shoulder), (x0, y0 + shoulder * 0.5),
                (xm - hw * 0.30, y0 + shoulder * 0.42), (xm, y0), 24)
    right = bez3((xm, y0), (xm + hw * 0.30, y0 + shoulder * 0.42),
                 (x1, y0 + shoulder * 0.5), (x1, y0 + shoulder), 24)
    return [(x0, y1)] + left + right[1:] + [(x1, y1)]


def broken_line(d, a, b, rng, w=0.7, on=(6, 16), off=(2, 6)):
    """Dashed line with random gaps: the 'worn' look."""
    total = math.hypot(b[0] - a[0], b[1] - a[1])
    ux, uy = (b[0] - a[0]) / total, (b[1] - a[1]) / total
    pos, drawing = 0.0, True
    while pos < total:
        seg = rng.uniform(*(on if drawing else off))
        end = min(total, pos + seg)
        if drawing:
            stroke(d, [(a[0] + ux * pos, a[1] + uy * pos),
                   (a[0] + ux * end, a[1] + uy * end)], w)
        pos, drawing = end, not drawing


def threshold(mask, cut=10):
    return mask.point(lambda v: 0 if v < cut else v)


# =====================================================================
#  Build the static artwork once (masks), then just recolour per song
# =====================================================================
def build_static():
    rng = random.Random(SEED)
    big = (W * S, H * S)
    main, fine, deep, panel, ghost = (Image.new("L", big, 0) for _ in range(5))
    dm, df, dd, dp = (ImageDraw.Draw(m) for m in (main, fine, deep, panel))
    ghost_d = ImageDraw.Draw(ghost)

    dp.polygon([(x * S, y * S) for x, y in PANEL_PTS], fill=255)

    # --- worn inner border (broken dashes) -----------------------------
    for i in range(len(INNER_PTS)):
        broken_line(dd, INNER_PTS[i], INNER_PTS[(i + 1) % len(INNER_PTS)], rng)

    # --- top-left: big sweeping claw + a second claw crossing it --------
    sweep = bez((160, 26), (62, 23), (3, 1), 44)
    blade(dm, sweep, 3.6, "swoosh")
    barbs(dm, sweep, every=5, length=9, side=1, w=1.0, sweep=0.6)
    claw = bez((24, 80), (6, 54), (19, 9), 36)
    blade(df, claw, 2.4, "swoosh")
    barbs(df, claw, every=6, length=6, side=-1, w=0.8, sweep=0.6)
    blade(dm, bez((38, 33), (22, 26), (6, 30), 14), 1.6)

    # --- top edge: thin line with beads, dagger, flanking leaves --------
    stroke(df, [(170, 26), (428, 26)], 0.9)
    for x in range(184, 300, 14):
        dot(df, x, 26, 1.1)
    dagger(dm, 305, 23, up=15, down=8, arm=8, w=1.9)
    blade(df, bez((300, 22), (290, 12), (272, 9), 14), 1.5)
    blade(df, bez((310, 22), (320, 12), (338, 9), 14), 1.5)
    stroke(df, [(318, 26), (428, 26)], 0.9)

    # --- top-right: blade whipping up and out --------------------------
    tr = bez((372, 26), (434, 22), (458, 1), 40)
    blade(dm, tr, 3.2, "swoosh")
    barbs(dm, tr, every=6, length=8, side=-1, w=0.9, sweep=0.6)

    # --- spire over the album-art arch ---------------------------------
    xm = (ART_BOX[0] + ART_BOX[2]) / 2
    blade(dm, line_pts((xm, ART_BOX[1] - 3), (xm, 6), 12), 1.8)
    blade(df, bez((xm - 1, ART_BOX[1] - 4), (xm - 12,
          ART_BOX[1] - 8), (xm - 26, ART_BOX[1] - 22), 16), 1.4)
    blade(df, bez((xm + 1, ART_BOX[1] - 4), (xm + 12,
          ART_BOX[1] - 8), (xm + 26, ART_BOX[1] - 22), 16), 1.4)
    diamond_big(df, xm, 14, 2.6)

    # --- art frame: double lancet outline ------------------------------
    inner = lancet_pts(ART_BOX[0] - 2, ART_BOX[1] - 2,
                       ART_BOX[2] + 2, ART_BOX[3] + 2)
    outer = lancet_pts(ART_BOX[0] - 6, ART_BOX[1] - 6,
                       ART_BOX[2] + 6, ART_BOX[3] + 6, 38)
    stroke(dm, inner + [inner[0]], 1.1)
    stroke(df, outer + [outer[0]], 0.7)
    for px, py in ((ART_BOX[0] - 6, ART_BOX[3] + 6), (ART_BOX[2] + 6, ART_BOX[3] + 6)):
        diamond_big(dm, px, py, 3.2)

    # --- left edge claws ----------------------------------------------
    blade(dm, bez((24, 96), (12, 108), (3, 132), 24), 2.0)
    blade(df, bez((24, 112), (14, 124), (10, 146), 20), 1.5)
    blade(df, bez((24, 60), (14, 62), (4, 74), 14), 1.3)

    # --- right edge: spikes pointing out ------------------------------
    for y, ln_, lift in ((50, 14, -5), (66, 22, -8), (82, 13, -3), (96, 18, -6)):
        blade(dm if ln_ > 16 else df, bez((437, y), (437 + ln_ *
              0.6, y + lift * 0.2), (437 + ln_, y + lift), 14), 1.6)
    stroke(df, [(437, 40), (437, 108)], 0.9)

    # --- bottom edge: tick line + pendant thorns ----------------------
    stroke(df, [(46, 134), (330, 134)], 0.9)
    for x in range(52, 330, 10):
        stroke(dd, [(x, 134), (x, 137 if (x // 10) % 3 else 140)], 0.7)
    for x, ln_, lean in ((70, 17, -4), (92, 10, 3), (118, 22, -6), (214, 14, 4),
                         (236, 24, -3), (258, 11, 5), (284, 18, -5)):
        t = bez((x, 134), (x + lean * 0.2, 134 + ln_ * 0.5),
                (x + lean, 134 + ln_), 14)
        blade(dm if ln_ > 15 else df, t, 1.7)

    # --- title divider + progress track -------------------------------
    stroke(dd, [(TEXT_X + 8, 62), (TEXT_X + 262, 62)], 0.8)
    diamond_big(dm, TEXT_X + 2, 62, 3.4)
    blade(df, bez((TEXT_X + 262, 62), (TEXT_X + 275, 59), (TEXT_X + 285, 50), 12), 1.2)
    blade(df, bez((TEXT_X + 262, 62), (TEXT_X + 275, 65), (TEXT_X + 285, 74), 12), 1.2)
    stroke(dd, [(BAR_X0, BAR_Y), (BAR_X1, BAR_Y)], 0.9)
    for i, x in enumerate(range(BAR_X0, BAR_X1 + 1, 13)):
        long_tick = i % 5 == 0
        stroke(df if long_tick else dd, [(x, BAR_Y - (5 if long_tick else 3)),
                                         (x, BAR_Y + (5 if long_tick else 3))], 0.7)

    # --- long hairline flourishes with beads (the thin filigree) -------
    h1 = bez3((418, 140), (350, 158), (270, 150), (190, 152), 40)
    stroke(df, h1, 0.6)
    for i in range(6, 40, 7):
        dot(df, h1[i][0], h1[i][1], 1.2)
    dagger(df, 186, 152, up=3, down=3, arm=3, w=0.9)
    h2 = bez3((36, 24), (20, 10), (60, 2), (96, 6), 30)
    stroke(df, h2, 0.6)
    dot(df, 96, 6, 1.4)
    h3 = bez3((437, 70), (452, 90), (456, 112), (446, 132), 30)
    stroke(df, h3, 0.6)
    for i in (8, 16, 24):
        dot(df, h3[i][0], h3[i][1], 1.1)

    # --- hatch marks ---------------------------------------------------
    for hx, hy in ((6, 36), (448, 40), (38, 146), (352, 146)):
        for k in range(5):
            stroke(df, [(hx + k * 3, hy), (hx + k * 3 + 6, hy - 9)], 0.6)

    # --- ghost flourishes behind the text (very faint) ----------------
    gw1 = bez3((432, 126), (392, 100), (372, 60), (318, 30), 40)
    blade(ghost_d, gw1, 3.0, "swoosh")
    gw2 = bez3((432, 126), (410, 86), (404, 56), (380, 30), 40)
    blade(ghost_d, gw2, 2.2, "swoosh")
    barbs(ghost_d, gw1, every=6, length=10, side=1, w=1.0, sweep=0.6)

    # --- sigil filling the cut corner ---------------------------------
    sigil(dm, df, 430, 130, 10)

    # --- grit: scratches inside, sparks outside -----------------------
    small_panel = panel.resize((W, H), Image.Resampling.LANCZOS)
    near = small_panel.filter(ImageFilter.MaxFilter(33))
    for _ in range(34):
        x, y = rng.uniform(26, 435), rng.uniform(28, 132)
        ang, ln_ = rng.uniform(0, math.pi), rng.uniform(5, 16)
        stroke(dd, [(x, y), (x + math.cos(ang) *
               ln_, y + math.sin(ang) * ln_)], 0.6)
    placed = 0
    while placed < 150:
        x, y = rng.uniform(0, W), rng.uniform(0, H)
        inside = small_panel.getpixel((int(x), int(y))) > 128
        if inside:
            dot(dd, x, y, rng.uniform(0.4, 1.0))
            placed += 1
        elif near.getpixel((int(x), int(y))) > 128:
            dot(df, x, y, rng.uniform(0.4, 1.1))
            placed += 1

    # --- lancet mask for the album art --------------------------------
    ax0, ay0, ax1, ay1 = ART_BOX
    lan = Image.new("L", ((ax1 - ax0) * S, (ay1 - ay0) * S), 0)
    ImageDraw.Draw(lan).polygon([((x - ax0) * S, (y - ay0) * S)
                                 for x, y in lancet_pts(*ART_BOX)], fill=255)
    lan = lan.resize((ax1 - ax0, ay1 - ay0), Image.Resampling.LANCZOS)

    def down(m):
        return threshold(m.resize((W, H), Image.Resampling.LANCZOS))

    m_main, m_fine, m_deep, m_panel = down(
        main), down(fine), down(deep), down(panel)
    m_ghost = down(ghost).point(lambda v: int(v * 0.30))

    # torn panel edge
    soft = m_panel.filter(ImageFilter.GaussianBlur(2.0))
    jag = ImageChops.add(soft, Image.effect_noise((W, H), 46), 1, -128)
    m_panel = jag.point(lambda v: 255 if v > 128 else 0).filter(
        ImageFilter.GaussianBlur(0.6))
    m_panel = threshold(m_panel)

    # worn look: eat small clumps out of the ornaments
    def wear(mask, share):
        noise = Image.effect_noise((W, H), 64).filter(
            ImageFilter.GaussianBlur(0.8))
        hist, cut, acc = noise.histogram(), 255, 0
        while cut > 0 and acc < share * W * H:
            acc += hist[cut]
            cut -= 1
        holes = noise.point(lambda v: 255 if v > cut else 0)
        return ImageChops.subtract(mask, holes)

    m_main = wear(m_main, 0.05)
    m_fine = wear(m_fine, 0.09)

    # panel with a little film grain
    tex = Image.new("RGB", (W, H), PANEL)
    grain = Image.effect_noise((W, H), 26).point(
        lambda v: max(0, v - 120) // 3)
    tex = ImageChops.add(tex, Image.merge("RGB", (grain, grain, grain)))
    base = Image.new("RGB", (W, H), KEY)
    base.paste(tex, mask=m_panel)

    # soft glow, kept inside the panel so nothing bleeds onto the desktop
    glow = m_main.filter(ImageFilter.GaussianBlur(3.4)
                         ).point(lambda v: int(v * 0.40))
    glow = ImageChops.multiply(glow, m_panel)

    return dict(base=base, main=m_main, fine=m_fine, deep=m_deep, ghost=m_ghost, glow=glow, lancet=lan)


# =====================================================================
#  Colours pulled from the album cover
# =====================================================================
def mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def hexc(c):
    return "#%02x%02x%02x" % tuple(c)


def make_palette(accent):
    light = mix(accent, (255, 255, 255), 0.55)
    return {
        "accent": accent,
        "light": light,
        "deep": mix(accent, (0, 0, 0), 0.62),
        "mute": mix(light, (105, 100, 118), 0.5),
    }


# blood red, used until a cover loads
DEFAULT_PAL = make_palette((196, 32, 59))
# for black & white / greyscale covers
SILVER_PAL = make_palette((205, 198, 214))


def palette_from_art(data):
    try:
        img = Image.open(io.BytesIO(data)).convert("RGB").resize((48, 48))
    except Exception:
        return DEFAULT_PAL
    bins = [[0.0, 0.0, 0.0, 0.0]
            for _ in range(24)]  # weight, hue*w, sat*w, val*w
    total = 0.0
    for r, g, b in img.getdata():
        h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        if v < 0.2:
            continue
        w = s * s * (0.4 + v)
        total += w
        k = min(int(h * 24), 23)
        bins[k][0] += w
        bins[k][1] += h * w
        bins[k][2] += s * w
        bins[k][3] += v * w
    if total / 2304 < 0.03:  # basically greyscale
        return SILVER_PAL
    best = max(range(24), key=lambda k: bins[k][0] + 0.5 *
               (bins[(k - 1) % 24][0] + bins[(k + 1) % 24][0]))
    wgt, hw, sw, vw = bins[best]
    h, s, v = hw / wgt, sw / wgt, vw / wgt
    r, g, b = colorsys.hsv_to_rgb(h, min(1.0, max(s, 0.62)), max(v, 0.82))
    return make_palette((int(r * 255), int(g * 255), int(b * 255)))


# =====================================================================
#  UI
# =====================================================================
def fmt(seconds):
    seconds = max(0, int(seconds))
    return f"{seconds // 60}:{seconds % 60:02d}"


def shorten(text, n):
    return text if len(text) <= n else text[: n - 1] + "…"


def pick(families, *names):
    for n in names:
        if n in families:
            return n
    return "Georgia"


def diamond(x, y, r):
    return [x, y - r, x + r * 0.75, y, x, y + r, x - r * 0.75, y]


class Widget:
    def __init__(self, root):
        self.root = root
        self.gfx = build_static()
        self.pal = DEFAULT_PAL
        self.last_key = None
        self.photo = None
        self.dragging = False
        self.dx = self.dy = 0
        self.hover = None
        self.is_playing = None

        root.overrideredirect(True)
        root.configure(bg=KEY_HEX)
        # everything outside the artwork is see-through
        root.attributes("-transparentcolor", KEY_HEX)
        root.geometry(f"{W}x{H}+100+100")
        root.withdraw()                                  # hidden until Spotify shows up
        self.hidden = True

        families = set(tkfont.families())
        title_font = pick(families, "Cinzel", "Cinzel Decorative",
                          "Palatino Linotype", "Georgia")
        body_font = pick(families, "IM Fell English",
                         "Palatino Linotype", "Georgia")

        c = self.canvas = tk.Canvas(
            root, width=W, height=H, bg=KEY_HEX, highlightthickness=0, bd=0)
        c.pack()

        self.bg_item = c.create_image(0, 0, anchor="nw")
        self.title_item = c.create_text(TEXT_X, 47, anchor="w", fill=BONE,
                                        font=(title_font, 12, "bold"), text="")
        self.artist_item = c.create_text(TEXT_X, 76, anchor="w", fill="#8a7f96",
                                         font=(body_font, 10, "italic"), text="")
        self.time_item = c.create_text(TEXT_X, ROW_Y, anchor="w", fill="#8a7f96",
                                       font=(body_font, 9), text="0:00 / 0:00")

        # progress: a blade that grows along the track, with a diamond at the tip
        self.fill = c.create_polygon(
            0, 0, 0, 0, 0, 0, fill="#c4203b", outline="")
        self.head = c.create_polygon(
            0, 0, 0, 0, 0, 0, 0, 0, fill="#ffffff", outline="")

        # controls drawn as sharp glyphs
        self.buttons = []
        self.add_button((330, ROW_Y), "prev", lambda: send("try_skip_previous_async"),
                        [[(-7, -7), (-5, -7), (-5, 7), (-7, 7)],
                         [(8, -7), (-5, 0), (8, 7), (4, 0)]])
        self.play_btn = self.add_button((360, ROW_Y), "play", lambda: send("try_toggle_play_pause_async"),
                                        [[(-5, -8), (9, 0), (-5, 8), (-2, 0)]])
        self.pause_items = self.add_glyph(self.play_btn, [[(-4, -8), (-2, -4), (-2, 4), (-4, 8), (-6, 4), (-6, -4)],
                                                          [(5, -8), (7, -4), (7, 4), (5, 8), (3, 4), (3, -4)]])
        self.add_button((390, ROW_Y), "next", lambda: send("try_skip_next_async"),
                        [[(7, -7), (5, -7), (5, 7), (7, 7)],
                         [(-8, -7), (5, 0), (-8, 7), (-4, 0)]])
        # dagger = close
        self.add_button((420, 44), "close", root.destroy,
                        [[(0, -10), (2, -3), (0, 11), (-2, -3)],
                         [(-6.5, -3.5), (0, -5.5), (6.5, -3.5), (0, -1.8)]], hit=(11, 13))

        c.bind("<ButtonPress-1>", self.on_press)
        c.bind("<B1-Motion>", self.on_drag)
        c.bind("<Motion>", self.on_motion)
        c.bind("<Leave>", lambda e: self.set_hover(None))

        self.apply_palette(DEFAULT_PAL, None)
        self.set_playing(False)
        self.refresh()

    def send_to_back(self):
        """Keep the widget at the bottom of the window stack so other apps cover it."""
        try:
            user32 = ctypes.windll.user32
            hwnd = user32.GetParent(
                self.root.winfo_id()) or self.root.winfo_id()
            # HWND_BOTTOM, no move/size/activate
            user32.SetWindowPos(hwnd, 1, 0, 0, 0, 0, 0x0013)
        except Exception:
            pass

    # ----- buttons -----
    def add_button(self, center, name, action, polys, hit=(14, 13)):
        x, y = center
        b = {"name": name, "action": action, "center": center, "items": [],
             "rect": (x - hit[0], y - hit[1], x + hit[0], y + hit[1])}
        self.buttons.append(b)
        self.add_glyph(b, polys)
        return b

    def add_glyph(self, b, polys):
        x, y = b["center"]
        items = []
        for poly in polys:
            flat = [v for px, py in poly for v in (x + px, y + py)]
            item = self.canvas.create_polygon(flat, fill="#cccccc", outline="")
            b["items"].append(item)
            items.append(item)
        return items

    def set_playing(self, playing):
        self.is_playing = playing
        for item in self.play_btn["items"]:
            is_pause_glyph = item in self.pause_items
            self.canvas.itemconfig(
                item, state="normal" if is_pause_glyph == playing else "hidden")

    def color_buttons(self):
        for b in self.buttons:
            col = hexc(self.pal["accent"]) if b is self.hover else (
                hexc(self.pal["mute"]) if b["name"] == "close" else hexc(self.pal["light"]))
            for item in b["items"]:
                self.canvas.itemconfig(item, fill=col)

    def hit(self, x, y):
        for b in self.buttons:
            x0, y0, x1, y1 = b["rect"]
            if x0 <= x <= x1 and y0 <= y <= y1:
                return b
        return None

    def set_hover(self, b):
        if b is not self.hover:
            self.hover = b
            self.canvas.config(cursor="hand2" if b else "")
            self.color_buttons()

    def on_motion(self, e):
        self.set_hover(self.hit(e.x, e.y))

    def on_press(self, e):
        b = self.hit(e.x, e.y)
        if b:
            self.dragging = False
            b["action"]()
            self.send_to_back()
        else:
            self.dragging = True
            self.dx, self.dy = e.x, e.y

    def on_drag(self, e):
        if self.dragging:
            self.root.geometry(f"+{e.x_root - self.dx}+{e.y_root - self.dy}")

    # ----- colour / artwork -----
    def apply_palette(self, pal, art_bytes):
        self.pal = pal
        g = self.gfx
        img = g["base"].copy()
        if art_bytes:
            try:
                ax0, ay0, ax1, ay1 = ART_BOX
                art = Image.open(io.BytesIO(art_bytes)).convert("RGB")
                art = ImageOps.fit(art, (ax1 - ax0, ay1 - ay0))
                art = ImageEnhance.Contrast(art).enhance(1.08)
                art = ImageEnhance.Brightness(art).enhance(0.9)
                img.paste(art, (ax0, ay0), g["lancet"])
            except Exception as e:
                print("Art error:", e)
        img.paste(pal["accent"], mask=g["glow"])
        img.paste(pal["deep"], mask=g["ghost"])
        img.paste(pal["deep"], mask=g["deep"])
        img.paste(pal["accent"], mask=g["main"])
        img.paste(pal["light"], mask=g["fine"])
        self.photo = ImageTk.PhotoImage(img)
        self.canvas.itemconfig(self.bg_item, image=self.photo)

        c = self.canvas
        c.itemconfig(self.artist_item, fill=hexc(pal["mute"]))
        c.itemconfig(self.time_item, fill=hexc(pal["mute"]))
        c.itemconfig(self.fill, fill=hexc(pal["accent"]))
        c.itemconfig(self.head, fill=hexc(pal["light"]))
        self.color_buttons()

    def set_progress(self, frac):
        frac = min(max(frac, 0), 1)
        x = BAR_X0 + (BAR_X1 - BAR_X0) * frac
        y = BAR_Y
        base = max(x - 9, BAR_X0)
        self.canvas.coords(self.fill, BAR_X0, y - 1.6, base,
                           y - 1.6, x + 2, y, base, y + 1.6, BAR_X0, y + 1.6)
        self.canvas.coords(self.head, *diamond(x, y, 5))

    # ----- main update loop -----
    def refresh(self):
        with lock:
            s = dict(state)
        c = self.canvas

        if s["found"] and self.hidden:
            self.root.deiconify()
            self.hidden = False
        elif not s["found"] and not self.hidden:
            self.root.withdraw()
            self.hidden = True

        if not self.hidden:
            self.send_to_back()

        if s["found"]:
            key = (s["title"], s["artist"])
            if key != self.last_key:
                self.last_key = key
                pal = palette_from_art(s["art"]) if s["art"] else DEFAULT_PAL
                self.apply_palette(pal, s["art"])
                c.itemconfig(self.title_item, text=shorten(s["title"], 24))
                c.itemconfig(self.artist_item, text=shorten(s["artist"], 34))

            if s["playing"] != self.is_playing:
                self.set_playing(s["playing"])

            pos = s["pos"] + (time.monotonic() - s["stamp"]
                              if s["playing"] else 0)
            if s["dur"] > 0:
                pos = min(pos, s["dur"])
                self.set_progress(pos / s["dur"])
            else:
                self.set_progress(0)
            c.itemconfig(self.time_item, text=f"{fmt(pos)} / {fmt(s['dur'])}")
        else:
            self.last_key = None

        self.root.after(250, self.refresh)


if __name__ == "__main__":
    threading.Thread(target=run_loop, daemon=True).start()
    root = tk.Tk()
    Widget(root)
    root.mainloop()
