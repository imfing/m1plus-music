"""Manual shots, chapters 1 and 2 (Getting Started, Extras): Home, the mini player, Software Update, Update Library (tools/preview/preview_manual.py).
Real frames of the build (manual_frames.py)."""
import manual_frames as F
from manual_frames import live
from manual_shots_home import home


@live
def home_menu(h): return home(h, bar=False)
@live
def minibar(h): return home(h)


def _find(m, text, lo, hi):
    """Where the text stands in the payload's mapped memory."""
    for a, b, _ in m.u.mem_regions():
        a, b = max(a, lo), min(b + 1, hi)
        if a >= b: continue
        held = bytes(m.u.mem_read(a, b - a)); at = held.find(text)
        while at >= 0: yield a + at; at = held.find(text, at + 1)


@live
def software_update(h):
    X = h.sibling('lvextra_pages'); m = F.machine(X.LVEX)
    tag = h.pod.TAG.encode() + b'\0'
    for at in _find(m, tag, min(v for v in h.PSYMS.values() if v > 0xa00000), max(h.PSYMS.values())): m.u.mem_write(at, b'V2.1-1.12.0\0'.ljust(len(tag), b'\0'))   # (a dev build's tag is not a release's)
    F.answers(m, pn_up_state=2, pn_up_result=2, pn_up_tag='1.13.0')   # checked, a newer release found
    m.call(h.PSYMS['lvupdate_open'], count=X.BIG); return F.rest(m)


@live
def update_library(h): return F.settings(h, 'm1plus_libupdate', says=dict(toolsGetDbTableNumber=1284))


@live
def library_build(h):
    """Home on the first visit after a scan: "Preparing covers" with its bar and the stop x above the menu."""
    m = home(h, bar=False, recent=()); O = h.O; text = m.cstr('Preparing covers 336/840'); at = h.PSYMS['homecover_home']; base = m._hook
    from unicorn.mips_const import UC_MIPS_REG_A0, UC_MIPS_REG_PC, UC_MIPS_REG_RA
    m.handlers[at] = 'pill'

    def hook(u, address, size, user):
        if address != at: return base(u, address, size, user)
        a = u.reg_read(UC_MIPS_REG_A0); m.setword(a + 480, text); m.setword(a + 484, O['HC_BW'] * 4 // 10); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
    m._hook = hook; m.call(h.PSYMS['lvhome_changed'], count=1000000); return F.rest(m)


def _extras(h, down=0):
    """The Extras page over Home, `down` drags towards its end."""
    X = h.sibling('lvextras'); m = home(h, recent=()); m.windows['m1plus_lvgl'] = X.OVER
    m.call(h.PSYMS['pod_menu_tap'], a0=len(X.P.ITEMS), count=X.VH.BIG); m.top_main = X.OVER; F.rest(m)
    for _ in range(down): F.drag(m, 430, 60)
    return F.rest(m)


@live
def extras(h): return _extras(h)
@live
def extras_mid(h): return _extras(h, 1)
@live
def extras_end(h): return _extras(h, 4)


SHOTS = {'extras': extras, 'extras-mid': extras_mid, 'extras-end': extras_end, 'library-build': library_build, 'home-menu': home_menu, 'minibar': minibar,
         'software-update': software_update, 'update-library': update_library}
