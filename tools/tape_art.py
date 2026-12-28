#!/usr/bin/env python3
"""The Tape page's art (docs/modules/tape.md): the drawing code of the approved mock, shared by tools/preview/preview_tape.py (the full mock frames) and by the
build (the installed images, `images()`; tools/mod_icons.py puts them in the tree and assets/icons/png keeps the generated files).

The page is LANDSCAPE, 480 x 320 (W x H); the panel is portrait 320 x 480, so the landscape picture is turned 90 degrees clockwise onto the framebuffer:
landscape pixel (x, y) is the framebuffer pixel (column 319 - y, row x) (`rot`). The images are made in landscape and turned once here; patch/tape.c
works in framebuffer pixels (offsets.inc TP_*; test/pod/tape.py checks the numbers).

Layers (the page composes them at run time, patch/tape.c). Shared by every theme: tape_top, tape_screw, tape_tex. One a theme (<name>_<theme>, THEME_NAMES): tape_shell, tape_hubs, tape_marks.
  tape_shell_*  320 x 480, opaque (RGBA, alpha 255): the whole cassette (shell, screws, label paper and band, ruled lines, the panel, the holes, the clear window, the
                direction arrow) but no text, no marks, no tape, no gear rings, no hubs, no scale.
  tape_tex      320 x 480 (RGBA): the grain's amplitude (green) and the knurl's strength (red) the page lays on the shell when it opens (`finish`): tape_shell_* is smooth.
  tape_top      the window overlay (TOP_RECT, turned: 74 x 280, RGBA): the holes' gear rings and lips, the clear window's scale and bevel. Drawn over the tape packs.
  tape_hubs_*   the reel hub turned in 5 degree steps (6 teeth: 12 frames), each HUB_PX x HUB_PX turned with the picture, stacked: HUB_PX x 12 * HUB_PX, RGBA, in the theme's hub colour.
  tape_marks_*  the label's printed marks, MARK_PX x MARK_PX each, stacked: play, pause, repeat. RGBA, in the theme's band ink.
  tape_screw    the close screw pressed (the top left one), MARK_PX x MARK_PX: darker, its slot turned 45 degrees.
Text is not in any image: the page draws it with the device font (the glyph alpha blended in turned, as Cover Flow's landscape captions).
Shapes are drawn at K x and reduced. Deterministic (fixed seeds).
"""
import math, os
from PIL import Image, ImageChops, ImageDraw, ImageFilter

W, H, K = 480, 320, 3            # landscape screen; supersampling factor of the shape layer
CASS = (4, 4, 476, 316)          # the cassette (472 x 312, 4 px uniform bezel for the 480 x 320 3:2 panel)
LABEL = (37, 37, 443, 220)       # centred on x 240 like the cassette, the panel, the window and the reels: 33 px of shell each side
PANEL = (94, 109, 386, 185)      # the black inner panel
CLEAR = (184, 115, 296, 179)     # the clear window between the reel holes
BG = (0x11, 0x11, 0x12)
GOLD = (0xD9, 0xB2, 0x5E)
TOP_RECT = (100, 110, 380, 184)  # the window overlay's rectangle (landscape): holes with their rings, the clear window
MARK_PX = 26                     # a printed mark's cell
PLAY_AT, REPEAT_AT = (423, 128), (423, 166)   # the marks' centres on the band
ARROW_AT = (179, 206)
SCREW_AT = (22, 22)              # the top left screw (landscape): the close button; its pressed look is tape_screw
CLOSE_RECT = (0, 0, 50, 50)      # its touch area (landscape, x0, y0, x1, y1 exclusive): 50 x 50 around the screw
PRESSED = dict(dim=0.4, turn=45)
SCREWS = ((22, 22), (458, 22), (22, 298), (458, 298), (240, 259))   # four corners and the bottom centre
SCREW_TURN = {(458, 22): 52, (22, 298): -28, (458, 298): 17, (240, 259): 71}   # each screw's slot angle (degrees); the close screw stays at 0, its pressed look turns it 45

# ---- the tape ----------------------------------------------------------------------------------------------------------
HUB_R, HOLE_R, PACK_MIN, PACK_MAX = 27, 28, 16, 66   # px: hub, reel hole, empty-reel and full-reel tape pack
HUB_PX = 56                                          # full-size Walkman 6-tooth + 3-spoke hub sprite cell (24 frames of 5 deg)
HUB_BIG_PX, HUB_BIG_FRAMES = 56, 12                    # crisp concept-style 6-tooth hub, 12 frames of 5 deg
STYLE_LABEL, STYLE_LABEL_R = (34, 35, 446, 227), 5   # full-recess label bounds with a cover (412 x 192, r 5)
PRINT_STRIP, PRINT_TOP, PRINT_FADE = (97, 197), 138, 12  # the sharp strip of the cover (100 px, centred on REEL_Y) with 12 px top/bottom smoothstep feather
PRINT_FADE_LUT = (1, 11, 29, 52, 81, 112, 143, 174, 203, 226, 244, 254)
STAMP_WIN = (170, 113, 310, 180)                     # full-height concave window between top/bottom glass rims
STAMP_BOSS_R = 49                                    # exact outer radius of v3's circular molded frosted bosses
STAMP_ARROW_Y = 212                                  # direction arrow vertical centre with a cover
PLAY_CENTER_Y = 134                                  # Play/Pause mark top y when centred on the reel axis (y 147) (a cover, without Repeat)
STYLE_PACK = ((0x34, 0x24, 0x1A), (0x6E, 0x52, 0x3E))  # warm espresso-walnut magnetic tape pack visible inside the smoked window
REEL_CX, REEL_CY = (138, 342), 147                   # supply (left), take-up (right)
TEETH, SPRITES = 6, 24                               # the ring has 6 teeth (60 degrees), the drive 3 spokes (120): the picture repeats every 120 degrees, 24 frames of 5

THEMES = {   # the user's choice (Settings > Now Playing > Theme, saved as the index in THEME_NAMES); more themes can be added as data
    'normal': dict(shell=(0x3A, 0x3D, 0x42), paper=((0xF3, 0xF1, 0xE8), (0xE6, 0xE3, 0xD7)), ink=(0x1B, 0x1F, 0x2A), sub=(0x4A, 0x52, 0x62),
                   band=(0x3C, 0x78, 0xBE), band_ink=(255, 255, 255), print=(0x3C, 0x78, 0xBE), hub=(0xE9, 0xE7, 0xDF),
                   hub_3d=((0xF6, 0xF3, 0xEA), (0xD6, 0xD2, 0xC6), (0x82, 0x7E, 0x76), (0xEE, 0xF0, 0xF4), (0x6E, 0x72, 0x78)),
                   model='TYPE I NORMAL', spec='NORMAL BIAS · 120µs EQ', pack=((0x22, 0x15, 0x0E), (0x6C, 0x4F, 0x38)), rule_a=0.20, tone_mix=0.30),
    'chrome': dict(shell=(0x24, 0x27, 0x2C), paper=((0xDF, 0xE2, 0xE6), (0xC4, 0xC8, 0xCE)), ink=(0x12, 0x14, 0x18), sub=(0x3A, 0x3E, 0x48),
                   band=(0xC0, 0x3A, 0x3A), band_ink=(255, 255, 255), print=(0xC0, 0x3A, 0x3A), hub=(0xD6, 0xDA, 0xDF),
                   hub_3d=((0xEC, 0xF0, 0xF6), (0xBA, 0xC0, 0xCA), (0x5C, 0x62, 0x6C), (0xEC, 0xF0, 0xF6), (0x62, 0x68, 0x72)),
                   model='TYPE II CHROME', spec='HIGH BIAS · 70µs EQ', pack=((0x1A, 0x14, 0x12), (0x5A, 0x4C, 0x46)), rule_a=0.25, tone_mix=0.30),
    'metal': dict(shell=(0x1E, 0x18, 0x12), paper=((0x26, 0x20, 0x18), (0x16, 0x12, 0x0D)), ink=GOLD, sub=(0xA8, 0x88, 0x48),
                  band=(0x2A, 0x24, 0x1A), band_ink=GOLD, print=GOLD, hub=(0xDD, 0xD6, 0xC4),
                  hub_3d=((0xF6, 0xE0, 0xA2), (0xD4, 0xAE, 0x5C), (0x74, 0x58, 0x26), (0xF0, 0xDC, 0xA0), (0x6C, 0x56, 0x2C)),
                  model='TYPE IV METAL', spec='METAL BIAS · 70µs EQ', pack=((0x12, 0x12, 0x15), (0x50, 0x50, 0x58)), rule_a=0.30, tone_mix=0.0),
}

