"""LVGL Wi-Fi text inputs, translated Show/Hide, slider & Battery chart vertical-scroll disambiguation,
   and Settings smooth navbar title fade + top fade mask."""
import os
from PIL import Image
from harness import *   # noqa: F401,F403
import pod_pages as P

L = sibling('lvgl')
NET = sibling('lvnet')
WF = sibling('wifipage')
SET = sibling('lvset')
EX = sibling('lvextra_pages')
PEQ = sibling('lvpeq')
BIG = 200000000


def _kb_text(m):
    addr = m.call(PSYMS['lvkb_text'], count=100000)
    return m.read_cstr(addr) if addr else ''


def _make_supp():
    s = WF.Supp(
        ours=True,
        scan=[
            (-45, '[WPA2-PSK-CCMP][ESS]', b'Home'),
            (-55, '[WPA2-PSK-CCMP][ESS]', b'Cafe'),
        ],
        known=[(b'Home', {'key_mgmt': 'WPA-PSK', 'psk': '"secret123"'})],
    )
    s.state, s.cur, s.ip = 'COMPLETED', 0, '192.168.1.20'
    return s


def field_tests(ctx):
    """Wi-Fi WF_PASS & WF_OTHER: clear button clears text, tap-to-move-cursor inserts inside text, Show/Hide translates."""
    expect = ctx.expect

    # 1. WF_PASS: type password -> tap clear (×) left of Show/Hide -> clears; type -> tap left of text -> moves caret
    m = NET.LVWifi(supp=_make_supp(), wifi_on=1)
    r, _ = m.open_wifi()
    expect(r == 0, 'lvwifi_open succeeds')
    # Tap Cafe (collapsed y0=60: 60 + 52 + 52 + 34 + 26 = 224) -> WF_PASS (note ~37px + field y=97..157, center y=127)
    m.tap_at(120, 224); NET._rest(m)
    NET._type_str(m, 'abcd')
    expect(_kb_text(m) == 'abcd', f'typed password abcd ({_kb_text(m)!r})')
    # Clear button on password field sits to the left of Show/Hide (Show is x=260..304 -> clear is x=224..260 -> tap x=242)
    m.tap_at(242, 127); NET._rest(m)
    expect(_kb_text(m) == '', f'WF_PASS clear button empties password ({_kb_text(m)!r})')

    # Type "abcd", reveal password (tap Show at x=285, y=127), tap near left edge of field (x=28) -> caret moves to 0 -> type "z" -> "zabcd"
    NET._type_str(m, 'abcd')
    m.tap_at(285, 127); NET._rest(m)
    m.tap_at(28, 127); NET._rest(m)
    NET._type_str(m, 'z')
    expect(_kb_text(m) == 'zabcd', f'WF_PASS tap-to-move-cursor moved caret to start ({_kb_text(m)!r})')
    m.destroy()
    expect(not m.bitmaps, f'WF_PASS destroy frees bitmaps ({m.bitmaps})')

    # 2. WF_OTHER: non-password Name field clear button sits at right edge (x=266..302 -> tap x=284, y=90)
    m = NET.LVWifi(supp=_make_supp(), wifi_on=1)
    m.open_wifi()
    # Other... row (collapsed y0=60): 60 + 52(sw) + 52(Home) + 34(hdr) + 52(Cafe) + 26 = 276
    m.tap_at(120, 276); NET._rest(m)
    NET._type_str(m, 'mesh')
    expect(_kb_text(m) == 'Mesh', f'WF_OTHER typed Mesh ({_kb_text(m)!r})')
    m.tap_at(284, 90); NET._rest(m)
    expect(_kb_text(m) == '', f'WF_OTHER clear button empties Network Name ({_kb_text(m)!r})')
    NET._type_str(m, 'net')
    m.tap_at(28, 90); NET._rest(m)
    NET._type_str(m, 'x')
    expect(_kb_text(m) == 'xNet', f'WF_OTHER tap-to-move-cursor inserts at start ({_kb_text(m)!r})')
    m.destroy()
    expect(not m.bitmaps, f'WF_OTHER destroy frees bitmaps ({m.bitmaps})')

    # 3. Eye button on WF_PASS: translated Show/Hide fallback (no icons) AND wf_eye/wf_eyeoff icon toggle when assets exist
    def pass_eye_check(lang, with_icons=False):
        mw = NET.LVWifi(supp=_make_supp(), wifi_on=1)
        if with_icons:
            for name in ('wf_eye', 'wf_eyeoff'):
                with Image.open(os.path.join(NET.XX, f'{name}.png')) as im:
                    mw.images[name] = (*im.size, im.convert('RGBA').tobytes())
        mw.set_language(lang)
        mw.open_wifi()
        mw.tap_at(120, 224); NET._rest(mw)
        NET._type_str(mw, 'pass')
        buf = mw.alloc(64)
        mw.u.mem_write(buf, bytes(64))
        mw.call(PSYMS['lvwi_item'], a0=1, a1=buf, count=2000000)
        fl0 = int.from_bytes(mw.u.mem_read(buf + 2, 2), 'little')
        raw0 = mw.frame()
        crop0 = b''.join(raw0[(y * 320 + 230) * 4:(y * 320 + 308) * 4] for y in range(95, 160))
        mw.tap_at(285, 127); NET._rest(mw)
        mw.u.mem_write(buf, bytes(64))
        mw.call(PSYMS['lvwi_item'], a0=1, a1=buf, count=2000000)
        fl1 = int.from_bytes(mw.u.mem_read(buf + 2, 2), 'little')
        raw1 = mw.frame()
        crop1 = b''.join(raw1[(y * 320 + 230) * 4:(y * 320 + 308) * 4] for y in range(95, 160))
        sw = undo(mw.read_cstr(mw.word(PSYMS['lvu_host'] + 56)))
        hw = undo(mw.read_cstr(mw.word(PSYMS['lvu_host'] + 60)))
        mw.destroy()
        expect(not mw.bitmaps, f'WF_PASS ({lang}, icons={with_icons}) destroy frees bitmaps')
        return crop0, crop1, sw, hw, fl0, fl1

    en_show, _, en_sw, en_hw, en_f0, en_f1 = pass_eye_check('en_US')
    zh_show, _, zh_sw, zh_hw, zh_f0, zh_f1 = pass_eye_check('zh_CN')
    fr_show, fr_hide, fr_sw, fr_hw, fr_f0, fr_f1 = pass_eye_check('fr_FR')
    ic_show, ic_hide, _, _, ic_f0, ic_f1 = pass_eye_check('en_US', with_icons=True)
    expect((en_sw, en_hw) == ('Show', 'Hide') and (zh_sw, zh_hw) == ('显示', '隐藏')
           and (fr_sw, fr_hw) == ('Afficher', 'Masquer'),
           f'lvu_host show/hide words translated (en={en_sw!r}/{en_hw!r}, zh={zh_sw!r}/{zh_hw!r}, fr={fr_sw!r}/{fr_hw!r})')
    expect((en_f0 & 0x80) == 0 and (en_f1 & 0x80) != 0 and (zh_f0 & 0x80) == 0 and (zh_f1 & 0x80) != 0
           and (fr_f0 & 0x80) == 0 and (fr_f1 & 0x80) != 0 and (ic_f0 & 0x80) == 0 and (ic_f1 & 0x80) != 0,
           f'Show/Hide tap toggles LVC_F_PASS_SHOW ({en_f0:#x}->{en_f1:#x}, {zh_f0:#x}->{zh_f1:#x}, {fr_f0:#x}->{fr_f1:#x}, ic={ic_f0:#x}->{ic_f1:#x})')
    expect(en_show != zh_show and en_show != fr_show and fr_show != fr_hide,
           'WF_PASS Show/Hide fallback renders translated strings (en_US vs zh_CN vs fr_FR, Afficher -> Masquer)')
    expect(ic_show != ic_hide and ic_show != en_show,
           'WF_PASS draws wf_eye / wf_eyeoff icons when assets are loaded')

    # 4. Verify eye icon polarity matches AWTK wifipage.c: hidden -> wf_eyeoff, shown -> wf_eye
    ms = NET.LVWifi(supp=_make_supp(), wifi_on=1)
    ms.images['wf_eyeoff'] = (22, 22, bytes((220, 20, 20, 255)) * (22 * 22))   # red = crossed eye (hidden)
    ms.images['wf_eye'] = (22, 22, bytes((20, 220, 20, 255)) * (22 * 22))      # green = open eye (shown)
    ms.open_wifi()
    ms.tap_at(120, 224); NET._rest(ms)
    NET._type_str(ms, 'pass')
    px_hid = ms.px(282, 127)   # RGBA little-endian: R in low byte, G in byte 1
    ms.tap_at(285, 127); NET._rest(ms)
    px_vis = ms.px(282, 127)
    ms.destroy()
    expect((px_hid & 0xff) > 180 and ((px_hid >> 8) & 0xff) < 60,
           f'hidden Wi-Fi password draws wf_eyeoff ({px_hid:#x})')
    expect(((px_vis >> 8) & 0xff) > 180 and (px_vis & 0xff) < 60,
           f'shown Wi-Fi password draws wf_eye ({px_vis:#x})')


