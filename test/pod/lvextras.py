"""The Extras page drawn by LVGL (patch/lvextras.c), opened from LVGL Home (docs/modules/lvgl.md "Extras")."""
from harness import *   # noqa: F401,F403
import pod_i18n, pod_pages as P
VH = sibling('lvhome')
OVER, WIN, BIG = VH.L.LVS.OVER, VH.WIN, VH.BIG
MENU_FILE = '/mnt/data/m1plus/home-menu'
ROW = 52


class LVX(VH.LVH):
    """LVGL Home at rest; open(): its Extras row."""
    def __init__(self, menu=b'12345\n', **kw):
        super().__init__(files={MENU_FILE: menu}, **kw)
        self.call(PSYMS['homecover_home_stop'], count=BIG); self.settle(); self.tick(80); self.windows['m1plus_lvgl'] = OVER; self.glyphs = []

    def _hook(self, u, address, size, _):
        if self.handlers.get(address) == 'font_get_glyph': self.glyphs.append((u.reg_read(UC_MIPS_REG_A1), u.reg_read(UC_MIPS_REG_A2)))
        return super()._hook(u, address, size, _)

    def show(self):
        self.calls = []; self.call(PSYMS['pod_menu_tap'], a0=len(P.ITEMS), count=BIG); seen = list(self.calls)
        self.top_main = OVER; self.tick(40); self.settle(); self.tick(80); return seen

    def rows(self):
        """The labels of the page's rows as the menu file has them, and the y of each one's middle, the list at its top."""
        out, y = {}, O['NAV_H']
        for kind, key in P.extras_display(*P.parse_menu_full(self.fs.get(MENU_FILE)))[0]:
            if kind == 'row': out[P.ITEMS[key].label] = y + ROW // 2
            y += 40 if kind == 'hdr' else ROW
        return out

    def count(self):
        a = self.alloc(8); return self.call(PSYMS['menu_extras_items'], a0=self.alloc(64), a1=self.alloc(64), a2=self.alloc(64), a3=a, count=100000)

    def leave(self):
        for fn in ('hm_extras_gone', 'lvh_on_destroy'): self.call(PSYMS[fn], a0=OVER, a1=0, count=BIG)   # (both are bound to it; the machine keeps one)
        self.top_main = WIN; self.tick(40); self.settle(); self.tick(80)


names = lambda calls: [c[0] for c in calls]
wins = lambda calls: [c[1] for c in calls if c[0] == 'window_open']


def open_tests(ctx):
    """The page, its groups and rows, and what each opens."""
    expect = ctx.expect
    m = LVX(); home = m.frame(); seen = m.show(); rows = m.rows()
    expect(wins(seen) == ['m1plus_lvgl'], f'Home\'s Extras row opens it in an LVGL window ({wins(seen)})')
    expect(m.count() == len(rows) == len(P.ITEMS) - 6 and 'Settings' not in rows and 'Albums' not in rows, f'the items Home does not show, without Settings ({len(rows)})')
    lit = lambda y: sum(m.px(x, y0) & 0xff > 0x60 for x in range(16, 44) for y0 in range(y - 14, y + 14))
    expect(all(lit(y) > 20 for y in rows.values() if y < 440), 'each row has its glyph')
    # Tapping a settings/shuffle row or the navbar Settings button opens it in LVGL (nested window)
    OVER2 = OVER + 0x1000
    m.windows['m1plus_lvgl'] = OVER2
    calls = m.tap_at(150, rows['Shuffle']); expect('m1plus_lvgl' in wins(calls), f'a tap opens the item ({wins(calls)})')
    m.call(PSYMS['lvh_on_destroy'], a0=OVER2, a1=0, count=BIG); m.top_main = OVER; m.tick(40); m.settle()
    calls = m.tap_at(236, 25); m.top_main = OVER2; expect('m1plus_lvgl' in wins(calls) and m.call(PSYMS['lvset_active_page'], count=BIG) == P.SETTINGS_PAGE_INDEX, f'the navbar has Settings ({wins(calls)})')
    m.call(PSYMS['lvh_on_destroy'], a0=OVER2, a1=0, count=BIG); m.top_main = OVER; m.tick(40); m.settle()
    calls = m.tap_at(30, 25); expect('navigator_back' in names(calls), 'and Back')
    m.leave(); expect(m.on() and m.frame() == home, 'Home stands where it was')
    # Tapping the Now Playing row in Extras opens LVGL Now Playing (not the old stock playing_page) when a track plays
    m2 = LVX(); m2.show(); r2 = m2.rows()
    rec = m2.record(album='Kind of Blue', artist='Miles Davis', path='/mnt/mmc/m/0.flac', title='So What')
    m2.songs = [rec]; m2.play([rec], 0); m2.reports(0, at=(10, 120))
    m2.tap_at(150, r2['Now Playing']); m2.settle()
    expect(m2.call(PSYMS['lvp_on'], count=1000) == 1, 'Extras Now Playing row opens LVGL Now Playing')
    m2.leave()
    longest = max((len((pod_i18n.tr(loc, pod_i18n.key_for(t)) or t).encode()), t, loc) for loc in pod_i18n.LOCALES for t in P.EXTRAS_TITLES)
    expect(longest[0] < 32, f'a heading fits its buffer in every language ({longest})')


def change_tests(ctx):
    """The list follows Settings.The list follows Settings, and the page goes to the AWTK one in Light Mode."""
    expect = ctx.expect
    m = LVX(); m.show(); n, still = len(m.rows()), m.frame()
    m.top_main = 0x20001000; m.tick(2); m.fs[MENU_FILE] = b'12345-6\n'; m.top_main = OVER; m.tick(5); m.settle(); m.tick(80)
    expect(len(m.rows()) == n - 1 and m.frame() != still, 'an item turned off in Settings is gone')
    m.top_main = 0x20001000; m.tick(2); m.fs[MENU_FILE] = b'12345\n'; m.top_main = OVER; m.tick(5); m.settle(); m.tick(80); expect(m.frame() == still, 'and back')
    m = LVX(); m.show(); m.leave(); kept = sum(m.owned.values()); m.show(); m.leave(); expect(sum(m.owned.values()) == kept and m.on(), f'closed, it leaves nothing ({kept}, {sum(m.owned.values())})')


SECTIONS = [open_tests, change_tests]