# ---- the text, landscape (x, the line's vertical middle, px, colour key, anchor) and the rectangle each field may touch -------------------------
# The rectangle is what the page restores from the shell before it draws the field again and clips the glyphs to (ruled lines inside it are restored with it); the
# rectangles of the fields on the label do not overlap, so a field redrawn never wipes a neighbour's glyphs (a descender may reach the line below its own).
TEXT = {
    'title':  dict(x=47,  y=49,  px=22, colour='ink',        anchor='l', room=388, rect=(43, 37, 439, 62)),
    'artist': dict(x=47,  y=70,  px=16, colour='ink',        anchor='l', room=262, rect=(43, 62, 311, 83)),
    'spec':   dict(x=435, y=70,  px=11, colour='print',      anchor='r', room=124, rect=(311, 62, 439, 83)),   # the tape's bias and equalisation, printed at the right end of the artist's line
    'album':  dict(x=47,  y=89,  px=13, colour='sub',        anchor='l', room=190, rect=(43, 83, 243, 99)),
    'times':  dict(x=435, y=89,  px=12, colour='sub',        anchor='r', room=100, rect=(325, 83, 439, 99)),
    'big':    dict(x=65,  y=146, px=54, colour='band_ink',   anchor='m', room=400, rect=(39, 112, 97, 182), bold=True),
    'model':  dict(x=47,  y=206, px=12, colour='print',      anchor='l', room=130, rect=(41, 195, 175, 218)),   # the fine print: type and grade, small, in the print's mid tone
    'status': dict(x=435, y=206, px=12, colour='sub',        anchor='r', room=212, rect=(219, 195, 441, 219)),
    'badge':  dict(x=58,  y=248, px=11, colour='badge_ink',  anchor='m', room=44,  rect=(33, 237, 85, 261), bold=True),   # the sticker on the shell (tape_badge under the text): HI-RES or DSD, nothing for other tracks
}
BADGE_AT, BADGE_W, BADGE_H = (33, 237), 52, 24   # the sticker's cell (landscape): the badge field's rectangle
BADGE_INK = (0x2A, 0x1C, 0x08)
BADGE_TEXT = ('', 'HI-RES', 'DSD')
STATUS_W = 212   # the room right of the direction arrow on the strip below the band

def S(v): return int(round(v * K))

def box(b): return tuple(S(v) for v in b)

def mix(a, b, t): return tuple(int(x + (y - x) * t) for x, y in zip(a, b))

def vgrad(size, top, bot):
    """A vertical gradient image (size in supersampled px)."""
    g = Image.new('RGBA', size); d = ImageDraw.Draw(g)
    for y in range(size[1]): d.line((0, y, size[0], y), fill=mix(top, bot, y / max(1, size[1] - 1)) + (255,))
    return g

# ---- masks, bevels, texture -------------------------------------------------------------------------------------------------
def rr_mask(size, b, r):
    m = Image.new('L', size, 0); x0, y0, x1, y1 = box(b)
    ImageDraw.Draw(m).rounded_rectangle((x0, y0, x1 - 1, y1 - 1), S(r), fill=255); return m

def poly_mask(size, pts):
    m = Image.new('L', size, 0); ImageDraw.Draw(m).polygon([(S(x), S(y)) for x, y in pts], fill=255); return m

