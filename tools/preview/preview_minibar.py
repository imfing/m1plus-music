"""The mini player pill as the payload draws it, for the lock screen's mini layout (tools/preview/preview_lockscreen.py): the backdrop blur (the bit-exact model tools/pod_blur.py) of what is under the pill, the translucent glass image, the 36 px cover with
rounded corners, title and artist cut to their boxes, the white play / pause and next glyphs. The numbers are patch/offsets.inc MB_*. Approximate, not AWTK.
"""
import os, sys
from PIL import Image, ImageDraw
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cdefs, pod_blur

O = cdefs.defines(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'patch', 'offsets.inc'))
TITLE_PX, ARTIST_PX, ARTIST_RGB = 17, 16, (0xD0, 0xD0, 0xD0)


def rounded_cover(art):
    """art (MB_ART px RGBA) with its MB_ART_R px corners rounded (drawn 4x and reduced)."""
    k = 4
    mask = Image.new('L', (O['MB_ART'] * k, O['MB_ART'] * k), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, O['MB_ART'] * k - 1, O['MB_ART'] * k - 1), radius=O['MB_ART_R'] * k, fill=255)
    art = art.copy()
    art.putalpha(mask.resize((O['MB_ART'], O['MB_ART']), Image.LANCZOS))
    return art


def blur_under(im, ox, oy):
    """The backdrop blur on the RGB565 pixels under the pill at (ox, oy) in im (RGBA, opaque there)."""
    px = im.convert('RGB').load()
    def get(x, y):
        r, g, b = px[ox + x, oy + y]
        return (r >> 3) << 11 | (g >> 2) << 5 | (b >> 3)
    for (x, y), v in pod_blur.blur(get).items():
        r, g, b = v >> 11, v >> 5 & 63, v & 31
        im.putpixel((ox + x, oy + y), (r << 3 | r >> 2, g << 2 | g >> 4, b << 3 | b >> 2, 255))


def draw(im, ox, oy, img, text, clip, title, artist, art, playing=True, blur=True, radio=False):
    """The pill at (ox, oy) of im. img(name) -> RGBA of an asset image; text(im, x, centre_y, string, px, rgb or None) draws a left-aligned line; clip(string, px, width) -> the
    string cut to the box; art: the cover (MB_ART px RGBA, not yet rounded)."""
    if blur: blur_under(im, ox, oy)
    im.alpha_composite(img('mb_glass'), (ox, oy))
    im.alpha_composite(rounded_cover(art), (ox + O['MB_ART_X'], oy + O['MB_ART_Y']))
    x = ox + O['MB_TEXT_X']
    text(im, x, oy + O['MB_TITLE_Y'] + O['MB_TITLE_H'] / 2, clip(title, TITLE_PX, O['MB_TEXT_W']), TITLE_PX, None)
    text(im, x, oy + O['MB_ARTIST_Y'] + O['MB_ARTIST_H'] / 2, clip(artist, ARTIST_PX, O['MB_TEXT_W']), ARTIST_PX, ARTIST_RGB)
    play_ic = ('mb_stop' if radio else 'mb_pause') if playing else 'mb_play'
    next_ic = 'mb_next_off' if radio else 'mb_next'
    for name, bx in ((play_ic, O['MB_PLAY_X']), (next_ic, O['MB_NEXT_X'])):
        g = img(name)
        im.alpha_composite(g, (ox + bx + (O['MB_BTN_W'] - g.width) // 2, oy + (O['MB_H'] - g.height) // 2))
