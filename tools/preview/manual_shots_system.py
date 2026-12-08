"""Manual shots, chapters 9-11 (streaming, connectivity/display/power, Settings reference) (tools/preview/preview_manual.py)."""
import os
from PIL import Image, ImageDraw
import manual_sample as M


def _page(c, key, **kw):
    import preview_settings as PS
    return c.bar(PS.draw_page(c.s, key, **kw))


def _logo(i=0, n=192):
    """A stand-in station logo (used offline): a coloured disc with broadcast arcs on the white card the player gives logos."""
    k = 4; big = n * k
    im = Image.new('RGBA', (big, big), (255, 255, 255, 255)); d = ImageDraw.Draw(im)
    col = [(214, 64, 52), (30, 110, 190), (40, 150, 90), (120, 70, 170)][i % 4]
    d.ellipse((big * .1, big * .1, big * .9, big * .9), fill=col)
    cx, cy = big * .38, big * .62
    d.ellipse((cx - big * .05, cy - big * .05, cx + big * .05, cy + big * .05), fill='white')
    for r in (.17, .29):
        box = (cx - big * r, cy - big * r, cx + big * r, cy + big * r)
        d.arc(box, 270, 360, fill='white', width=int(big * .05))
    return im.resize((n, n), Image.LANCZOS)


# ---- Radio ----------------------------------------------------------------------------------------------------------
STATIONS = [('BBC Radio 3', 'United Kingdom · AAC 128k'), ('Radio Paradise', 'United States · AAC 128k'), ('FIP', 'France · AAC 192k'),
            ('SWR3', 'Germany · MP3 128k'), ('Triple J', 'Australia · AAC 64k'), ('SomaFM Groove Salad', 'United States · MP3 128k')]


def _real_logo(name, n):
    """The station's real logo (manual_sample.art_image) at n px on the white card the player gives logos; None offline."""
    im = M.art_image('station', name)
    return im.resize((n, n), Image.LANCZOS).convert('RGBA') if im else None


def radio(c):
    import preview_radio as R
    real = [_real_logo(n, R.COVER) for n, _ in STATIONS]
    R.STATIONS = [(n, sub, True) for n, sub in STATIONS]
    R.synthetic_logo = lambda i, n=R.COVER: (_real_logo(STATIONS[i][0], n) if real[i] else None) or _logo(i, n)
    return c.bar(R.list_page(c.s, 'My Stations'))


def radio_np(c):
    import preview_radionp as RN, preview_nowplaying as PN, awtk_ui
    raw = c.raw
    root = awtk_ui.parse(open(os.path.join(raw, 'ui', 'm1plus_radionp.bin'), 'rb').read())
    root.find('rn_live').remove('visible')
    for st in ('normal', 'pressed'): root.find('btn_play').set(f'style:{st}:bg_image', 'rn_stop' + ('_down' if st == 'pressed' else ''))
    p = RN.RadioPainter(raw); p.logo = (_real_logo('SomaFM Groove Salad', 528) or _logo(0, 528)).convert('RGB'); p.tint = RN.logo_tone(p.logo)
    title, artist = M.NOW[0], M.NOW[1]
    p.sample = {'rn_title': 'SomaFM Groove Salad', 'rn_artist': f'{artist} – {title}', 'rn_live_tx': 'LIVE'}
    im = p.render(root, 0).convert('RGBA')
    return c.bar(im.crop((0, PN.BAR, im.width, im.height)))


# ---- Subsonic ---------------------------------------------------------------------------------------------------------
def subsonic_root(c):
    import preview_ndroot as N
    return c.bar(N.page(c.s))


def _index():
    arts = {}
    for al, ar, *_ in M.ALBUMS: arts.setdefault(ar, 0); arts[ar] += 1
    out = {}
    for ar in sorted(arts, key=lambda a: (a[4:] if a.startswith('The ') else a).lower()):
        k = (ar[4:] if ar.startswith('The ') else ar)[0].upper()
        out.setdefault(k, []).append((ar, arts[ar]))
    return [it for k, v in sorted(out.items()) for it in [('hdr', k)] + [('dir', n, True) for n, _ in v]]


def subsonic_folders(c):
    import preview_ndfolders as F
    return c.bar(F.page(c.s, c.s.strings.get('Folders', 'Folders'), _index(), index=True, root=True))


def subsonic_signin(c):
    import preview_ndserver as S, preview_keyboard as PKV
    im = S.signin_page(c.s, PKV.Page(c.s), ['https://music.example.com', 'demo', 'hunter22'], 2, key='Sign In', dim=False).convert('RGBA')
    ImageDraw.Draw(im).rectangle((0, 0, im.width, 29), fill=(0, 0, 0, 255))   # the page paints its own sample bar: the manual's bar replaces it
    return c.bar(im)


# ---- Scrobbling ---------------------------------------------------------------------------------------------------------
def scrobble_settings(c):
    import preview_scrobble as SC, preview_settings as PS
    return c.bar(PS.draw_page(c.s, SC.SCR, state=SC.scrobbling_state('demo')))


