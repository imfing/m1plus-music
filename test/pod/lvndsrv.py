"""LVGL Subsonic Server Sign-In text inputs (patch/lvndsrv.c, patch/lvgl/lvcard.c):
   Clear button and tap-to-move-cursor across URL, Username, and Password fields."""
from harness import *   # noqa: F401,F403

NET = sibling('lvnet')


def _kb_text(m):
    addr = m.call(PSYMS['lvkb_text'], count=100000)
    return m.read_cstr(addr) if addr else ''


def field_tests(ctx):
    """Subsonic Sign-In: clear button resets URL / clears Username & Password, tap-to-move-cursor moves caret."""
    expect = ctx.expect
    m = NET.LVNDSrv(configured=False, wifi=4)
    r, _ = m.open_login()
    expect(r == 0, f'lvndlogin_open succeeds ({r})')

    # Field 0 (URL, y=60..120, center y=90, prefilled "http://"): type "abc" -> tap clear (x=284, y=90) -> resets to "http://"
    NET._type_str(m, 'abc')
    expect(_kb_text(m) == 'http://abc', f'URL typed http://abc ({_kb_text(m)!r})')
    m.tap_at(284, 90); NET._rest(m)
    expect(_kb_text(m) == 'http://', f'URL clear button restores clear_val http:// ({_kb_text(m)!r})')

    # Advance to Field 1 (Username, y=120..180, center y=150): type "bob", tap start (x=28, y=150), type "a" -> "aBob"
    NET._type_str(m, 'nd')
    m.tap_at(*NET.KB_GO_XY); m.settle()
    NET._type_str(m, 'bob')
    expect(_kb_text(m) == 'Bob', f'Username typed Bob ({_kb_text(m)!r})')
    m.tap_at(28, 150); NET._rest(m)
    NET._type_str(m, 'a')
    expect(_kb_text(m) == 'aBob', f'Username tap-to-move-cursor moved caret to start ({_kb_text(m)!r})')
    # Clear Username (x=284, y=150)
    m.tap_at(284, 150); NET._rest(m)
    expect(_kb_text(m) == '', f'Username clear button emptied field ({_kb_text(m)!r})')

    # Re-enter username and advance to Field 2 (Password, y=180..240, center y=210)
    NET._type_str(m, 'bob')
    m.tap_at(*NET.KB_GO_XY); m.settle()
    NET._type_str(m, 'pass')
    expect(_kb_text(m) == 'pass', f'Password typed pass ({_kb_text(m)!r})')
    # Clear button on Password sits to the left of Show/Hide (x=224..260 -> tap x=242, y=210)
    m.tap_at(242, 210); NET._rest(m)
    expect(_kb_text(m) == '', f'Password clear button emptied field ({_kb_text(m)!r})')
    # Type "pass", reveal via Show (x=285, y=210), tap start (x=28, y=210), type "x" -> "xpass"
    NET._type_str(m, 'pass')
    m.tap_at(285, 210); NET._rest(m)
    m.tap_at(28, 210); NET._rest(m)
    NET._type_str(m, 'x')
    expect(_kb_text(m) == 'xpass', f'Password tap-to-move-cursor moved caret to start ({_kb_text(m)!r})')

    m.destroy()
    expect(not m.bitmaps, f'Sign-In destroy frees all bitmaps ({m.bitmaps})')

    # Password eye icon polarity matches AWTK ndserver.c: hidden -> wf_eyeoff, shown -> wf_eye
    me = NET.LVNDSrv(configured=False, wifi=4)
    me.images['wf_eyeoff'] = (22, 22, bytes((220, 20, 20, 255)) * (22 * 22))
    me.images['wf_eye'] = (22, 22, bytes((20, 220, 20, 255)) * (22 * 22))
    r, _ = me.open_login()
    expect(r == 0, f'lvndlogin_open succeeds for eye check ({r})')
    NET._type_str(me, 'nd')
    me.tap_at(*NET.KB_GO_XY); me.settle()
    NET._type_str(me, 'bob')
    me.tap_at(*NET.KB_GO_XY); me.settle()
    NET._type_str(me, 'pass')
    px_hid = me.px(282, 210)
    me.tap_at(285, 210); NET._rest(me)
    px_vis = me.px(282, 210)
    me.destroy()
    expect((px_hid & 0xff) > 180 and ((px_hid >> 8) & 0xff) < 60,
           f'hidden Subsonic password draws wf_eyeoff ({px_hid:#x})')
    expect(((px_vis >> 8) & 0xff) > 180 and (px_vis & 0xff) < 60,
           f'shown Subsonic password draws wf_eye ({px_vis:#x})')


SECTIONS = [field_tests]