def scroll_and_fade_tests(ctx):
    """Slider & Battery chart vertical-scroll disambiguation, plus Settings smooth small navbar title fade & top fade mask."""
    expect = ctx.expect

    # 1. Slider vertical-scroll disambiguation on PEQ Band editor (scrollable page with Frequency/Gain/Q sliders)
    m = PEQ.LVPEQ()
    m.open_hub()
    m.tap_at(160, 235); m.settle()   # select Studio.txt so EQ_STATE is persisted
    m.tap_at(160, 355); m.settle()   # Hub -> Presets
    m.tap_at(160, 176); m.settle()   # Presets -> Studio
    m.tap_at(160, 380); m.settle()   # Studio -> Band 0
    gain_before = m.state()['preset']['bands'][0][3]
    off_before = m.call(PSYMS['lvc_off'], count=10000)
    # Start a vertical drag right over Gain slider track (item 3, track at y=370, x=160)
    m.point('down', 160, 370); m.tick(2)
    for y in (350, 320, 280, 240):
        m.point('move', 160, y); m.tick(2)
    m.point('up', 160, 240); m.settle()
    gain_after_v = m.state()['preset']['bands'][0][3]
    off_after_v = m.call(PSYMS['lvc_off'], count=10000)
    expect(abs(gain_after_v - gain_before) < 0.01 and off_after_v > off_before,
           f'vertical drag over slider scrolls page (off {off_before}->{off_after_v}) without changing gain ({gain_before}->{gain_after_v})')
    # Scroll back to top via drag down, then horizontal drag on Gain slider DOES change gain
    m.point('down', 160, 180); m.tick(2)
    for y in (230, 300, 380):
        m.point('move', 160, y); m.tick(2)
    m.point('up', 160, 380); m.settle()
    m.point('down', 160, 370); m.tick(2)
    for x in (180, 210, 240):
        m.point('move', x, 370); m.tick(2)
    m.point('up', 240, 370); m.settle()
    gain_after_h = m.state()['preset']['bands'][0][3]
    expect(gain_after_h > gain_before + 1.5, f'horizontal drag on slider changes gain ({gain_before}->{gain_after_h})')
    m.destroy()
    expect(not m.bitmaps, f'PEQ slider scroll test destroy frees bitmaps ({m.bitmaps})')

    # 2. Battery chart vertical-scroll disambiguation: vertical drag over 48-bar level chart scrolls page
    mb = EX.LVEX()
    mb.fs[EX.BH_FILE] = b'1\n'
    mb.call(PSYMS['bh_poll'], count=4000000)
    mb.bh_step(0, lit=True, status=b'Charging\n', gauge=70)
    for k in range(1, 10):
        mb.bh_step(300, lit=(k % 2 == 0), play=(1 if k % 2 else 0), status=b'Charging\n', gauge=70 + k * 2)
    mb.screen(True)
    r = mb.call(PSYMS['lvbh_open'], count=BIG)
    mb.settle()
    expect(r == 0, 'lvbh_open opens with data')
    # Level chart sits at y=240..395 when has_sum==0; vertical drag starting on the chart scrolls page
    off0 = mb.call(PSYMS['lvc_off'], count=10000)
    mb.point('down', 160, 310); mb.tick(2)
    for y in (285, 255, 225, 195):
        mb.point('move', 160, y); mb.tick(2)
    mb.point('up', 160, 195); mb.settle()
    off1 = mb.call(PSYMS['lvc_off'], count=10000)
    expect(off1 > off0 + 30, f'vertical drag over Battery level chart scrolls page ({off0}->{off1})')
    mb.destroy()
    expect(not mb.bitmaps, f'Battery chart scroll test destroy frees bitmaps ({mb.bitmaps})')

    # 3. Settings small navbar title smooth fade (intermediate brightness between off=0 and off>=50) + top fade mask
    ms = SET.LVSET()
    r, _ = ms.open_idx(P.SETTINGS_PAGE_INDEX)
    expect(r == 0, 'Settings opens for smooth title fade check')

    def nav_title_peak():
        return max((ms.px(x, y) & 0xff) for y in range(12, 38) for x in range(60, 160))

    # Opens collapsed (off == SG_TITLE_H == 52, small title opaque); pull down to off=0 to test smooth fade
    expect(ms.call(PSYMS['lvc_off'], count=10000) == 52 and nav_title_peak() > 220,
           f'Settings starts collapsed with opaque small title (off={ms.call(PSYMS["lvc_off"], count=10000)}, peak={nav_title_peak()})')
    ms.point('down', 160, 140); ms.tick(2)
    for y in (165, 195, 225, 250):
        ms.point('move', 160, y); ms.tick(2)
    ms.point('up', 160, 250); ms.settle()
    p0 = nav_title_peak()
    # Hold finger at an intermediate scroll offset (~34 px, mid fade between 22 and 46)
    ms.point('down', 160, 300); ms.tick(2)
    for y in (290, 280, 270, 261):
        ms.point('move', 160, y); ms.tick(2)
    off_mid = ms.call(PSYMS['lvc_off'], count=10000)
    p_mid = nav_title_peak()
    # Continue dragging past SG_COLLAPSE (46) so title reaches full opacity and card scrolls under top fade mask
    for y in (240, 210, 180):
        ms.point('move', 160, y); ms.tick(2)
    off_full = ms.call(PSYMS['lvc_off'], count=10000)
    p_full = nav_title_peak()
    top_luma = ms.px(160, 51) & 0xff
    mid_luma = ms.px(160, 80) & 0xff
    ms.point('up', 160, 180); ms.settle()
    expect(p0 < 10 and 25 <= off_mid <= 43 and 40 < p_mid < 220 and off_full >= 50 and p_full > 220,
           f'Settings small navbar title fades smoothly (off0->p0:{p0}, off={off_mid}->p_mid:{p_mid}, off={off_full}->p_full:{p_full})')
    expect(mid_luma > top_luma, f'top fade mask softens scrolled card behind navbar (y=51:{top_luma} < y=80:{mid_luma})')
    ms.destroy()
    expect(not ms.bitmaps, f'Settings fade test destroy frees bitmaps ({ms.bitmaps})')


SECTIONS = [field_tests, scroll_and_fade_tests]