def fill_mask(im, m, rgb, a=255):
    """Paint rgb through the mask m (scaled by a)."""
    if a < 255: m = m.point(lambda v: v * a // 255)
    im.paste(Image.new('RGBA', im.size, rgb + (255,)), (0, 0), m)

def gradient_in(im, m, b, top, bot):
    g = Image.new('RGBA', im.size); x0, y0, x1, y1 = box(b); g.paste(vgrad((x1 - x0, y1 - y0), top, bot), (x0, y0)); im.paste(g, (0, 0), m)

def bevel(im, m, light, dark, w=1.6, raised=True, a=190):
    """A moulded edge from the light at the top left: the mask's top-left rim in `light`, its bottom-right rim in `dark` (swapped if recessed)."""
    o = S(w)
    lt = ImageChops.subtract(m, ImageChops.offset(m, o, o)); db = ImageChops.subtract(m, ImageChops.offset(m, -o, -o))
    if not raised: lt, db = db, lt
    fill_mask(im, lt, light, a); fill_mask(im, db, dark, a)

_FLAT = [None]
def noise(seed, amp):
    """Where a surface takes grain of amplitude amp (alpha, of 255; seed names the surface). The grain itself is not drawn here: it is noise no PNG packs (it was two thirds of
    each shell picture), so the page adds it at 1:1 when it opens (`finish`, patch/tape.c tp_finish) by the amplitude tape_tex holds. This layer is clear, or, while shell_parts
    measures that amplitude, a flat white or black of alpha amp (_FLAT)."""
    c = _FLAT[0]
    return Image.new('RGBA', (W * K, H * K), (0, 0, 0, 0) if c is None else (c, c, c, amp))

def overlay(im, layer, m):
    l = layer.copy(); l.putalpha(ImageChops.multiply(l.getchannel('A'), m)); im.alpha_composite(l)

def glow_shadow(im, m, dx, dy, blur, a):
    sh = Image.new('L', im.size, 0); sh.paste(ImageChops.offset(m, S(dx), S(dy)))
    sh = sh.filter(ImageFilter.GaussianBlur(S(blur))).point(lambda v: v * a // 255); fill_mask(im, sh, (0, 0, 0))

# ---- the reels ---------------------------------------------------------------------------------------------------------
def pack_radii(p):
    """(supply, take-up) pack radii at position fraction p; the tape area (r^2) is conserved."""
    p = min(1.0, max(0.0, p)); tot = PACK_MAX ** 2 + PACK_MIN ** 2
    take2 = PACK_MIN ** 2 + (PACK_MAX ** 2 - PACK_MIN ** 2) * p
    return math.sqrt(tot - take2), math.sqrt(take2)

def sprite_index(angle):
    """Which of the 24 pre-rendered frames shows a reel turned by `angle` degrees (the picture repeats every 120: the ring's 6 teeth every 60, the drive's 3 spokes every 120)."""
    return int((angle % (360 / 3)) // (360 / 3 / SPRITES)) % SPRITES

_SPRITES = {}
def hub_sprite(angle, pal):
    """Full-size 56 x 56 Walkman 3D 6-tooth + 3-spoke hub (1:1 RGBA, rendered at 3x and downsampled), quantised to 5 degree steps (24 frames, 120 degree cycle)."""
    i = sprite_index(angle)
    key = (i, pal)
    if key in _SPRITES: return _SPRITES[key]
    hub_hi, hub_mid, hub_lo, sp_hi, sp_lo = pal
    def lerp(a, b, t):
        t = 0.0 if t < 0.0 else 1.0 if t > 1.0 else t
        return (int(round(a[0] + (b[0] - a[0]) * t)), int(round(a[1] + (b[1] - a[1]) * t)), int(round(a[2] + (b[2] - a[2]) * t)))
    sz = HUB_PX * K; cx = cy = sz / 2.0
    im = Image.new('RGBA', (sz, sz), (0, 0, 0, 0)); px = im.load()
    ang0 = math.radians(i * (360 / 3 / SPRITES))
    r_max, r_out, r_col, r_val, r_tip = 27.6 * K, 25.4 * K, 21.6 * K, 19.8 * K, 15.0 * K
    r_cup, r_spk, r_pin, r_hole = 11.4 * K, 8.4 * K, 3.6 * K, 1.6 * K
    pi3, pi6, tau3 = math.pi / 3, math.pi / 6, 2 * math.pi / 3
    for y in range(sz):
        dy = y + 0.5 - cy
        for x in range(sz):
            dx = x + 0.5 - cx; r = math.hypot(dx, dy)
            if r > r_max: continue
            lit = (-dx * 0.7071 - dy * 0.7071) / (r if r > 1.0 else 1.0)
            theta = math.atan2(dy, dx) - ang0
            a6 = (theta % pi3) - pi6
            if r >= r_out:
                t = (r - r_out) / (r_max - r_out)
                col = lerp(lerp((16, 16, 18), hub_lo, 1.0 - 0.75 * t), hub_mid, max(0.0, 0.26 + 0.20 * lit))
                px[x, y] = col + (int(255 * max(0.0, min(1.0, (r_max - r) / K))),)
            elif r >= r_col:
                t = (r - r_col) / (r_out - r_col)
                a6_rib = ((theta + pi6) % pi3) - pi6
                sh = 0.52 + 0.34 * lit + 0.20 * math.sin(t * math.pi)
                if abs(a6_rib) < 0.055 and 0.18 < t < 0.85: sh += 0.10
                if t < 0.16: sh += 0.12 * (0.5 + 0.5 * lit)
                px[x, y] = lerp(hub_lo, hub_hi, sh) + (255,)
            elif r >= r_val:
                px[x, y] = lerp(hub_lo, hub_mid, 0.35 + 0.26 * lit) + (255,)
            elif r >= r_tip and abs(a6) < 0.16:
                edge = 1.0 - abs(a6) / 0.16; tr = (r - r_tip) / (r_val - r_tip)
                px[x, y] = lerp(hub_lo, hub_hi, 0.54 + 0.32 * lit + 0.16 * edge - 0.08 * (1.0 - tr)) + (255,)
            else:
                a3 = ((theta + pi6) % tau3) - pi3
                if r < r_spk and r >= r_hole and (abs(a3) < (0.14 if r > 4.5 * K else 0.24) or r < r_pin):
                    sh = (0.55 + 0.30 * lit + 0.15 * math.sin((r - r_hole) / (r_pin - r_hole) * math.pi)) if r < r_pin else (0.58 + 0.30 * lit + 0.14 * (1.0 - abs(a3) / 0.14))
                    px[x, y] = lerp(sp_lo, sp_hi, sh) + (255,)
                elif r < r_hole:
                    px[x, y] = (14, 14, 16, 255)
                elif abs(r - r_cup) < 1.2 * K:
                    v = int(28 + 14 * (0.5 + 0.5 * lit)); px[x, y] = (v, v, v + 2, 255)
                elif r < r_cup:
                    v = int(17 + 7 * (0.5 + 0.5 * lit)); px[x, y] = (v, v, v + 1, 255)
                else:
                    v = int(9 + 6 * (0.5 + 0.5 * lit) * max(0.0, (r - r_cup) / (r_val - r_cup))); px[x, y] = (v, v, v + 1, 255)
    out = im.resize((HUB_PX, HUB_PX), Image.LANCZOS)
    op = out.load(); hc = HUB_PX / 2.0
    for y in range(HUB_PX):
        for x in range(HUB_PX):
            if math.hypot(x + 0.5 - hc, y + 0.5 - hc) > 27.8: op[x, y] = (0, 0, 0, 0)
    _SPRITES[key] = out
    return out

PK_BASE, PK_HI = (0x22, 0x15, 0x0E), (0x6C, 0x4F, 0x38)
PK_WIND = [round(32 + 32 * math.sin(2 * math.pi * i / 32)) for i in range(32)]   # the windings, one period per 2 px of distance (patch/tape.c pk_wind)

def pack_rgb(d, R, dx, dy, pk=(PK_BASE, PK_HI)):
    """The tape pack's colour at distance d from the reel's centre, pack radius R (both 1/16 px), the pixel at (dx, dy) half pixels from the centre: a smooth near-black brown with
    a static bow-tie sheen (|cos|^14 of the angle from the upper-left / lower-right axis, the lower right x 0.45), fine 2 px windings, a lighter ring just inside the edge and a dark
    edge. The device's integer arithmetic (patch/tape.c tp_pack) to the bit."""
    s = -dx - dy
    u = min(65535, (s * s << 15) // (dx * dx + dy * dy))
    u2 = u * u >> 16
    lobe = ((u2 * u2 >> 16) * u2 >> 16) * u >> 16
    if s < 0: lobe = lobe * 115 >> 8
    w = PK_WIND[d & 31]
    mb = 236 + (w * 13 >> 5)
    k = lobe * (179 + (w * 77 >> 6)) >> 8
    e = 115 if d > R - 16 else 287 if d > R - 35 else 256
    (b0, b1, b2), (h0, h1, h2) = pk
    r0 = ((b0 * mb >> 8) + ((h0 - b0) * k >> 16)) * e >> 8
    r1 = ((b1 * mb >> 8) + ((h1 - b1) * k >> 16)) * e >> 8
    r2 = ((b2 * mb >> 8) + ((h2 - b2) * k >> 16)) * e >> 8
    return (255 if r0 > 255 else r0, 255 if r1 > 255 else r1, 255 if r2 > 255 else r2)

def packs(size, p, pk=(PK_BASE, PK_HI)):
    """Both tape packs (supersampled RGBA, not yet clipped): the device's pack_rgb at each 1:1 pixel's centre (one 1:1 pixel is K x K supersampled ones), its rim anti-aliased by the
    coverage of the pixel's distance as the page does."""
    im = Image.new('RGBA', size); rs, rt = pack_radii(p); x0, y0, x1, y1 = (v * K for v in TOP_RECT)
    sq = Image.new('RGBA', (x1 - x0, y1 - y0)); px = sq.load()
    for cx, r in ((REEL_CX[0], rs), (REEL_CX[1], rt)):
        R = math.isqrt(int(r * r * 256))
        for y in range(TOP_RECT[1], TOP_RECT[3]):
            dy = 2 * (y - REEL_CY) + 1
            for x in range(max(TOP_RECT[0], cx - 70), min(TOP_RECT[2], cx + 71)):
                dx = 2 * (x - cx) + 1; d = math.isqrt((dx * dx + dy * dy) << 6)
                if d > R + 8: continue
                cov = min(16, R + 8 - d); c = pack_rgb(d, R, dx, dy, pk) + (cov * 255 // 16,)
                for j in range(K):
                    for i in range(K): px[(x - TOP_RECT[0]) * K + i, (y - TOP_RECT[1]) * K + j] = c
    im.paste(sq, (x0, y0)); return im

# ---- details: screws, holes, marks -------------------------------------------------------------------------------------------
def screw(im, x, y, dim=0.0, turn=0):
    """A recessed Phillips screw: a dark countersunk ring, a metal head, a cross slot, a specular highlight. dim (0 .. 1) darkens the head and turn (degrees) turns the slot:
    the pressed look of the screw that is the close button."""
    d = ImageDraw.Draw(im); R = 8.5; dk = lambda c: mix(c, (0, 0, 0), dim)
    d.ellipse((S(x - R), S(y - R), S(x + R), S(y + R)), fill=(0x06, 0x06, 0x07, 255))
    d.arc((S(x - R), S(y - R), S(x + R), S(y + R)), 20, 200, fill=(0xFF, 0xFF, 0xFF, 60), width=K)   # the lit lower-right lip
    r = 6.2
    for i in range(7):   # head: a radial-ish shading by stacked discs, lit from the top left
        t = i / 6; rr = r * (1 - 0.1 * i); o = -0.18 * i * 1.3
        d.ellipse((S(x - rr + o), S(y - rr + o), S(x + rr + o), S(y + rr + o)), fill=dk(mix((0x7C, 0x7E, 0x82), (0xCF, 0xD1, 0xD4), t)) + (255,))
    d.ellipse((S(x - r), S(y - r), S(x + r), S(y + r)), outline=(0x30, 0x31, 0x34, 255), width=1)
    for a in (35 + turn, 125 + turn):   # the cross slot, turned a little
        ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
        d.line((S(x - ca * 4.4), S(y - sa * 4.4), S(x + ca * 4.4), S(y + sa * 4.4)), fill=(0x1E, 0x1F, 0x22, 255), width=int(1.7 * K))
    d.ellipse((S(x - 3.6), S(y - 4.6), S(x - 1.8), S(y - 3.0)), fill=(255, 255, 255, int(230 * (1 - dim))))

def round_hole(im, x, y, r):
    """A hole with real depth: dark inside (an inner shadow on its upper left), a lit lower lip."""
    d = ImageDraw.Draw(im)
    d.ellipse((S(x - r - 1.5), S(y - r - 1.5), S(x + r + 1.5), S(y + r + 1.5)), fill=(0x00, 0x00, 0x00, 110))
    d.ellipse((S(x - r), S(y - r), S(x + r), S(y + r)), fill=(0x04, 0x04, 0x05, 255))
    d.arc((S(x - r), S(y - r), S(x + r), S(y + r)), 180, 300, fill=(0x00, 0x00, 0x00, 255), width=2 * K)
    d.ellipse((S(x - r * 0.5), S(y - r * 0.25), S(x + r * 0.25), S(y + r * 0.5)), fill=(0x16, 0x16, 0x18, 255))
    d.arc((S(x - r - 0.5), S(y - r - 0.5), S(x + r + 0.5), S(y + r + 0.5)), 20, 160, fill=(0xB4, 0xB4, 0xBC, 200), width=K)   # the lit lower lip

def square_hole(im, b):
    d = ImageDraw.Draw(im); x0, y0, x1, y1 = b
    d.rectangle(box((x0 - 1, y0 - 1, x1 + 1, y1 + 1)), fill=(0x00, 0x00, 0x00, 110)); d.rectangle(box(b), fill=(0x04, 0x04, 0x05, 255))
    d.rectangle(box((x0, y0, x1, y0 + 2)), fill=(0, 0, 0, 255)); d.rectangle(box((x0 + 2, y0 + 5, x1 - 1, y1 - 1)), fill=(0x16, 0x16, 0x18, 255))
    d.rectangle((S(x0 - 1), S(y1 + 1) - 1, S(x1 + 1), S(y1 + 1) + 1), fill=(0xB4, 0xB4, 0xBC, 190))   # the lit lower lip, one whole pixel

def repeat_glyph(im, cx, cy, rgb, w=2.4):
    """The auto-reverse arrows printed on the label (about 24 x 20 px)."""
    d = ImageDraw.Draw(im); c = rgb + (255,)
    top = [(cx - 11, cy + 1), (cx - 11, cy - 6), (cx + 5, cy - 6)]; bot = [(cx + 11, cy - 1), (cx + 11, cy + 6), (cx - 5, cy + 6)]
    for pts in (top, bot): d.line([(S(x), S(y)) for x, y in pts], fill=c, width=int(w * K), joint='curve')
    d.polygon([(S(cx + 3), S(cy - 11)), (S(cx + 3), S(cy - 1)), (S(cx + 11), S(cy - 6))], fill=c)
    d.polygon([(S(cx - 3), S(cy + 1)), (S(cx - 3), S(cy + 11)), (S(cx - 11), S(cy + 6))], fill=c)

def state_mark(im, cx, cy, playing, rgb):
    d = ImageDraw.Draw(im); c = rgb + (255,)
    if playing: d.polygon([(S(cx - 6), S(cy - 9)), (S(cx - 6), S(cy + 9)), (S(cx + 9), S(cy))], fill=c)
    else:
        for x in (cx - 8, cx + 2): d.rectangle((S(x), S(cy - 9), S(x + 6), S(cy + 9)), fill=c)

def vgrad3(size, c0, c1, c2):
    """A vertical gradient through three colours (size in supersampled px)."""
    g = Image.new('RGBA', size); d = ImageDraw.Draw(g)
    for y in range(size[1]):
        u = y / max(1, size[1] - 1); c = mix(c0, c1, u * 2) if u < 0.5 else mix(c1, c2, (u - 0.5) * 2)
        d.line((0, y, size[0], y), fill=c + (255,))
    return g

def foil(im, m, rgb, bounds):
    """Printed ink: the mask m filled with rgb over `bounds` (landscape box), a hint of light at the top and shade at the bottom (+10 % white to -12 % black) and the paper's grain; flat, not glossy; sharp edge."""
    x0, y0, x1, y1 = box(bounds)
    g = Image.new('RGBA', im.size); g.paste(vgrad3((x1 - x0, y1 - y0), mix(rgb, (255, 255, 255), 0.10), rgb, mix(rgb, (0, 0, 0), 0.12)), (x0, y0))
    g.alpha_composite(noise(7, 20))
    im.paste(g, (0, 0), m)

def arrow(im, x, y, rgb):
    """The tape direction arrow printed on the label (pointing right, 34 x 18): printed ink (foil())."""
    m = Image.new('L', im.size, 0)
    ImageDraw.Draw(m).polygon([(S(x), S(y - 4)), (S(x + 20), S(y - 4)), (S(x + 20), S(y - 9)), (S(x + 34), S(y)), (S(x + 20), S(y + 9)), (S(x + 20), S(y + 4)), (S(x), S(y + 4))], fill=255)
    foil(im, m, rgb, (x, y - 9, x + 34, y + 9))

# ---- the cassette ------------------------------------------------------------------------------------------------------------
def holes_mask(sz):
    hm = Image.new('L', sz, 0); hd = ImageDraw.Draw(hm)
    for cx in REEL_CX: hd.ellipse((S(cx - HOLE_R), S(REEL_CY - HOLE_R), S(cx + HOLE_R), S(REEL_CY + HOLE_R)), fill=255)
    return hm

def hline(d, x0, x1, y, rgb):
    """A 1 px line on whole pixels (landscape x0 .. x1, row y) in the supersampled image."""
    d.rectangle((S(x0), S(y), S(x1) - 1, S(y) + K - 1), fill=rgb + (255,))

def draw_base(im, t, tone=None):
    """Everything of the cassette that does not move or change with the track, at supersampled size: no packs, rings, hubs, scale, marks, text, and not the knurl or the grain (laid on at 1:1 by
    finish()). Returns the knurl's mask (supersampled L): where the shell is knurled. `tone` (a cover's tone) tints the band; the build has none."""
    d = ImageDraw.Draw(im); sz = im.size; shell = t['shell']
    light, dark = mix(shell, (255, 255, 255), 0.30), mix(shell, (0, 0, 0), 0.65)
    body = rr_mask(sz, CASS, 11)
    glow_shadow(im, body, 3, 6, 6, 190)                                           # the drop shadow on the surface
    gradient_in(im, body, CASS, mix(shell, (255, 255, 255), 0.07), mix(shell, (0, 0, 0), 0.20))   # a soft light from the top left
    overlay(im, noise(1, 14), body); bevel(im, body, light, dark, 1.8)
    bevel(im, body, (0x9A, 0x9A, 0xA0), (0, 0, 0), 0.8, a=120)   # a faint rim light, so a black shell separates from the surface
    d.rounded_rectangle(box((8, 13, 472, 307)), S(9), outline=mix(shell, (0, 0, 0), 0.45) + (255,), width=1)   # the moulded step: a smooth flat rim band lies inside it
    # the raised bottom section: its own shadow, a visible thickness edge (the part is 3 px proud), the same moulding
    tz = [(92, 236), (388, 236), (358, 310), (122, 310)]; tm = poly_mask(sz, tz)
    glow_shadow(im, tm, 1, 3, 2.5, 190)
    fill_mask(im, poly_mask(sz, [(x + 1.5, y + 3) for x, y in tz]), mix(shell, (0, 0, 0), 0.6))
    fill_mask(im, tm, mix(shell, (255, 255, 255), 0.05))
    overlay(im, noise(2, 14), tm); bevel(im, tm, light, dark, 1.8)
    # Paired moulded grip ribs flank the centre screw.
    for x in (115, 275):
        for y in range(242, 262, 4):
            hline(d, x, x + 90, y, dark)
            hline(d, x, x + 90, y + 1, mix(shell, light, .32))
    for x in (150, 330): round_hole(im, x, 290, 9.5)
    for x in (192, 288): square_hole(im, (x - 5, 279, x + 5, 289))
    square_hole(im, (222, 272, 258, 298))
    # the label: set into the shell (a soft shadow round its edge), a raised frame, then the paper
    fr = rr_mask(sz, (LABEL[0] - 4, LABEL[1] - 4, LABEL[2] + 4, LABEL[3] + 4), 7)
    glow_shadow(im, fr, 0, 1.5, 3, 200)
    fill_mask(im, fr, mix(shell, (255, 255, 255), 0.04)); bevel(im, fr, light, dark, 1.6)
    lm = rr_mask(sz, LABEL, 4); gradient_in(im, lm, LABEL, *t['paper']); overlay(im, noise(3, 16), lm)
    lx0, ly0, lx1, ly1 = LABEL; band = mix(t['band'], tone, t['tone_mix']) if tone else t['band']   # the cover's tone tints the band
    d.rectangle(box((lx0, 100, lx1, 101)), fill=mix(band, (0, 0, 0), 0.25) + (255,))
    d.rectangle(box((lx0, 100 + 1, lx1, 191)), fill=band + (255,)); d.rectangle(box((lx0, 191, lx1, 192)), fill=mix(band, (0, 0, 0), 0.25) + (255,))
    if t['band_ink'] == GOLD:   # the metal label: gold ink hairlines on the band
        for y in (103, 188):
            hm = Image.new('L', sz, 0); ImageDraw.Draw(hm).rectangle(box((lx0, y, lx1, y + 1)), fill=255); foil(im, hm, GOLD, (lx0, y, lx1, y + 1))
    pap = t['paper'][1]; ruled = mix(pap, t['ink'], t['rule_a'])
    for y in (61, 80, 99): hline(d, lx0 + 6, lx1 - 6, y, ruled)
    # the inner panel with the reel holes and the clear window: the window is dark smoked glass, set in (its inner shadow and lip are in tape_top)
    pm = rr_mask(sz, PANEL, 7); fill_mask(im, pm, (0x0A, 0x0A, 0x0C)); overlay(im, noise(4, 22), pm)
    bevel(im, pm, (0x70, 0x70, 0x74), (0x00, 0x00, 0x00), 1.4, raised=False, a=200)
    # A fixed bevel outside the moving pack, with a highlight on the machined edge.
    for cx in REEL_CX:
        for radius, gain in ((33.5, .18), (32, .36), (30.5, .15)):
            rim = box((cx - radius, REEL_CY - radius, cx + radius, REEL_CY + radius))
            d.ellipse(rim, outline=mix((0, 0, 0), t['hub'], gain), width=K)
            if radius == 32:
                for start in (25, 205):
                    d.arc(rim, start, start + 45, fill=mix((0, 0, 0), t['hub'], .46), width=K)
    cm = rr_mask(sz, CLEAR, 4)
    gradient_in(im, cm, CLEAR, (0x1B, 0x1C, 0x1F), (0x0D, 0x0E, 0x10))
    fill_mask(im, holes_mask(sz), (0x0C, 0x0C, 0x0E))
    arrow(im, ARROW_AT[0], ARROW_AT[1], t['print'])
    # the screws: four corners and the bottom centre
    screws = SCREWS
    for x, y in screws: screw(im, x, y, turn=SCREW_TURN.get((x, y), 0))
    # where the shell is knurled: inside the flat rim band, on the raised section, not under the label, the screws or the holes
    km = rr_mask(sz, (12, 12, 468, 308), 6); km.paste(255, (0, 0), tm)
    kd = ImageDraw.Draw(km); kd.rectangle(box((LABEL[0] - 4, LABEL[1] - 4, LABEL[2] + 4, LABEL[3] + 4)), fill=0)
    for x, y in screws: kd.ellipse((S(x - 13), S(y - 13), S(x + 13), S(y + 13)), fill=0)
    for x in (132, 348): kd.ellipse((S(x - 14), S(290 - 14), S(x + 14), S(290 + 14)), fill=0)
    for b in ((163, 273, 189, 299), (291, 273, 317, 299), (213, 282, 267, 316)): kd.rectangle(box(b), fill=0)
    return km

def draw_packs(im, f):
    """The tape packs at the position f['pos'] / f['len'], clipped to the clear window."""
    sz = im.size; vis = rr_mask(sz, CLEAR, 4)
    pk = packs(sz, f['pos'] / f['len'], THEMES[f['theme']]['pack'] if f.get('theme') in THEMES else (PK_BASE, PK_HI)); pk.putalpha(ImageChops.multiply(pk.getchannel('A'), vis)); im.alpha_composite(pk)

def draw_top(im):
    """What lies over the tape: clean recessed socket lips round the two reel cutouts, the smoked centre window's top overhang shadow, lower lip and crisp scale."""
    d = ImageDraw.Draw(im); sz = im.size; R = HOLE_R - 1; blur = ImageFilter.GaussianBlur
    for cx in REEL_CX:
        ring = (S(cx - R), S(REEL_CY - R), S(cx + R), S(REEL_CY + R))
        d.ellipse(ring, outline=(0x24, 0x26, 0x2A, 255), width=int(1.6 * K))
        d.arc(ring, 15, 100, fill=(0x5E, 0x62, 0x68, 255), width=int(1.4 * K))
        d.arc(ring, 190, 280, fill=(0x12, 0x13, 0x16, 255), width=int(1.4 * K))
    C = CLEAR; cm = rr_mask(sz, C, 4)
    inner = ImageChops.multiply(ImageChops.subtract(cm, ImageChops.offset(cm, S(1.2), S(3.5))).filter(blur(S(1.8))), cm); fill_mask(im, inner, (0, 0, 0), 140)
    fill_mask(im, ImageChops.subtract(cm, ImageChops.offset(cm, 0, -K)), (0x4C, 0x50, 0x56), 130)
    ym = (C[1] + C[3]) // 2   # crisp 1 px scale (tinted warm champagne gold on Metal at run time)
    d.rectangle((S(C[0] + 8), S(ym), S(C[2] - 8) - 1, S(ym) + K - 1), fill=(0x9A, 0x9E, 0xA4, 255))
    for x in range(240 - 48, 240 + 49, 12):
        h = 10 if x == 240 else 7 if abs(x - 240) == 48 else 4
        d.rectangle((S(x), S(ym - h), S(x) + K - 1, S(ym + h + 1) - 1), fill=(0xC4, 0xC8, 0xCE, 255))

def draw_hubs(im, f, t):
    for cx, ang in zip(REEL_CX, (f['ang_s'], f['ang_t'])):
        sp = hub_sprite(ang, t['hub_3d']).resize((S(HUB_PX), S(HUB_PX)), Image.LANCZOS)
        im.alpha_composite(sp, (S(cx) - sp.width // 2, S(REEL_CY) - sp.height // 2))

def draw_marks(im, f, t):
    """The printed play / pause mark and the repeat arrow."""
    pr = t['band_ink']
    state_mark(im, PLAY_AT[0], PLAY_AT[1], f['playing'], pr)
    if f['repeat']: repeat_glyph(im, REPEAT_AT[0], REPEAT_AT[1], pr)

def compose(f, t):
    """The mock's whole cassette, text and all but the text, as a landscape RGBA picture at 1:1: the knurled shell, the tape, what lies over it, the hubs and the marks (each layer
    reduced alone, so the preview shows what the device composes)."""
    im = static_land(t).convert('RGBA')
    for draw, rect in ((lambda b: draw_packs(b, f), TOP_RECT), (draw_top, TOP_RECT), (lambda b: draw_hubs(b, f, t), TOP_RECT), (lambda b: draw_marks(b, f, t), (407, 110, 439, 185))):
        im.alpha_composite(layer(draw, rect), rect[:2])
    return im

# ---- the installed images ----------------------------------------------------------------------------------------------------
def rot(im):
    """The landscape picture turned 90 degrees clockwise: the framebuffer's: landscape (x, y) -> (column H - 1 - y, row x)."""
    return im.transpose(Image.ROTATE_270)

def reduce(big, box_):
    return big.convert('RGB').crop(tuple(v * K for v in box_)).resize(((box_[2] - box_[0]), (box_[3] - box_[1])), Image.BOX)

def layer(draw, rect, size=None):
    """RGBA of what `draw(image)` paints over any background, inside the landscape rect: drawn on black and on white (supersampled), reduced, alpha and colour solved
    (C = a F + (1 - a) B). `draw` paints onto a W * K x H * K image."""
    ims = []
    for bg in (0, 255):
        big = Image.new('RGBA', (W * K, H * K), (bg, bg, bg, 255)); draw(big); ims.append(reduce(big, rect))
    out = Image.new('RGBA', ims[0].size); po = out.load(); pb, pw = ims[0].load(), ims[1].load()
    for y in range(out.height):
        for x in range(out.width):
            cb, cw = pb[x, y], pw[x, y]
            a = 255 - sum(cw[i] - cb[i] for i in range(3)) // 3
            a = max(0, min(255, a))
            po[x, y] = (0, 0, 0, 0) if a < 2 else tuple(max(0, min(255, round(cb[i] * 255 / a))) for i in range(3)) + (a,)
    return out

def flat_land(t, flat=None):
    """The static cassette before the knurl, the grain and the light, landscape RGB at 1:1 (shapes drawn at 3x and reduced), the knurl's mask and the masks the light needs.
    `flat` is noise()'s measuring colour."""
    _FLAT[0] = flat
    big = Image.new('RGBA', (W * K, H * K), BG + (255,)); km = draw_base(big, t); sz = big.size
    L = LABEL; lm = rr_mask(sz, L, 4); pm = rr_mask(sz, (PANEL[0] - 1, PANEL[1] - 1, PANEL[2] + 1, PANEL[3] + 1), 7); blur = ImageFilter.GaussianBlur
    paper = ImageChops.subtract(lm, pm)
    # the band is ink on paper: a little of the paper's grain, a soft top-to-bottom shade
    bm = Image.new('L', sz, 0); ImageDraw.Draw(bm).rectangle(box((L[0], 101, L[2], 191)), fill=255); bm = ImageChops.subtract(bm, pm)
    overlay(big, noise(5, 13), bm)
    sh = Image.new('RGBA', sz, (0, 0, 0, 0)); g = Image.new('RGBA', (S(L[2] - L[0]), S(90))); gd = ImageDraw.Draw(g)
    for y in range(g.height):
        u = y / (g.height - 1); gd.line((0, y, g.width, y), fill=(255, 255, 255, int(30 * (1 - 2 * u))) if u < 0.5 else (0, 0, 0, int(38 * (2 * u - 1))))
    sh.paste(g, (S(L[0]), S(101))); overlay(big, sh, bm)
    # the frame's shadow on the paper (top and left), the panel's cut edge in the paper
    fill_mask(big, ImageChops.multiply(ImageChops.subtract(lm, ImageChops.offset(lm, S(2.5), S(3.5))).filter(blur(S(1.6))), paper), (0, 0, 0), 105)
    edge = rr_mask(sz, (PANEL[0] - 2.5, PANEL[1] - 2.5, PANEL[2] + 2.5, PANEL[3] + 3.5), 9)
    fill_mask(big, ImageChops.multiply(ImageChops.subtract(edge, pm).filter(blur(S(0.8))), paper), (0, 0, 0), 55)
    im = big.resize((W, H), Image.LANCZOS).convert('RGB')
    _FLAT[0] = None
    r = lambda m: m.resize((W, H), Image.BOX)
    return im, r(km), r(rr_mask(sz, CASS, 11)), r(lm), r(pm), r(rr_mask(sz, (L[0] - 4, L[1] - 4, L[2] + 4, L[3] + 4), 7))

GAIN_ONE, GAIN_STEP = 128, 4   # tape_tex's red: the knurl's strength, 128 is the tile's own alpha; kept in steps of 4 (the map packs well, 3 % of contrast is not seen)
_PARTS = {}
def shell_parts(t):
    """(shell, gain, amp), landscape at 1:1: the smooth shell with its light (RGB: what tape_shell_<theme> holds), the knurl's strength (L, GAIN_ONE = 1) and the grain's amplitude
    (L, alpha of 255) at each pixel. The light: the shell's falls off from the top left with a faint diagonal sheen over shell and label; the knurl's contrast follows it (the gain).
    The amplitude is measured: the picture drawn with flat white and flat black in place of the grain differs from the clean one by exactly the grain's alpha there, whatever was
    drawn over it later. Deterministic; the light is deliberately not symmetric about x 240."""
    if id(t) in _PARTS: return _PARTS[id(t)][1:]
    im, km, body, lab, pan, frm = flat_land(t)
    wh, bl = flat_land(t, 255)[0], flat_land(t, 0)[0]
    amp = Image.new('L', (W, H), 0); gain = Image.new('L', (W, H), 0); out = im.copy()
    po, pi, pw, pk, pa, pg = out.load(), im.load(), wh.load(), bl.load(), amp.load(), gain.load()
    pm_, pb, pl, pp, pf = km.load(), body.load(), lab.load(), pan.load(), frm.load()
    for y in range(H):
        for x in range(W):
            c = pi[x, y]
            pa[x, y] = min(255, (sum(pw[x, y]) - sum(pk[x, y]) + 1) // 3)
            b = pb[x, y] / 255.0
            if not b: continue
            s = math.exp(-(((x - (150 + (H - y) * 0.7)) / 85.0) ** 2))   # a broad diagonal sheen
            if pf[x, y] < 128:   # the shell: a light falling off from the top left, the knurl catching it
                f = 1.18 - 0.46 * (0.30 * x / W + 0.70 * y / H) + 0.06 * s
                g = max(0.35, 0.70 + 0.55 * s + 1.0 * (f - 1.0)) / f   # (the knurl is laid on the lit pixel: its strength is told for that)
                pg[x, y] = min(255, int(pm_[x, y] / 255.0 * b * g * GAIN_ONE / GAIN_STEP + 0.5) * GAIN_STEP)
                v = tuple(int(max(0, min(255, c[i] * f))) for i in range(3))
            elif pl[x, y] > 128 and pp[x, y] < 128:   # the label: semi-gloss paper
                gl = 0.035 * s * 255
                v = tuple(int(min(255, c[i] + gl)) for i in range(3))
            else: continue
            po[x, y] = tuple(int(c[i] + (v[i] - c[i]) * b) for i in range(3))
    _PARTS[id(t)] = (t, out, gain, amp)
    return out, gain, amp

KNURL = ((78, 0), (58, 255), (64, 0), (14, 255))   # the knurl tile's (alpha, colour): the groove, the lit top and left edge, the shaded bottom and right edge, the square's face: a raised 3 x 3 square in a 4 x 4 cell on the pixel grid, never downsampled

def blend_to(c, a, white):
    """A channel c moved by alpha a (of 256) towards white or black: the page's arithmetic (patch/tape.c tp_finish)."""
    return c + ((255 - c) * a >> 8) if white else c - (c * a >> 8)

def finish(shell, tex):
    """The shell as the page shows it: the installed tape_shell picture (turned, 320 x 480) with the grain and the knurl laid on at 1:1 by tape_tex (red the knurl's strength, green
    the grain's amplitude), integer for integer what patch/tape.c tp_finish does once when the page opens. Pixel i = row * 320 + column of the turned picture: the grain is a hash of
    i (light or dark by its top bit, alpha |n - 128| * amplitude >> 7), then the knurl's 4 x 4 cell at the landscape place (row, 319 - column), its alpha times the strength >> 7."""
    out = shell.convert('RGB'); px = out.load(); tx = tex.load(); w, h = out.size
    for y in range(h):
        for x in range(w):
            g, a = tx[x, y][:2]
            if not (g or a): continue
            c = px[x, y]
            if a: c = grain(c, y * w + x, a)
            if g:
                u, v_ = y & 3, ~x & 3
                ka, kc = KNURL[0 if u == 3 or v_ == 3 else 1 if u == 0 or v_ == 0 else 2 if u == 2 or v_ == 2 else 3]
                k = min(255, ka * g >> 7); c = tuple(blend_to(v, k, kc) for v in c)
            px[x, y] = c
    return out

# ---- the cover on the label ----------------------------------------------------------------------------------------------------------
WASH_SRC = 168                                          # the cover as it is loaded: the cover cache's own size
WASH_N = 18                                             # the cover's cells a side before the blur
# a dark label, and a light one (patch/tape.c wash_base ..):
WASH_BASE, WASH_TINT = (12, 134), (118, 122)             # the level under the blurred cover and its strength (of 256)
COVER_MODEL = {'normal': 'DIGITAL AUDIO', 'chrome': 'LOSSLESS AUDIO', 'metal': 'HI-RES AUDIO'}
WASH_INK = (dict(ink=(0xFF, 0xFD, 0xF8), sub=(0xE1, 0xE3, 0xE4), band_ink=(0xFF, 0xFA, 0xF3), print=(0xF6, 0xF2, 0xEC)),
            dict(ink=(0x1C, 0x1C, 0x22), sub=(0x46, 0x46, 0x50), band_ink=(0x20, 0x20, 0x28), print=(0x3A, 0x3A, 0x44)))
WASH_ARROW = ((0xDC, 0xDC, 0xDC), (0x50, 0x50, 0x5A))    # the arrow
STAMP_X, STAMP_Y, STAMP_SZ = 44, 44, 54                 # the uncropped square cover stamp on the label (landscape top-left, r 3 rounded corners, 1 px frame outside)
_WASH_G = (72, 55, 27, 8, 2)                            # a Gaussian of 1.45 cells, of 256

def _luma(c): return (c[0] * 77 + c[1] * 150 + c[2] * 29) >> 8

def _samples(test): return sum(test(i, j) for i in (1, 3, 5, 7) for j in (1, 3, 5, 7))

def _round_cov(x, y, b, r):
    """How much of pixel (x, y) the rounded rectangle b covers, in 1/16 (tp_round)."""
    x0, y0, x1, y1 = b
    if not (x0 <= x < x1 and y0 <= y < y1): return 0
    if x0 + r <= x < x1 - r or y0 + r <= y < y1 - r: return 16
    cx = 8 * (x0 + r if x < x0 + r else x1 - r); cy = 8 * (y0 + r if y < y0 + r else y1 - r)
    return _samples(lambda i, j: (8 * x + i - cx) ** 2 + (8 * y + j - cy) ** 2 <= 64 * r * r)

def _arrow_cov(x, y, ax=ARROW_AT[0], ay=ARROW_AT[1]):
    if not (ax <= x < ax + 34 and ay - 9 <= y < ay + 9): return 0
    def inside(i, j):
        u, v = 8 * (x - ax) + i, abs(8 * (y - ay) + j); return v < 32 if u < 160 else v * 14 < 9 * (272 - u)
    return _samples(inside)

def wash_cells(px, light=0):
    """The cover's WASH_N x WASH_N (r, g, b) cells blurred, in 1/16 levels (tp_blur): vividness-boosted and luminance-shaped for system Dark (capped at 128) or Light (paled to 196)."""
    n = WASH_N; cl = lambda i: max(0, min(n - 1, i)); g = _WASH_G; src = []
    for c in px:
        ch = list(c[:3]); hi = max(ch)
        if light:
            den = max(128, hi)
            ch = [max(0, hi - ((hi - v) * 304 >> 8)) * 255 // den for v in ch]; l = _luma(ch)
            src.append([v + (255 - v) * (196 - l) // (256 - l) if l < 196 else v for v in ch]); continue
        if hi: ch = [max(0, hi - ((hi - v) * 316 >> 8)) for v in ch]
        l = _luma(ch); src.append([v * (128 + (l - 128) // 6) // l if l > 128 else v for v in ch])
    h = [[[(src[j * n + i][a] * g[0] + sum(g[k] * (src[j * n + cl(i - k)][a] + src[j * n + cl(i + k)][a]) for k in range(1, 5))) >> 4 for a in range(3)] for i in range(n)] for j in range(n)]
    return [[[(h[j][i][a] * g[0] + sum(g[k] * (h[cl(j - k)][i][a] + h[cl(j + k)][i][a]) for k in range(1, 5))) >> 8 for a in range(3)] for i in range(n)] for j in range(n)]

def _cubic(i, n):
    u = (2 * i + 1) * WASH_N * 128 // n - 128; f = u & 255
    w0 = (-f * 65536 + 512 * f * f - f ** 3) >> 15; w2 = (f * 65536 + 1024 * f * f - 3 * f ** 3) >> 15; w3 = (f ** 3 - 256 * f * f) >> 15
    return [(max(0, min(WASH_N - 1, (u >> 8) - 1 + k)), w) for k, w in enumerate((w0, 1024 - w0 - w2 - w3, w2, w3))]

def grain(c, i, a):
    """The paper's grain on pixel i of the turned picture, amplitude a (tp_grain)."""
    n = ((i + 1) * 0x9E3779B1) & 0xFFFFFFFF; n ^= n >> 16; n = (n * 0x85EBCA6B) & 0xFFFFFFFF; n = (n ^ n >> 13) >> 8 & 255
    k = abs(n - 128) * a >> 7; return tuple(blend_to(v, k, n >= 128) for v in c)

def _mix(a, b, f):
    """b over a by f of 255 (m1_mix)."""
    w = f + (f >> 7); return tuple((p * (256 - w) + q * w) >> 8 for p, q in zip(a, b))

def reduce_cells(px, k=WASH_N):
    """The loaded cover's k x k area averages, exact (cc_box)."""
    n = WASH_SRC; part = [[(i, w) for i in range(n) if (w := min((i + 1) * k, (c + 1) * n) - max(i * k, c * n)) > 0] for c in range(k)]
    rows = [[[sum(w * px[j * n + i][a] for i, w in p) for a in range(3)] for p in part] for j in range(n)]
    return [[(sum(w * rows[j][c][a] for j, w in p) + n * n // 2) // (n * n) for a in range(3)] for p in part for c in range(k)]

# ---- the shell: a material picture, tinted ------------------------------------------------------------------------------------
def cover_hue(cells):
    """Normalized chroma-capped hue around neutral 128 from the cover's WASH_N x WASH_N cells (tp_cover_hue)."""
    ch = [max(c) - min(c) for c in cells]; ws = [(k * k >> 4) + 1 for k in ch]; n = sum(ws); k = min(256, sum(min(v, 64) for v in ch) * 4 // 81)
    c = [(sum(q[a] for q in cells) // len(cells) * (256 - k) + sum(w * q[a] for w, q in zip(ws, cells)) // n * k) >> 8 for a in range(3)]
    l = _luma(c)
    if l < 12: c = [v + 12 - l for v in c]; l = 12
    c = [min(255, v * 128 // l) for v in c]; l = _luma(c)
    dev = max(abs(v - l) for v in c)
    if dev > 34: c = [l + (v - l) * 34 // dev if v >= l else l - (l - v) * 34 // dev for v in c]
    return tuple(max(0, min(255, v)) for v in c)

def colorize_luma(l, hue128, sat=256):
    """Non-destructive preserve-luminance colouriser (tp_colorize): keeps 100% of the extracted frame's highlight/shadow curve, rolling top highlights softly toward white."""
    h = tuple(128 + ((v - 128) * sat >> 8) for v in hue128) if sat < 256 else hue128
    base = tuple(min(255, l * v >> 7) for v in h)
    if l <= 184: return base
    t = (l - 184) * 255 // 71
    return _mix(base, (l, l, l), t * 140 >> 8)

def adaptive_ink(hue128, light):
    """Inks and arrow (tp_style_inks): warms gently toward champagne gold on warm covers in Dark mode."""
    if light: return dict(WASH_INK[1]), WASH_ARROW[1]
    warm = max(0, hue128[0] - hue128[2])
    if warm <= 18: return dict(WASH_INK[0]), WASH_ARROW[0]
    w = min(255, (warm - 18) * 6)
    ink = {
        'ink': _mix((0xFF, 0xFD, 0xF8), (0xF2, 0xDE, 0xB4), w * 140 >> 8),
        'sub': _mix((0xE1, 0xE3, 0xE4), (0xD4, 0xBC, 0x8E), w * 160 >> 8),
        'band_ink': _mix((0xFF, 0xFA, 0xF3), (0xE8, 0xCC, 0x96), w * 180 >> 8),
        'print': _mix((0xF6, 0xF2, 0xEC), (0xDF, 0xC4, 0x90), w * 180 >> 8),
    }
    return ink, _mix((0xDC, 0xDC, 0xDC), (0xDF, 0xC4, 0x90), w * 180 >> 8)

def cover_style_mode(cells, sys_light=0):
    """System-theme label & shell lightness (tp_cover_mode): returns (style_light, shell_light, boost).
    Follows the system Light/Dark theme like Now Playing's ambient backdrop."""
    _ = cells
    style_light = 1 if sys_light else 0
    shell_light = style_light
    boost = 260 if shell_light else 188
    return style_light, shell_light, boost

def tint_mat(mat, hue128, shell_light, boost=256):
    """Tint a turned 320 x 480 lossless material frame (R=orig luma, G=neutral luma / pill cov, B=mode/mask, A=255) into a turned 320 x 480 RGB image (tp_tint_mat)."""
    mp = mat.convert('RGBA').load(); out = Image.new('RGB', mat.size); op = out.load()
    sat = 176 if shell_light else 208
    p1_sat = 152 if shell_light else 180
    for y in range(mat.height):
        for x in range(mat.width):
            l, g, b, _ = mp[x, y]
            if b == 255: op[x, y] = (g, g, g); continue
            if b == 1: op[x, y] = colorize_luma(min(255, l * boost >> 8), hue128, p1_sat); continue
            p = colorize_luma(min(255, l * boost >> 8), hue128, sat)
            if b > 1: p = _mix(p, (g, g, g), b)
            op[x, y] = p
    return out

def print_strip(px, n=WASH_SRC):
    """The sharp strip, {(x, y): rgb} in landscape: the rows PRINT_TOP .. of the n x n picture `px` made as wide as the label, bilinear (tp_strip_scale)."""
    x0, _, x1, _ = STYLE_LABEL; lw = x1 - x0; ya, yb = PRINT_STRIP; out = {}
    at = lambda i: max(0, min((n - 1) * 256, (2 * i + 1) * n * 128 // lw - 128))
    for x in range(lw):
        u = at(x); i, i1 = u >> 8, min(n - 1, (u >> 8) + 1)
        for y in range(yb - ya):
            v = at(y + PRINT_TOP); j, j1 = (v >> 8) * n, min(n - 1, (v >> 8) + 1) * n
            out[x0 + x, ya + y] = _mix(_mix(px[j + i], px[j + i1], u & 255), _mix(px[j1 + i], px[j1 + i1], u & 255), v & 255)
    return out

def strip_ink(strip, box_):
    """The ink that reads on the strip in the landscape box (tp_strip_ink): the A on (46, 128, 84, 166), the marks on their own cell."""
    ls = [_luma(strip[x, y]) for x in range(box_[0], box_[2], 2) for y in range(box_[1], box_[3], 2)]
    return WASH_INK[sum(ls) // len(ls) >= 122]['band_ink']

def shade_ink(ink):
    """The thin shade right below an ink on the strip (tp_shade): the other ink."""
    return WASH_INK[0 if _luma(ink) < 128 else 1]['band_ink']

def cover_label(mat, px, strip=None, sys_light=0):
    """The shell tinted by the cover and its label, turned (tp_tint_mat, tp_label): the cover blurred evenly under the text, its sharp strip (`strip`, else print_strip of `px`) behind the reels, the rounded square stamp."""
    strip = strip or print_strip(px)
    small = reduce_cells(px); hue128 = cover_hue(small)
    style_light, shell_light, boost = cover_style_mode(small, sys_light)
    _, arr_col = adaptive_ink(hue128, style_light)
    stamp = reduce_cells(px, STAMP_SZ)
    out = tint_mat(mat, hue128, shell_light, boost); po = out.load(); mp = mat.convert('RGBA').load()
    x0, y0, x1, y1 = STYLE_LABEL; lw = x1 - x0
    tint_ = tuple(min(255, v * (196 if style_light else 64) >> 7) for v in hue128)
    border_col = _mix((164, 160, 152), tint_, 32) if style_light else _mix((72, 74, 80), tint_, 40)
    cells = wash_cells(small, style_light); rows = [_cubic(y, y1 - y0) for y in range(y1 - y0)]; base, tint = WASH_BASE[style_light], WASH_TINT[style_light]
    sx0, sy0, sx1, sy1 = STAMP_X, STAMP_Y, STAMP_X + STAMP_SZ, STAMP_Y + STAMP_SZ
    for x in range(x0, x1):
        cw = _cubic(x - x0, lw); col = [[sum(w * cells[j][i][a] for i, w in cw) >> 10 for a in range(3)] for j in range(WASH_N)]
        for y in range(y0, y1):
            lcov = _round_cov(x, y, STYLE_LABEL, STYLE_LABEL_R)
            if lcov <= 0: continue
            ml, mg, mb, _ = mp[H - 1 - y, x]
            if mb == 255 or (mb == 1 and mg == 255): continue
            scov = _round_cov(x, y, (sx0, sy0, sx1, sy1), 3)
            bcov = _round_cov(x, y, (sx0 - 1, sy0 - 1, sx1 + 1, sy1 + 1), 4)
            fa = 0
            if (x, y) in strip:
                d = min(y - PRINT_STRIP[0], PRINT_STRIP[1] - 1 - y)
                fa = PRINT_FADE_LUT[d] if d < PRINT_FADE else 255
            if fa == 255:
                c = strip[x, y]
            else:
                c = tuple(max(0, min(255, base + (((sum(w * col[j][a] for j, w in rows[y - y0 & ~1]) >> 10) * tint + 2048) >> 12))) for a in range(3))
                if y < y0 + 2: c = tuple(q * (234 + (y - y0) * 11) >> 8 for q in c)
                if x < x0 + 2: c = tuple(q * (238 + (x - x0) * 9) >> 8 for q in c)
                if fa: c = _mix(c, strip[x, y], fa)
                k = _arrow_cov(x, y, ARROW_AT[0], STAMP_ARROW_Y) * 255 // 16
                if k: c = _mix(c, arr_col, k)
                c = grain(c, x * H + H - 1 - y, 3)
                if bcov > 0: c = _mix(c, border_col, bcov * 255 // 16)
                if scov > 0:
                    spix = tuple(stamp[(y - sy0) * STAMP_SZ + (x - sx0)])
                    c = spix if scov == 16 else _mix(c, spix, scov * 255 // 16)
            if mb == 1 and mg > 0: c = _mix(c, po[H - 1 - y, x], mg)
            if lcov < 16: c = _mix(po[H - 1 - y, x], c, lcov * 255 // 16)
            po[H - 1 - y, x] = c
    return out

_TEXIM = []
def tex_image():
    """tape_tex (turned, RGBA): green the non-periodic matte grain's amplitude (red is 0: no periodic 4 x 4 grid knurl, preventing Moire interference on scaled views and the LCD)."""
    if not _TEXIM:
        _, _, amp = shell_parts(THEMES['normal'])
        gain = Image.new('L', (W, H), 0)
        amp = amp.point(lambda v: round(v * .42))
        _TEXIM.append(rot(Image.merge('RGBA', (gain, amp, Image.new('L', (W, H), 0), Image.new('L', (W, H), 255)))))
    return _TEXIM[0]

def static_land(t):
    """The static cassette as the page shows it, landscape RGB at 1:1: the smooth shell with the grain and the knurl the page adds (finish)."""
    name = next(k for k, v in THEMES.items() if v is t)
    return finish(shell_image(name), tex_image()).transpose(Image.ROTATE_90)

def shell_image(name):
    return mat_image(f'tape_shell_{name}')   # the smooth 3:2 shell (the page adds grain and knurl: finish); RGBA with alpha 255 everywhere

def top_image():
    return rot(layer(draw_top, TOP_RECT))

def hubs_image(name):
    t = THEMES[name]
    sheet = Image.new('RGBA', (HUB_PX, SPRITES * HUB_PX), (0, 0, 0, 0))
    for i in range(SPRITES):
        sheet.paste(rot(hub_sprite(i * 360 / 3 / SPRITES, t['hub_3d'])), (0, i * HUB_PX))
    return sheet.quantize(colors=128, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE).convert('RGBA')

def marks_image(name):
    t = THEMES[name]
    sheet = Image.new('RGBA', (MARK_PX, 3 * MARK_PX), (0, 0, 0, 0)); c = MARK_PX // 2
    for i, draw in enumerate((lambda b: state_mark(b, c, c, True, t['band_ink']), lambda b: state_mark(b, c, c, False, t['band_ink']),
                              lambda b: repeat_glyph(b, c, c, t['band_ink']))):
        sheet.paste(rot(layer(draw, (0, 0, MARK_PX, MARK_PX))), (0, i * MARK_PX))
    return sheet

def screw_image():
    """The close screw pressed (theme independent: the shell's screws are the same in every theme)."""
    c = MARK_PX // 2
    return rot(layer(lambda b: screw(b, c, c, **PRESSED), (0, 0, MARK_PX, MARK_PX)))

def draw_badge(im):
    """The sticker: a gold foil rectangle 48 x 20 with 3 px corners at (1, 1) of its cell, a darker edge, a hint of light along the top, a soft shadow right and down. The text is the page's."""
    b = (1, 1, 49, 21); sz = im.size; m = rr_mask(sz, b, 3)
    glow_shadow(im, m, 1, 1.5, 1.2, 150)
    x0, y0, x1, y1 = box(b)
    g = Image.new('RGBA', sz); g.paste(vgrad3((x1 - x0, y1 - y0), mix(GOLD, (255, 255, 255), 0.30), GOLD, mix(GOLD, (0, 0, 0), 0.22)), (x0, y0))
    im.paste(g, (0, 0), m)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((x0, y0, x1 - 1, y1 - 1), radius=S(3), outline=mix(GOLD, (0, 0, 0), 0.45) + (255,), width=max(1, K // 2))

def badge_image():
    return rot(layer(draw_badge, (0, 0, BADGE_W, BADGE_H)))

def draw_top_pill(im):
    """Refined center scale + soft concave top glass overhang shadow ONLY (clean light-grey scale, no harsh black shadow line) (with a cover)."""
    d = ImageDraw.Draw(im); sz = im.size; blur = ImageFilter.GaussianBlur
    cm = Image.new('L', sz, 0)
    ImageDraw.Draw(cm).rectangle(box(STAMP_WIN), fill=255)
    bosses = Image.new('L', sz, 0)
    bd = ImageDraw.Draw(bosses)
    for cx in REEL_CX: bd.ellipse(box((cx - STAMP_BOSS_R, REEL_CY - STAMP_BOSS_R, cx + STAMP_BOSS_R, REEL_CY + STAMP_BOSS_R)), fill=255)
    cm = ImageChops.subtract(cm, bosses)
    inner = ImageChops.multiply(ImageChops.subtract(cm, ImageChops.offset(cm, 0, S(5))).filter(blur(S(2.2))), cm)
    fill_mask(im, inner, (0, 0, 0), 95)
    ym = REEL_CY
    col = (0xC6, 0xC8, 0xCC, 185)
    d.rectangle((S(240 - 48), S(ym), S(240 + 48), S(ym) + K - 1), fill=col)
    for x in range(240 - 48, 240 + 49, 12):
        h = 10 if x == 240 else 7 if abs(x - 240) == 48 else 4.5
        d.rectangle((S(x), S(ym - h), S(x) + K - 1, S(ym + h)), fill=col)

def top_pill_image():
    return rot(layer(draw_top_pill, TOP_RECT))

MAT_NAMES = ('tape_mat_clear_d', 'tape_mat_clear_l')
_ASSETS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'assets', 'icons')

def mat_image(name):
    return Image.open(os.path.join(_ASSETS, name + '.png')).convert('RGBA')

def hubs_big_image():
    return mat_image('tape_hubs_big')

THEME_NAMES = tuple(THEMES)     # the order of the saved value: 0 Normal, 1 Chrome, 2 Metal
SHARED = ('tape_top', 'tape_top_pill', 'tape_screw', 'tape_tex', 'tape_badge', 'tape_hubs_big') + MAT_NAMES   # the same in every theme
PER_THEME = ('tape_shell', 'tape_hubs', 'tape_marks')                               # one picture a theme: <name>_<theme>
NAMES = SHARED + tuple(f'{n}_{t}' for t in THEME_NAMES for n in PER_THEME)

def images():
    """name -> PIL image of every installed Tape picture: the shared ones once, the shell, the hub frames and the marks (the band's ink) for each theme."""
    out = {'tape_top': top_image(), 'tape_top_pill': top_pill_image(), 'tape_screw': screw_image(), 'tape_tex': tex_image(),
           'tape_badge': badge_image(), 'tape_hubs_big': hubs_big_image()}
    for m in MAT_NAMES: out[m] = mat_image(m)
    for t in THEME_NAMES: out.update({f'tape_shell_{t}': shell_image(t), f'tape_hubs_{t}': hubs_image(t), f'tape_marks_{t}': marks_image(t)})
    return out

def mark_rects():
    """The marks' rectangles on the landscape screen (x0, y0, x1, y1): the play / pause mark, the repeat arrow, the close screw."""
    c = MARK_PX // 2
    return [(PLAY_AT[0] - c, PLAY_AT[1] - c, PLAY_AT[0] - c + MARK_PX, PLAY_AT[1] - c + MARK_PX), (REPEAT_AT[0] - c, REPEAT_AT[1] - c, REPEAT_AT[0] - c + MARK_PX, REPEAT_AT[1] - c + MARK_PX),
            (SCREW_AT[0] - c, SCREW_AT[1] - c, SCREW_AT[0] - c + MARK_PX, SCREW_AT[1] - c + MARK_PX)]

# ---- text, shared by the mock and the checks ----------------------------------------------------------------------------------
def clock(sec): return '%d:%02d' % divmod(int(sec), 60)

def times_text(pos, length): return clock(pos) + '  -' + clock(length - pos)

def status_line(font, f):
    """'VOL 42 | MP3 320 | 21:07 | 60%': the status bar's volume, the playing format, the clock and the battery (a '+' before it while charging;
    the status bar gives 20 % steps). The largest size that fits (12, 11 px), dropping the clock first, then the format."""
    batt = '%s%d%%' % ('+' if f['charging'] else '', f['batt'])
    for px in (12, 11):
        for parts in ((f['fmt'], f['clock']), (f['fmt'],), ()):
            text = ' | '.join(['VOL %d' % f['vol']] + [p for p in parts if p] + [batt])
            if font.width(text, px) <= STATUS_W: return text, px
    return text, px

if __name__ == '__main__':
    import sys
    out = sys.argv[1] if len(sys.argv) > 1 else '.'
    for n, im in images().items(): im.save(os.path.join(out, n + '.png'), optimize=True); print(n, im.size)