# ---- Wi-Fi, Bluetooth ----------------------------------------------------------------------------------------------------
def wifi_transfer(c):
    import preview_settings as PS
    return _page(c, 'm1plus_wifitransfer', full=True, state=PS.WT_STATE)


def wifi_settings(c):
    import preview_settings as PS
    return c.bar(PS.draw_wifi(c.s, True, PS.WIFI_NETS, scanning=False))


def bluetooth_settings(c):
    import preview_bluetooth as B
    return c.bar(B.draw_bt(c.s, True, B.DEVICES, scanning=False, codec=3))


# ---- Appearance, LED, battery -------------------------------------------------------------------------------------------
def appearance(c):
    return _page(c, 'm1plus_appearance')


def accent_picker(c):
    return _page(c, 'm1plus_accent')


def led_settings(c):
    led = {'shown': {'pod_check3'}, 'values': {'pod_value5': 'Reference'}, 'switches': {'pod_switch4': True}}
    return _page(c, 'm1plus_ledlight', state=led)


def battery_history(c):
    import preview_batthist as BH
    im = BH.page(c.s, 'data', BH.fake_day()).convert('RGBA')
    return c.bar(im.crop((0, 0, im.width, 450)))


def battery_activity(c):
    """The same page scrolled to its end (the Activity chart): the navbar over the last 400 px of the content."""
    import preview_batthist as BH
    im = BH.page(c.s, 'data', BH.fake_day()).convert('RGBA')
    out = im.crop((0, 0, im.width, 450))
    out.paste(im.crop((0, im.height - 400, im.width, im.height)), (0, BH.NAV))
    return c.bar(out)


# ---- Settings ------------------------------------------------------------------------------------------------------------
def settings(c):
    st = {'values': {'pod_value0': 'Home', 'pod_value1': 'AirPods Pro', 'pod_value6': 'Rock'}}
    return _page(c, 'm1plus_settings', state=st)


def settings_library(c):
    return _page(c, 'm1plus_library')


# ---- Listening Stats and Home Screen > Sections (preview_settings.py's painters of the built pages) --------------------------
def stats_week(c):
    import preview_settings as PS
    return _page(c, 'm1plus_listens', state=PS.ls_page_state(0))


def stats_top(c):
    """Most Played (Songs) with songs of the manual's library, so the rows carry the albums' real covers."""
    import preview_settings as PS
    picks = ((1, 0, 23, 6120), (3, 1, 19, 5040), (0, 2, 17, 4380), (2, 0, 14, 3960), (4, 3, 12, 3300), (5, 1, 9, 2040))   # (album, track, plays, seconds)
    songs = [(M.ALBUMS[a][5][t][0], M.ALBUMS[a][1], M.ALBUMS[a][4], plays, secs) for a, t, plays, secs in picks]
    return c.bar(PS.lsk_page(c.s, 0, sample=songs).crop((0, 0, 320, 450)))


def stats_home(c):
    """The end of Home: the Recently Played shelf and the Last 7 Days card under it, the mini player over the page."""
    import preview as P, preview_settings as PS
    title, artist, _album, rgb = M.NOW[:4]
    shelf = [(a[0], a[1], a[4]) for a in M.ALBUMS[:2]]
    return c.bar(P.minibar_page(c.s, title, artist, rgb, shelf=(shelf,), week=PS.ls_home(c.s), scroll=None))


def mainmenu_settings(c):
    """Settings > Home Screen > Main Menu (the default menu): select marks, the shown rows' handles."""
    import preview as P, preview_menucfg as MC
    return c.bar(P.mainmenu_page(c.s, MC.DEFAULT).crop((0, 0, 320, 450)))


def mainmenu_drag(c):
    """Main Menu while Songs is dragged up (the lifted row, the others closed up around the slot)."""
    import preview_menucfg as MC, pod_pages as PP
    return c.bar(MC.dragging(c.s, PP.parse_menu_full(MC.DEFAULT)[0], 4, 1))


def sections_settings(c):
    import preview as P
    return c.bar(P.sections_page(c.s).crop((0, 0, 320, 450)))


SHOTS = {'stats-week': stats_week, 'stats-top': stats_top, 'stats-home': stats_home, 'sections-settings': sections_settings, 'mainmenu-settings': mainmenu_settings, 'mainmenu-drag': mainmenu_drag, 'radio': radio, 'radio-np': radio_np, 'subsonic-root': subsonic_root, 'subsonic-folders': subsonic_folders,
         'subsonic-signin': subsonic_signin, 'scrobble-settings': scrobble_settings, 'wifi-transfer': wifi_transfer,
         'wifi-settings': wifi_settings, 'bluetooth-settings': bluetooth_settings, 'appearance': appearance,
         'accent-picker': accent_picker, 'led-settings': led_settings, 'battery-history': battery_history, 'battery-activity': battery_activity,
         'settings': settings, 'settings-library': settings_library}
