"""Settings > Playback Settings (patch/playset.c, docs/modules/playset.md): our page for stock's All Playback Settings rows. Every state is stock's own and is written the way stock's own click handlers write it, which the
tests check by running stock's handlers under the emulator on the same state and comparing the stored values, the saves and the calls into the player and the driver, in order, with ours."""
import struct
from harness import *   # noqa: F401,F403  (test/patch.py initialises the harness before loading a module)

D = pod.DATA
MCL_GAPLESS, MCL_JUMP = D['MCL_GAPLESS'][0], 0xa0f2fb   # the mcl bytes
MCL_GAIN, MCL_FILTER, MCL_REPLAY, MCL_DSD = 0xa0f32c, 0xa0f31c, 0xa0f328, 0xa0f324   # the mcl words (the getters' reads)
MEM, DIGITAL, USBVOL, LINEOUT, FOLDER, VOLUME = (D[n][0] for n in ('MEMORY_PLAY', 'DIGITAL_FLAG', 'USBVOL_MODE', 'LINEOUT_FLAG', 'FOLDER_COVER', 'G_VOLUME'))
MAXV, BOOTV, BOOTFLAG, BAL, HEADSET = (D[n][0] for n in ('MAX_VOLUME', 'BOOT_VOLUME', 'BOOT_VOLFLAG', 'BALANCE', 'HEADSET_OUTPUT'))   # the loudness words (stock's own)
GETTERS = {'mclGetGaplessMode': 0x5d6288, 'mclGetJumpFolder': 0x5d6224, 'mclGetGainMode': 0x5d62a0, 'mclGetReplayGain': 0x5d62b8, 'mclGetfilter': 0x5d6300, 'mclGetDsdMode': 0x5d62d0}   # run for real: stock's own reads
CLICK, LIST_TABLE = 0x4a0a48, 0x980e60          # stock's playset list click handler (the row item in a0; its name is the row's place), the table from the place to the id
SET_MEM, SET_RG, SET_FILTER, SET_DSD, SET_USB, SET_MODE = 0x4a0068, 0x4a19a8, 0x49f3bc, 0x4a6c58, 0x4b0404, 0x4a05b8   # the sub-pages' set functions (the window in a0, the choice in a1)
ID = {'gain': 0, 'gapless': 9, 'digital': 12, 'foldercover': 15, 'folderskip': 16}   # the list's row ids
WIN = 0x30000000
LEAVES = {0x747030: 'memset', 0x713ad8: 'tk_snprintf', 0x747860: 'atoi'}   # (the PLT stubs stock's code calls through)
SETTERS = ('mclSetGainMode', 'mclSetFilter', 'mclSetReplayGain', 'mclSetDsdMode', 'mclSetJumpFolder', 'mclSetLineOut', 'save_stop_player', 'save_start_player', 'set_devicevolume')   # mocked: recorded, their stores modelled
RECORDED = SETTERS + ('write_int_config', 'mclSetGaplessMode', 'mclSetPlayMode', 'notifyPlayMode', 'dmrSendPlayMode')


class PM(Machine):
    """Stock's handlers and set functions run for real, the mcl getters too (they read the words); the setters are mocked and record their arguments, and model what they store (tools/pod.py FUNCTIONS, docs/modules/playset.md
    "The mcl state words and calls"). Every recorded call is preceded by a snapshot of the state: the order of the stores, the saves and the calls."""
    def __init__(self, gapless=0, jump=1, gain=0, lineout=0, mem=2, digital=0, usbvol=1, folder=1, replay=0, filt=3, dsd=0, way=0, volume=20, maxv=100, bootv=30, flag=0, bal=10, headset=0):
        super().__init__()
        for a, n in LEAVES.items(): self.handlers[a] = n
        for a in GETTERS.values(): self.handlers.pop(a)
        self.snap = []
        self.out_way = way
        for a, v in ((MCL_GAPLESS, gapless), (MCL_JUMP, jump), (LINEOUT, lineout), (DIGITAL, digital), (FOLDER, folder)): self.u.mem_write(a, bytes([v]))
        for a, v in ((MCL_GAIN, gain), (MCL_FILTER, filt), (MCL_REPLAY, replay), (MCL_DSD, dsd), (MEM, mem), (USBVOL, usbvol), (VOLUME, volume), (MAXV, maxv), (BOOTV, bootv), (BAL, bal), (HEADSET, headset)): self.setword(a, v)
        self.u.mem_write(BOOTFLAG, bytes([flag]))

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address)
        if name in RECORDED: self.snap.append(self.state())
        if name == 'tk_snprintf':
            a0, a2, a3 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A2, UC_MIPS_REG_A3))
            text = self.read_cstr(a2) % a3
            u.mem_write(a0, text.encode() + b'\0')
            u.reg_write(UC_MIPS_REG_V0, len(text)); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        if name == 'window_manager_get_top_window':   # (the Gain, Equalizer and Volume & Sound rows ask whether their page is in front: no window is)
            u.reg_write(UC_MIPS_REG_V0, 0); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        if name not in SETTERS: return super()._hook(u, address, size, _)
        a0, a1 =u.reg_read(UC_MIPS_REG_A0), u.reg_read(UC_MIPS_REG_A1)
        if name == 'mclSetGainMode':
            self.calls.append((name, a0, a1))
            if a1: self.setword(MCL_GAIN, a0)                 # (the word only when the second argument asks)
        elif name == 'mclSetFilter':
            self.calls.append((name, a0)); self.setword(MCL_FILTER, a0)
        elif name == 'mclSetReplayGain':
            self.calls.append((name, a0))
            if a0 < 3: self.setword(MCL_REPLAY, a0)
        elif name == 'mclSetDsdMode':
            self.calls.append((name, a0))
            if a0 < 3: self.setword(MCL_DSD, a0)
        elif name == 'mclSetJumpFolder':
            self.calls.append((name, a0)); self.u.mem_write(MCL_JUMP, bytes([a0 & 0xff]))
        elif name == 'set_devicevolume':
            self.calls.append((name, a0))
        else:
            self.calls.append((name, a0) if name in ('mclSetLineOut', 'save_start_player') else (name,))
        u.reg_write(UC_MIPS_REG_V0, 0); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

    def byte(self, a): return self.u.mem_read(a, 1)[0]
    def state(self): return (self.byte(MCL_GAPLESS), self.byte(MCL_JUMP), self.word(MCL_GAIN), self.word(MCL_REPLAY), self.word(MCL_FILTER), self.word(MCL_DSD), self.word(MEM), self.word(USBVOL), self.byte(DIGITAL), self.byte(FOLDER))


def seen(m):
    """What reaches stock's state, the player and the driver, in order."""
    return [c for c in m.calls if c[0] in RECORDED]


def stock_click(m, what):
    """Stock's click handler on the row `what`: the item's name is the row's place, which the list's table maps to the id."""
    place = next(p for p in range(16) if m.word(LIST_TABLE + 4 * p) == ID[what])
    node = m.alloc(0x40); m.setword(node + 0x10, m.cstr(str(place)))
    m.call(CLICK, a0=node, count=3000000)
    return m


def stock_set(m, addr, i):
    m.call(addr, a0=WIN, a1=i, count=3000000)
    return m


def same(expect, mo, ms, what):
    """Ours against stock's: the final state, the calls in order, and the state at each of them."""
    expect(mo.state() == ms.state() and seen(mo) == seen(ms) and mo.snap == ms.snap, f'{what}: state {mo.state()} / {ms.state()}, calls {seen(mo)} / {seen(ms)}, at each call {mo.snap} / {ms.snap}')


def toggle_tests(ctx):
    """The four switches and Gain (stock's list cases) against ours, from every state, and the calls spelled out."""
    expect = ctx.expect
    pins = {a for a, _, _ in pod.PLAYSET_PINS}
    expect(all(a in pins for a in (0x4a0bc4, 0x4a0bd0, 0x4a0bec, 0x4a0bfc, 0x4a0c84, 0x4a0c90, 0x4a0cb8, 0x4a0ccc, 0x4a0ea0, 0x4a0eb0, 0x4a0f30, 0x4a0f6c, 0x4a0f94, 0x4a0fa4, 0x4a0a48, 0x4a0a74)),
           'the click handler, Gapless, Gain, Digital Output, Folder Album Cover and Folder Skip: the reads, the stores, the saves and the setters are pinned')
    expect((D['MEMORY_PLAY'], D['DIGITAL_FLAG'], D['USBVOL_MODE']) == ((0xa0a1e4, 'memory_play'), (0xa0a1e1, 'digital_flag'), (0xa0a1cc, 'usbvol_mode')), 'the words are stock\'s (checked against demo\'s dynsym by the build)')
    # the list's table maps the five places we run to the ids
    m = PM()
    expect([next(p for p in range(16) if m.word(LIST_TABLE + 4 * p) == i) for i in (0, 9, 12, 15, 16)] == [0, 9, 11, 14, 15], 'the list\'s table: Gain 0, Gapless 9 (place 9), Digital Output 12 (place 11), Folder Album Cover 15 (place 14), Folder Skip 16 (place 15)')
    for what, fn, key in (('gapless', 'ps_gapless_toggle', 'gapless'), ('folderskip', 'ps_folderskip_toggle', 'jump'), ('digital', 'ps_digital_toggle', 'digital'), ('foldercover', 'ps_foldercover_toggle', 'folder')):
        for st in (0, 1):
            ms = stock_click(PM(**{key: st}), what)
            mo = PM(**{key: st}); r = mo.call(PSYMS[fn], count=2000000)
            expect(r == 1 - st, f'{what} from {st}: answers the new state')
            same(expect, mo, ms, f'{what} from {st}')
    S = 'PLAYSET'
    for fn, key, st, want in (('ps_gapless_toggle', 'gapless', 0, [('write_int_config', 1, S, 'GAPLESS'), ('mclSetGaplessMode', 1)]), ('ps_gapless_toggle', 'gapless', 1, [('write_int_config', 0, S, 'GAPLESS'), ('mclSetGaplessMode', 0)]),
                              ('ps_folderskip_toggle', 'jump', 1, [('write_int_config', 0, S, 'JUMPFOLDER'), ('mclSetJumpFolder', 0)]), ('ps_digital_toggle', 'digital', 0, [('write_int_config', 1, S, 'DIGITALMODE'), ('mclSetLineOut', 1)]),
                              ('ps_digital_toggle', 'digital', 1, [('write_int_config', 0, S, 'DIGITALMODE'), ('mclSetLineOut', 0)]), ('ps_foldercover_toggle', 'folder', 1, [('write_int_config', 0, S, 'FOLDERCOVER')])):
        m = PM(**{key: st}); m.call(PSYMS[fn], count=2000000)
        expect(seen(m) == want, f'{fn} from {st}: {seen(m)}')
    m = PM(digital=0); m.call(PSYMS['ps_digital_toggle'], count=2000000)
    expect(all(s[8] == 1 for s in m.snap) and len(m.snap) == 2, "Digital Output: the byte is stored before the save runs (stock stores it in the delay slot of the save call)")
    for st, want in ((0, 0), (1, 1)):
        expect(PM(gapless=st).call(PSYMS['ps_gapless'], count=200000) == want and PM(jump=st).call(PSYMS['ps_folderskip'], count=200000) == want and PM(digital=st).call(PSYMS['ps_digital'], count=200000) == want
               and PM(folder=st).call(PSYMS['ps_foldercover'], count=200000) == want, f'the states {st} are shown as {want}')
    # Gain: stock's click toggles the mode, the picker's choice is that click when it differs; Line Out refuses it as stock does
    for gain in (0, 1):
        for new in (0, 1):
            ms = PM(gain=gain)
            if new != gain: stock_click(ms, 'gain')
            mo = PM(gain=gain); r = mo.call(PSYMS['ps_gain_set'], a0=new, count=2000000)
            expect(r == 0, f'Gain {gain} -> {new}: answers 0')
            same(expect, mo, ms, f'Gain {gain} -> {new}')
        expect(PM(gain=gain).call(PSYMS['ps_gain'], count=200000) == gain, f'the mode {gain} is shown')
    for gain in (0, 1):
        ms = stock_click(PM(gain=gain, lineout=1), 'gain')
        mo = PM(gain=gain, lineout=1); r = mo.call(PSYMS['ps_gain_set'], a0=1 - gain, count=2000000)
        expect(r == 0xffffffff and not seen(mo) and not seen(ms) and mo.state() == ms.state() and ms.state()[2] == gain, f'Line Out with the mode {gain}: stock does nothing (no save, no driver call), and ours refuses the choice ({seen(mo)}, {seen(ms)})')
    for lo, want in ((0, 0), (1, 1), (2, 1), (0xff, 1)):
        expect(PM(lineout=lo).call(PSYMS['ps_gain_locked'], count=200000) == want, f'the Line Out byte {lo}: Gain locked {want} (stock tests the whole byte, bnez)')
    m = PM(gain=0); m.call(PSYMS['ps_gain_set'], a0=1, count=2000000)
    expect(seen(m) == [('write_int_config', 1, S, 'GAIN'), ('mclSetGainMode', 1, 1)], f'Gain to High: the save, then mclSetGainMode(1, 1) (store = 1: the word changes): {seen(m)}')
    m = PM(gain=1); m.call(PSYMS['ps_gain_set'], a0=0, count=2000000)
    expect(seen(m) == [('write_int_config', 0, S, 'GAIN'), ('mclSetGainMode', 0, 1)] and m.state()[2] == 0, f'Gain to Low: {seen(m)}')
    for bad in (-1, 2, 99):
        m = PM(gain=0)
        expect(m.call(PSYMS['ps_gain_set'], a0=bad & 0xffffffff, count=200000) == 0xffffffff and not seen(m), f'Gain {bad}: refused, nothing written')


def choice_tests(ctx):
    """Memory Playback, ReplayGain, Digital Filter, DSD Output Mode and USB Volume against stock's sub-page set functions (called when the choice differs, as the pages' click handlers do)."""
    expect = ctx.expect
    pins = {a for a, _, _ in pod.PLAYSET_PINS}
    expect(all(a in pins for a in (0x4a019c, 0x4a01a0, 0x4a1acc, 0x4a1aec, 0x49f4e0, 0x49f500, 0x4a6d8c, 0x4a6d9c, 0x4a6db4, 0x4a6dc4, 0x4a6dd4, 0x4a6dec, 0x4b0528, 0x4b052c, 0x4b054c)),
           'the five set functions: the stores, the saves and the calls are pinned')
    for mem in range(3):
        for new in range(3):
            ms = PM(mem=mem)
            if new != mem: stock_set(ms, SET_MEM, new)
            mo = PM(mem=mem); r = mo.call(PSYMS['ps_memplay_set'], a0=new, count=2000000)
            expect(r == 0, f'Memory Playback {mem} -> {new}: answers 0')
            same(expect, mo, ms, f'Memory Playback {mem} -> {new}')
        expect(PM(mem=mem).call(PSYMS['ps_memplay'], count=200000) == mem, f'the word {mem} is shown')
    for rg in range(3):
        for new in range(3):
            ms = PM(replay=rg)
            if new != rg: stock_set(ms, SET_RG, new)
            mo = PM(replay=rg); mo.call(PSYMS['ps_replaygain_set'], a0=new, count=2000000)
            same(expect, mo, ms, f'ReplayGain {rg} -> {new}')
        expect(PM(replay=rg).call(PSYMS['ps_replaygain'], count=200000) == rg, f'the word {rg} is shown')
    for f in range(8):
        for new in range(8):
            ms = PM(filt=f)
            if new != f: stock_set(ms, SET_FILTER, new)
            mo = PM(filt=f); mo.call(PSYMS['ps_filter_set'], a0=new, count=2000000)
            same(expect, mo, ms, f'Digital Filter {f} -> {new}')
        expect(PM(filt=f).call(PSYMS['ps_filter'], count=200000) == f, f'the filter {f} is shown')
    for way in (0, 1, 2):
        for d in range(3):
            for new in range(3):
                ms = PM(dsd=d, way=way)
                if new != d: stock_set(ms, SET_DSD, new)
                mo = PM(dsd=d, way=way); mo.call(PSYMS['ps_dsd_set'], a0=new, count=2000000)
                same(expect, mo, ms, f'DSD Output Mode {d} -> {new} on output {way}')
    S = 'SYSSET'
    for way, want in ((2, [('write_int_config', 2, S, 'DSDMODE'), ('save_stop_player',), ('mclSetDsdMode', 2), ('save_start_player', 0)]), (0, [('write_int_config', 2, S, 'DSDMODE'), ('mclSetDsdMode', 2)]),
                      (1, [('write_int_config', 2, S, 'DSDMODE'), ('mclSetDsdMode', 2)])):
        m = PM(dsd=0, way=way); m.call(PSYMS['ps_dsd_set'], a0=2, count=2000000)
        expect(seen(m) == want, f'DSD Native on output {way}: {seen(m)}')
    m = PM(dsd=1, way=2); m.call(PSYMS['ps_dsd_set'], a0=1, count=2000000)
    expect(not seen(m), 'the mode that is set: nothing, not even the stop and restart of the player')
    for u in range(2):
        for new in range(2):
            ms = PM(usbvol=u, volume=37)
            if new != u: stock_set(ms, SET_USB, new)
            mo = PM(usbvol=u, volume=37); mo.call(PSYMS['ps_usbvol_set'], a0=new, count=2000000)
            same(expect, mo, ms, f'USB Volume {u} -> {new}')
    m = PM(usbvol=1, volume=37); m.call(PSYMS['ps_usbvol_set'], a0=0, count=2000000)
    expect(seen(m) == [('set_devicevolume', 37), ('write_int_config', 0, S, 'USBVOLMODE')] and m.state()[7] == 0 and m.snap[0][7] == 0, f'USB Volume Fixed: the word, set_devicevolume(volume), the save: {seen(m)}')
    for v, want in ((0, 0), (1, 1), (2, 1), (-1, 1)):
        expect(PM(usbvol=v).call(PSYMS['ps_usbvol'], count=200000) == want, f'the word {v}: USB Volume {want}')
    for fn, ok, n in (('ps_memplay_set', 2, 3), ('ps_replaygain_set', 2, 3), ('ps_filter_set', 7, 8), ('ps_dsd_set', 2, 3), ('ps_usbvol_set', 1, 2), ('ps_playmode_set', 3, 4)):
        for bad in (-1, n, 99):
            m = PM()
            expect(m.call(PSYMS[fn], a0=bad & 0xffffffff, count=200000) == 0xffffffff and not seen(m) and m.state() == PM().state(), f'{fn}({bad}): refused, nothing written')
    for fn, st, want in (('ps_memplay', 9, 0), ('ps_memplay', -1, 0)):
        m = PM(); m.setword(MEM, st & 0xffffffff)
        expect(m.call(PSYMS[fn], count=200000) == want, f'{fn}: the word {st} shows {want}')
    for fn, addr, bad in (('ps_replaygain', MCL_REPLAY, 7), ('ps_filter', MCL_FILTER, 9), ('ps_dsd', MCL_DSD, 5)):
        m = PM(); m.setword(addr, bad)
        expect(m.call(PSYMS[fn], count=200000) == 0, f'{fn}: a word out of range ({bad}) shows the first choice')


def mode_tests(ctx):
    """Play Mode goes through pod_set_mode: stock's sequence (mclSetPlayMode, notifyPlayMode, dmrSendPlayMode, the save of PLAYMODE) for stock's modes, our Shuffle request for 2."""
    expect = ctx.expect
    for cur in (0, 1, 3):
        for new in (0, 1, 3):
            ms = PM(); ms.mode = cur
            if new != cur: stock_set(ms, SET_MODE, new)
            mo = PM(); mo.mode = cur; r = mo.call(PSYMS['ps_playmode_set'], a0=new, count=4000000)
            expect(r == 0 and seen(mo) == seen(ms), f'Play Mode {cur} -> {new}: the same calls as stock\'s set function ({seen(mo)} / {seen(ms)})')
    S = 'PLAYSET'
    m = PM(); m.mode = 3; m.call(PSYMS['ps_playmode_set'], a0=0, count=4000000)
    expect(seen(m) == [('mclSetPlayMode', 0), ('notifyPlayMode',), ('dmrSendPlayMode', 0), ('write_int_config', 0, S, 'PLAYMODE')], f'Play Mode to List Play: {seen(m)}')
    m = PM(); m.mode = 0; m.call(PSYMS['ps_playmode_set'], a0=2, count=4000000)
    expect(('write_int_config', 2, S, 'PLAYMODE') in seen(m) and ('dmrSendPlayMode', 2) in seen(m), f'Play Mode to Shuffle: our request, shown as 2 ({seen(m)})')
    expect(PM().call(PSYMS['ps_playmode'], count=400000) == PM().mode, 'Play Mode shows the mode as pod_play_mode answers')


def settings_tests(ctx):
    """The Settings rows, the page, its seven pickers, the switches and values, the Line Out grey, the refresh on return, the Library row and the assets."""
    expect, P = ctx.expect, pod_pages
    V, PS, LIB = P.SETTINGS_PAGE, P.PLAYSET_PAGE, P.LIBRARY_PAGE
    labels = [r.label for r in V.rows]
    pi = labels.index('Playback Settings')
    expect(V.rows[pi].action == P.ACT_PAGE and V.rows[pi].arg == P.PLAYSET_PAGE_INDEX and P.PAGES[P.PLAYSET_PAGE_INDEX] is P.PLAYSET_PAGE and P.row_kind(V.rows[pi]) == 'link' and labels[pi - 1] == 'EQ' and labels[pi + 1] == 'General'
           and 'Continue Playing' not in labels and 'All Playback Settings' not in labels and not any(r.action == P.ACT_HOME and r.arg == P.HOME_PLAYSET for r in V.rows),
           'Settings > Playback Settings: after EQ, opens our page; Continue Playing moved onto it; the row no longer opens stock\'s list')
    pickers = (P.PSMODE_PAGE, P.PSMEM_PAGE, P.PSGAIN_PAGE, P.PSRG_PAGE, P.PSFILTER_PAGE, P.PSDSD_PAGE, P.PSUSB_PAGE)
    expect(P.PAGES[P.PLAYSET_PAGE_INDEX] is PS and all(P.PAGES[i_] is p_ for i_, p_ in zip((P.PSMODE_PAGE_INDEX, P.PSMEM_PAGE_INDEX, P.PSGAIN_PAGE_INDEX, P.PSRG_PAGE_INDEX, P.PSFILTER_PAGE_INDEX, P.PSDSD_PAGE_INDEX, P.PSUSB_PAGE_INDEX), pickers))
           and all(P.PAGES[i_] is p_ for i_, p_ in ((P.PSMAXVOL_PAGE_INDEX, P.PSMAXVOL_PAGE), (P.PSBOOTVOL_PAGE_INDEX, P.PSBOOTVOL_PAGE), (P.PSBAL_PAGE_INDEX, P.PSBAL_PAGE))) and PS.key == 'm1plus_playset' and PS.title == 'Playback'
           and [p.key for p in pickers] == ['m1plus_psmode', 'm1plus_psmem', 'm1plus_psgain', 'm1plus_psrg', 'm1plus_psfilter', 'm1plus_psdsd', 'm1plus_psusb'], 'the page, its seven pickers and the three loudness pages are in the page table at their indexes')
    expect([(r.label, r.action, r.arg) for r in PS.rows] == [('Play Mode', P.ACT_PLAYMODE, P.PSMODE_PAGE_INDEX), ('Continue Playing', P.ACT_NEXTALBUM, P.NEXTALBUM_PAGE_INDEX), ('Folder Skip', P.ACT_FOLDERSKIP, 0), ('Resume', P.ACT_MEMPLAY, P.PSMEM_PAGE_INDEX),
                                                           ('Gapless', P.ACT_GAPLESS, 0), ('Crossfade', P.ACT_XFADE, P.PSXFADE_PAGE_INDEX), ('Volume & Sound', P.ACT_PAGE, P.PSVOLUME_PAGE_INDEX), ('Output', P.ACT_PAGE, P.PSOUTPUT_PAGE_INDEX)]
           and [P.row_kind(r) for r in PS.rows] == ['value', 'value', 'switch', 'value', 'switch', 'value', 'link', 'link'], 'the hub\'s rows and their kinds')
    VS, OP = P.PSVOLUME_PAGE, P.PSOUTPUT_PAGE
    expect([(r.label, r.action, r.arg) for r in VS.rows] == [('Gain', P.ACT_GAIN, P.PSGAIN_PAGE_INDEX), ('Max Volume', P.ACT_MAXVOL, P.PSMAXVOL_PAGE_INDEX), ('Default Volume', P.ACT_BOOTVOL, P.PSBOOTVOL_PAGE_INDEX), ('ReplayGain', P.ACT_REPLAYGAIN, P.PSRG_PAGE_INDEX),
                                                             ('Channel Balance', P.ACT_BALANCE, P.PSBAL_PAGE_INDEX), ('Mono Audio', P.ACT_MONO, 0), ('Crossfeed', P.ACT_XFEED, P.PSXFEED_PAGE_INDEX)]
           and [P.row_kind(r) for r in VS.rows] == ['value'] * 5 + ['switch', 'value'] and VS.key == 'm1plus_psvolume' and VS.title == 'Volume & Sound' and P.PAGES[P.PSVOLUME_PAGE_INDEX] is VS,
           'the Volume & Sound page: its rows, kinds and place in the page table')
    expect([(r.label, r.action, r.arg) for r in OP.rows] == [('Digital Filter', P.ACT_PAGE, P.PSFILTER_PAGE_INDEX), ('DSD Output Mode', P.ACT_DSD, P.PSDSD_PAGE_INDEX), ('USB Mode', P.ACT_STOCK, P.STOCK_USB), ('USB Volume', P.ACT_USBVOL, P.PSUSB_PAGE_INDEX), ('Digital Output', P.ACT_DIGITAL, 0)]
           and [P.row_kind(r) for r in OP.rows] == ['link', 'value', 'link', 'value', 'switch'] and OP.key == 'm1plus_psoutput' and OP.title == 'Output' and P.PAGES[P.PSOUTPUT_PAGE_INDEX] is OP,
           'the Output page: its rows, kinds and place in the page table')

    def lay(p): return [x.text if isinstance(x, P.Hdr) else 'gap' if x is P.GAP else x.label for x in p.layout]
    expect(lay(PS) == ['Queue', 'Play Mode', 'Continue Playing', 'Folder Skip', 'Resume', 'Transitions', 'Gapless', 'Crossfade', 'Audio', 'Volume & Sound', 'Output']
           and lay(VS) == ['Volume', 'Gain', 'Max Volume', 'Default Volume', 'ReplayGain', 'Stereo', 'Channel Balance', 'Mono Audio', 'Crossfeed']
           and lay(OP) == ['Digital Filter', 'DSD Output Mode', 'USB & Digital', 'USB Mode', 'USB Volume', 'Digital Output'],
           f'the hub: Queue, Transitions and Audio groups; Volume & Sound: Volume and Stereo; Output: a card, then USB & Digital ({lay(PS)}, {lay(VS)}, {lay(OP)})')
    expect([(r.label, r.action, r.arg) for r in P.PSMODE_PAGE.rows] == [(t, P.ACT_PLAYMODESET, i) for i, t in enumerate(('List Play', 'Repeat Track', 'Shuffle', 'Repeat All'))]
           and [(r.label, r.action, r.arg) for r in P.PSMEM_PAGE.rows] == [(t, P.ACT_MEMPLAYSET, i) for i, t in enumerate(('Off', 'Track', 'Location'))]
           and [(r.label, r.action, r.arg) for r in P.PSGAIN_PAGE.rows] == [('Low', P.ACT_GAINSET, 0), ('High', P.ACT_GAINSET, 1)]
           and [(r.label, r.action, r.arg) for r in P.PSRG_PAGE.rows] == [(t, P.ACT_RGSET, i) for i, t in enumerate(('Off', 'Track', 'Album'))]
           and [(r.label, r.arg) for r in P.PSFILTER_PAGE.rows] == list(zip(P.FILTER_VALUES, range(8))) and all(r.action == P.ACT_FILTERSET for r in P.PSFILTER_PAGE.rows) and len(P.FILTER_VALUES) == 8
           and [(r.label, r.action, r.arg) for r in P.PSDSD_PAGE.rows] == [(t, P.ACT_DSDSET, i) for i, t in enumerate(('D2P', 'DOP', 'Native'))]
           and [(r.label, r.action, r.arg) for r in P.PSUSB_PAGE.rows] == [('Fixed', P.ACT_USBVOLSET, 0), ('Variable', P.ACT_USBVOLSET, 1)] and all(P.row_kind(r) == 'check' for p in pickers for r in p.rows),
           'the pickers: stock\'s choices in stock\'s numbers (Play Mode as shown), a check each')
    expect(sorted((P.ACT_PLAYMODE, P.ACT_PLAYMODESET, P.ACT_GAPLESS, P.ACT_MEMPLAY, P.ACT_MEMPLAYSET, P.ACT_FOLDERSKIP, P.ACT_GAIN, P.ACT_GAINSET, P.ACT_REPLAYGAIN, P.ACT_RGSET, P.ACT_FILTERSET,
                                  P.ACT_DSD, P.ACT_DSDSET, P.ACT_DIGITAL, P.ACT_USBVOL, P.ACT_USBVOLSET, P.ACT_FOLDERCOVER, P.ACT_MAXVOL, P.ACT_BOOTVOL, P.ACT_BALANCE, P.ACT_BOOTMEM)) == list(range(114, 135))
           and {P.ACT_GAPLESS, P.ACT_FOLDERSKIP, P.ACT_DIGITAL, P.ACT_FOLDERCOVER, P.ACT_BOOTMEM} <= set(P.SWITCH_ACTIONS) and {P.ACT_PLAYMODE, P.ACT_MEMPLAY, P.ACT_GAIN, P.ACT_REPLAYGAIN, P.ACT_DSD, P.ACT_USBVOL, P.ACT_MAXVOL, P.ACT_BOOTVOL, P.ACT_BALANCE} <= set(P.VALUE_ACTIONS)
           and {P.ACT_PLAYMODESET, P.ACT_MEMPLAYSET, P.ACT_GAINSET, P.ACT_RGSET, P.ACT_FILTERSET, P.ACT_DSDSET, P.ACT_USBVOLSET} <= set(P.CHECK_ACTIONS), 'the actions 114 .. 134 (108, 109, 112 and 113 are the Library rows; 110 and 111 stay retired)')
    expect([r.label for p in (PS, VS, OP) for r in p.rows if r.action == P.ACT_STOCK] == ['USB Mode'] and OP.rows[[r.label for r in OP.rows].index('USB Mode') + 1].label == 'USB Volume' and not any(r.action == P.ACT_HOME for p in [PS, VS, OP] + list(pickers) for r in p.rows), 'only USB Mode (on the Output page, directly above USB Volume) opens a stock page')
    li = [x.text if isinstance(x, P.Hdr) else x.label if isinstance(x, P.Row) else None for x in LIB.layout]
    fi = li.index('Folder Album Cover')
    expect(li[fi - 1] == 'Folders' and li[fi + 1] == 'Cover Flow' and next(r for r in LIB.rows if r.label == 'Folder Album Cover').action == P.ACT_FOLDERCOVER == 124
           and P.row_kind(next(r for r in LIB.rows if r.label == 'Folder Album Cover')) == 'switch', 'Settings > Library: the Folder Album Cover switch under a Folders header, before Cover Flow')
    import pod_i18n
    import mod_icons
    keys = ['Playback Settings', 'Play Mode', 'List Play', 'Repeat Track', 'Repeat All', 'Gapless', 'Resume', 'Track', 'Location', 'Folder Skip', 'Low', 'High', 'ReplayGain', 'Digital Filter', 'DSD Output Mode',
            'D2P', 'DOP', 'Native', 'Digital Output', 'USB Volume', 'Fixed', 'Variable', 'Folder Album Cover', 'Max Volume', 'Default Volume', 'Channel Balance', 'Volume Memory', 'Memory', 'Volume & Sound', 'Output', 'Volume', 'Stereo', 'USB & Digital'] + list(P.FILTER_VALUES)
    for loc in pod_i18n.LOCALES:
        expect(all(pod_i18n.TEXT[k][loc] for k in keys), f'the page texts have a translation in {loc}')
    expect([mod_icons.CARD_GLYPHS[k] for k in ('Playback Settings', 'Play Mode', 'Gapless', 'Resume', 'Folder Skip', 'Continue Playing', 'Gain', 'Max Volume', 'Default Volume', 'Channel Balance', 'ReplayGain', 'Digital Filter', 'DSD Output Mode', 'USB Volume', 'Digital Output', 'Folder Album Cover', 'Volume Memory', 'Volume & Sound', 'Output')]
           == ['headphones', 'repeat', 'infinity', 'history', 'folder', 'skip-forward', '+gain-high', 'gauge', 'volume-1', 'sliders-horizontal', 'scale', 'waves', 'audio-lines', 'monitor-speaker', 'cable', 'image', 'memory-stick', 'volume-2', 'monitor-speaker'], 'the glyphs')

    def val_str(m, act, arg=0):
        buf = m.alloc(64); m.call(PSYMS['pod_value_str'], a0=act, a1=arg, a2=buf, a3=64, count=2000000)
        return m.read_cstr(buf)

    def vkey(m, ctl):
        r = m.call(PSYMS['ps_value_key'], a0=ctl, count=200000)
        return m.read_cstr(r) if r else ''

    def vtext(m, ctl):
        buf = m.alloc(64)
        r = m.call(PSYMS['ps_value_text'], a0=ctl, a1=buf, a2=64, count=200000)
        return r, m.read_cstr(buf)

    # shared backend: pickers, switches, value keys and value texts
    for mem in range(3):
        m = PM(mem=mem)
        expect([m.call(PSYMS['pod_pick_checked'], a0=P.ACT_MEMPLAYSET, a1=i, count=200000) for i in range(3)] == [int(i == mem) for i in range(3)] and not seen(m), f'Memory Playback {mem}: picker check matches')
    m = PM(mem=2)
    expect(m.call(PSYMS['pod_pick_choose'], a0=P.ACT_MEMPLAYSET, a1=0, count=2000000) == 0 and m.word(MEM) == 0 and seen(m) == [('write_int_config', 0, 'PLAYSET', 'MEMORYPLAY')], 'pod_pick_choose(ACT_MEMPLAYSET, 0)')
    m = PM(replay=0)
    expect(m.call(PSYMS['pod_pick_choose'], a0=P.ACT_RGSET, a1=2, count=2000000) == 0 and seen(m) == [('mclSetReplayGain', 2), ('write_int_config', 2, 'PLAYSET', 'REPLAYGAIN')], 'pod_pick_choose(ACT_RGSET, 2)')
    m = PM(filt=3)
    expect(m.call(PSYMS['pod_pick_choose'], a0=P.ACT_FILTERSET, a1=7, count=2000000) == 0 and seen(m) == [('mclSetFilter', 7), ('write_int_config', 7, 'PLAYSET', 'FILTER')], 'pod_pick_choose(ACT_FILTERSET, 7)')
    m = PM(dsd=0, way=2)
    expect(m.call(PSYMS['pod_pick_choose'], a0=P.ACT_DSDSET, a1=1, count=2000000) == 0 and seen(m) == [('write_int_config', 1, 'SYSSET', 'DSDMODE'), ('save_stop_player',), ('mclSetDsdMode', 1), ('save_start_player', 0)], 'pod_pick_choose(ACT_DSDSET, 1)')
    m = PM(usbvol=1, volume=50)
    expect(m.call(PSYMS['pod_pick_choose'], a0=P.ACT_USBVOLSET, a1=0, count=2000000) == 0 and seen(m) == [('set_devicevolume', 50), ('write_int_config', 0, 'SYSSET', 'USBVOLMODE')], 'pod_pick_choose(ACT_USBVOLSET, 0)')
    m = PM(gain=1)
    expect(m.call(PSYMS['pod_pick_choose'], a0=P.ACT_GAINSET, a1=0, count=2000000) == 0 and seen(m) == [('write_int_config', 0, 'PLAYSET', 'GAIN'), ('mclSetGainMode', 0, 1)], 'pod_pick_choose(ACT_GAINSET, 0)')
    state = dict(gapless=1, jump=0, gain=1, replay=2, dsd=2, usbvol=0, mem=1, digital=1, maxv=80, bootv=35, bal=7)
    m = PM(**state); m.mode = 1
    expect([vkey(m, i) for i in range(6)] == ['Repeat Track', 'Track', 'High', 'Album', 'Native', 'Fixed'] and vkey(m, 7) == 'Memory', 'ps_value_key matches stock state')
    expect(vtext(m, 6) == (1, '80') and vtext(m, 7) == (1, '35') and vtext(m, 8) == (1, 'L3'), 'ps_value_text for Max Volume, Default Volume, Channel Balance')
    expect([val_str(m, a) for a in (P.ACT_PLAYMODE, P.ACT_MEMPLAY, P.ACT_GAIN, P.ACT_REPLAYGAIN, P.ACT_DSD, P.ACT_USBVOL, P.ACT_MAXVOL, P.ACT_BOOTVOL, P.ACT_BALANCE)]
           == ['Repeat Track', 'Track', 'High', 'Album', 'Native', 'Fixed', '80', '35', 'L3'], 'pod_value_str matches every Playback value row')
    expect([m.call(PSYMS['pod_switch_get'], a0=a) for a in (P.ACT_GAPLESS, P.ACT_FOLDERSKIP, P.ACT_DIGITAL, P.ACT_FOLDERCOVER)] == [1, 0, 1, 1], 'pod_switch_get matches every Playback switch')
    m = PM(folder=1)
    expect(m.call(PSYMS['pod_switch_toggle'], a0=P.ACT_FOLDERCOVER, count=2000000) == 0 and m.byte(FOLDER) == 0 and seen(m) == [('write_int_config', 0, 'PLAYSET', 'FOLDERCOVER')], 'Folder Album Cover switch toggle')


# ---- Mono Audio and Crossfeed (patch/stereoset.c, docs/modules/stereo.md): the two rows after Channel Balance and the Crossfeed picker ----------------------------------------------------------------------
MONO_F, XFEED_F, STEREO_F = '/mnt/data/m1plus/playback-mono', '/mnt/data/m1plus/playback-crossfeed', '/mnt/data/m1plus/playback-stereo'


def stereo_rows_tests(ctx):
    """The rows' places, kinds, glyphs and texts in 13 languages, the picker, and a tap on each (the settings are ours: files in the settings folder; a failed save changes nothing)."""
    expect, P = ctx.expect, pod_pages
    import pod_i18n
    import mod_icons
    PS, X = P.PSVOLUME_PAGE, P.PSXFEED_PAGE
    labels = [r.label for r in PS.rows]
    bi = labels.index('Channel Balance')
    expect(labels[bi + 1:bi + 3] == ['Mono Audio', 'Crossfeed'] and [x.text for x in PS.layout if isinstance(x, P.Hdr)] == ['Volume', 'Stereo'] and (P.ACT_MONO, P.ACT_XFEED, P.ACT_XFEEDSET) == (145, 146, 147)
           and P.row_kind(PS.rows[bi + 1]) == 'switch' and P.row_kind(PS.rows[bi + 2]) == 'value' and PS.rows[bi + 2].arg == P.PSXFEED_PAGE_INDEX and P.VALUE_INIT[P.ACT_XFEED] == 'Off'
           and P.ACT_MONO in P.SWITCH_ACTIONS and P.ACT_XFEED in P.VALUE_ACTIONS and P.ACT_XFEEDSET in P.CHECK_ACTIONS, 'Mono Audio (a switch) and Crossfeed (a value row) follow Channel Balance under the Stereo header of Volume & Sound')
    expect(P.PAGES[P.PSXFEED_PAGE_INDEX] is X and X.title == 'Crossfeed' and [(r.label, r.action, r.arg) for r in X.rows] == [(t, P.ACT_XFEEDSET, i) for i, t in enumerate(('Off', 'Low', 'Medium', 'High'))]
           and all(P.row_kind(r) == 'check' for r in X.rows) and X.layout[-1].text == 'For headphones and Bluetooth. Not applied to Line Out, USB DAC or DSD.' and X.layout[-1].lines == 2 and P.PAGE_ORDER[P.PSXFEED_PAGE_INDEX] == 'm1plus_psxfeed',
           'the picker: four check rows and the note under the card')
    for loc in pod_i18n.LOCALES:
        expect(all(pod_i18n.TEXT[k][loc] for k in ('Mono Audio', 'Crossfeed', 'Off', 'Low', 'Medium', 'High', X.layout[-1].text)), f'the texts have a translation in {loc}')
    expect([mod_icons.CARD_GLYPHS[k] for k in ('Mono Audio', 'Crossfeed')] == ['volume', 'headphones'], 'the glyphs: existing Lucide ones')

    # the picker and switches via the shared Settings backend
    def level_of(m): return m.call(PSYMS['stereo_crossfeed'], count=1 << 20)
    def chk(m): return [m.call(PSYMS['pod_pick_checked'], a0=P.ACT_XFEEDSET, a1=i, count=200000) for i in range(4)]
    def val_str(m, act):
        buf = m.alloc(64); m.call(PSYMS['pod_value_str'], a0=act, a1=0, a2=buf, a3=64, count=2000000)
        return m.read_cstr(buf)

    for lvl, f, text in ((0, None, 'Off'), (1, b'1\n', 'Low'), (2, b'2\n', 'Medium'), (3, b'3\n', 'High'), (0, b'junk', 'Off'), (0, b'7\n', 'Off')):
        m = PM()
        if f is not None: m.fs[XFEED_F] = f
        expect(chk(m) == [int(i == lvl) for i in range(4)] and val_str(m, P.ACT_XFEED) == text and m.call(PSYMS['pod_switch_get'], a0=P.ACT_MONO) == 0,
               f'file {f!r}: check on level {lvl}, value {text}, Mono Audio off')
    m = PM(); m.fs[XFEED_F] = b'1\n'
    expect(m.call(PSYMS['pod_pick_choose'], a0=P.ACT_XFEEDSET, a1=3, count=2000000) == 3 and m.fs[XFEED_F] == b'3\n'
           and m.fs[STEREO_F][8:] == struct.pack('<ii', 0, 3) and chk(m) == [0, 0, 0, 1] and not seen(m), 'Crossfeed High: file, record, check, stock untouched')
    m.calls = []
    expect(m.call(PSYMS['pod_pick_choose'], a0=P.ACT_XFEEDSET, a1=3, count=2000000) == 3 and not [c for c in m.calls if c[0] in ('open', 'rename', 'write')], 'choosing same Crossfeed writes nothing')
    m.fail.add(('rename', XFEED_F)); before = m.fs[STEREO_F]
    expect(m.call(PSYMS['pod_pick_choose'], a0=P.ACT_XFEEDSET, a1=1, count=2000000) == 0xffffffff and m.fs[XFEED_F] == b'3\n'
           and m.fs[STEREO_F] == before and XFEED_F + '.tmp' not in m.fs and level_of(m) == 3, 'failed save changes nothing')
    m.fail.discard(('rename', XFEED_F))
    expect(m.call(PSYMS['pod_pick_choose'], a0=P.ACT_XFEEDSET, a1=0, count=2000000) == 0 and m.fs[XFEED_F] == b'0\n' and chk(m) == [1, 0, 0, 0], 'Crossfeed Off')
    m = PM(); m.fs[MONO_F] = b'1\n'
    expect(m.call(PSYMS['pod_switch_get'], a0=P.ACT_MONO) == 1, 'Mono Audio on from its file')
    expect(m.call(PSYMS['pod_switch_toggle'], a0=P.ACT_MONO, count=2000000) == 0 and m.fs[MONO_F] == b'0\n' and STEREO_F not in m.fs, 'Mono Audio off')
    expect(m.call(PSYMS['pod_switch_toggle'], a0=P.ACT_MONO, count=2000000) == 1 and m.fs[MONO_F] == b'1\n' and m.fs[STEREO_F][8:] == struct.pack('<ii', 1, 0) and not seen(m), 'Mono Audio on: record written, stock untouched')
    m.fail.add(('rename', MONO_F))
    expect(m.call(PSYMS['pod_switch_toggle'], a0=P.ACT_MONO, count=2000000) == 0xffffffff and m.fs[MONO_F] == b'1\n' and MONO_F + '.tmp' not in m.fs, 'failed save keeps Mono Audio')


# ---- the three loudness pages: stock's own handlers, bound to our widgets by name -----------------------------------------------------------------------------------------------------------------------------
# The payload binds stock's refresh / slider / button handlers (patch/playset.c ps_vol_opened); these tests open each page, take the handler the payload bound (m.bound) and run it under the emulator on every
# value, and compare what it did, call by call and with the state at each call, with a model written from stock's disassembly (docs/modules/playset.md "Loudness pages"), not from the code that runs.
LOUD = ('write_int_config', 'set_devicevolume', 'reset_poweroptions_timer')
P_IDX = pod_pages.PSVOLUME_PAGE_INDEX   # the page holding the three loudness rows


def page(index, nrows, kinds=('pod_check', 'pod_label'), **state):
    """A machine with the page opened as its Settings row opens it (the widgets named as the asset names them)."""
    m = PM(**state)
    m.widgets = {n: 0x30000000 + 0x100 * i for i, n in enumerate(['btn_return', 'btn_backtoplayer'] + [f'{k}{i}' for k in ('pod_row',) + tuple(kinds) for i in range(nrows)])}
    row = m.alloc(12)
    m.setword(row, m.cstr('pod_row0')); m.setword(row + 4, pod_pages.ACT_PAGE); m.setword(row + 8, index)
    m.call(PSYMS['on_row'], a0=row, count=6000000)
    return m
EVT_CHANGING, EVT_CLICK_ = 0x11d, 0x10c
STRCPY, SLIDER_SET, SET_ENABLE = 0x747820, 0x6358dc, 0x66d520   # leaves of stock's refresh (the PLT stub of strcpy, slider_set_value, widget_set_enable)
H = {n: D[n][0] for n in ('VOL_REFRESH', 'VOL_SLIDER', 'VOL_DEC', 'VOL_ADD', 'BOOT_REFRESH', 'BOOT_SLIDER', 'BOOT_DEC', 'BOOT_ADD', 'BAL_REFRESH', 'BAL_SLIDER', 'BAL_DEC', 'BAL_ADD')}
PAGE_OF = {'max': pod_pages.PSMAXVOL_PAGE_INDEX, 'boot': pod_pages.PSBOOTVOL_PAGE_INDEX, 'bal': pod_pages.PSBAL_PAGE_INDEX}
WIDGETS = {'max': ('label_vol', 'vol_slider'), 'boot': ('label_vol', 'vol_slider'), 'bal': ('label_balance', 'slider_balance')}
SWITCH_STOCK = 0x49dd88   # stock's Volume Memory click (the window in a0)


class LM(PM):
    """Stock's loudness handlers run for real (state: max, volume, the default volume, its byte, the balance, headset_output); the leaves of its refresh are recorded, set_devicevolume and the save are PM's."""
    def __init__(self, **kw):
        super().__init__(**kw)
        for a, n in ((STRCPY, 'strcpy'), (SLIDER_SET, 'slider_set_value'), (SET_ENABLE, 'widget_set_enable'), (0x746d40, 'tk_snprintf')): self.handlers[a] = n   # (stock's refresh calls libc's snprintf through its stub)

    def state(self): return (self.word(MAXV), self.word(VOLUME), self.word(BOOTV), self.byte(BOOTFLAG), self.word(BAL), self.word(HEADSET))

    def _hook(self, u, address, size, _):
        name = self.handlers.get(address)
        if name in ('strcpy', 'slider_set_value', 'widget_set_enable'):
            a0, a1, a2, a3 = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3))
            if name == 'strcpy': u.mem_write(a0, self.read_cstr(a1).encode() + b'\0')
            elif name == 'slider_set_value': self.calls.append((name, a0, struct.unpack('<d', struct.pack('<II', a2, a3))[0]))
            else: self.calls.append((name, a0, a1))
            u.reg_write(UC_MIPS_REG_V0, 0); u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            return
        super()._hook(u, address, size, _)


def loud_calls(m):
    """What reaches stock's state and the device, in order: each save and set_devicevolume with the (max, volume, ..) state at the call (the timer has none)."""
    out, snaps = [], iter(m.snap)
    for c in m.calls:
        if c[0] not in LOUD: continue
        out.append(c + (next(snaps),) if c[0] != 'reset_poweroptions_timer' else c)
    return out


def lc2(m, which='max'):
    """loud_calls with the state cut to what the page is about: (max, volume), (balance, volume) or (default volume, byte)."""
    return norm(loud_calls(m), {'max': lambda st: st[:2], 'bal': lambda st: (st[4], st[1]), 'boot': lambda st: (st[2], st[3])}[which])


def loud_page(which, **state):
    """A machine with the page's stock widgets, the page opened as its row opens it (our payload binds stock's handlers), and the bound handlers."""
    m = LM(**state)
    label, slider = WIDGETS[which]
    for n in ('btn_return', 'btn_backtoplayer', 'pod_vsval', 'pod_vsctl', label, slider, 'btn_dec', 'btn_add') + (('pod_vsnum',) if which != 'bal' else ()): m.widget(n)
    if which == 'boot':
        for n in ('pod_row0', 'pod_switch0', 'pod_label0', 'bootvol_view', 'img_switchmemory'): m.widget(n)
    row = m.alloc(12)
    m.setword(row, m.cstr('pod_row0')); m.setword(row + 4, pod_pages.ACT_PAGE); m.setword(row + 8, PAGE_OF[which])
    m.call(PSYMS['on_row'], a0=row, count=6000000)
    return m


def event(m, s, value):
    e = m.alloc(0x30); m.u.mem_write(e, bytes(0x30)); m.setword(e + 0x10, s)   # the event: its target
    m.props[(s, 'value')] = value
    return e


def run(m, which, what, v=0):
    """Run the handler the payload bound: 'slider' (value v), 'dec' or 'add'. The calls and the snapshots are the run's own."""
    label, slider = WIDGETS[which]
    s = m.widgets[slider]
    if what == 'slider': fn, ctx = m.bound[(s, EVT_CHANGING)]; e = event(m, s, v)
    else: fn, ctx = m.bound[(m.widgets['btn_dec' if what == 'dec' else 'btn_add'], EVT_CLICK_)]; e = 0
    m.calls, m.snap = [], []
    m.call(fn, a0=ctx, a1=e, count=3000000)
    return m


def spec_max(what, v, mx, vol, hs):
    """Stock's Max Volume handlers (0x49fcac slider, 0x49fbcc dec, 0x49fb54 add), from the disassembly: (calls with the state at each, final max, final volume)."""
    calls = []
    def save(key, val): calls.append(('write_int_config', val, 'PLAYSET', key, (mx, vol)))
    if what == 'add':
        if mx < 100: mx += 1; save('MAXVOLUME', mx)
        return calls, mx, vol
    if what == 'dec':
        if mx <= 0: return calls, mx, vol
        mx -= 1
        if mx < vol:
            vol = mx
            if hs != 2: calls.append(('set_devicevolume', vol, (mx, vol)))
            save('VOLUME', vol)
        save('MAXVOLUME', mx)
        return calls, mx, vol
    if v > 100: return calls, mx, vol
    mx = v
    if v < vol:
        vol = v
        if hs != 2: calls.append(('set_devicevolume', vol, (mx, vol)))
        save('VOLUME', vol)
    save('MAXVOLUME', mx)
    calls.append(('reset_poweroptions_timer', 1, 1, 1))
    return calls, mx, vol


def spec_bal(what, v, bal, vol, hs):
    """Stock's Channel Balance handlers (0x49d7d8 slider, 0x49d8ac dec, 0x49d738 add): the store and the save, then set_devicevolume(volume) unless headset_output is 2; the slider also resets the power timers."""
    calls = []
    if what == 'add': nb = bal + 1 if bal < 20 else None
    elif what == 'dec': nb = bal - 1 if bal > 0 else None
    else: nb = v if v <= 20 else None
    if nb is None: return calls, bal, vol
    calls.append(('write_int_config', nb, 'PLAYSET', 'BALANCE', (nb, vol)))
    if hs != 2: calls.append(('set_devicevolume', vol, (nb, vol)))
    if what == 'slider': calls.append(('reset_poweroptions_timer', 1, 1, 1))
    return calls, nb, vol


def spec_boot(what, v, boot, flag):
    """Stock's Default Volume handlers (0x49de78 slider, 0x49ddfc dec, 0x49df28 add): the store (in the save's delay slot) and the save; never a volume call."""
    calls = []
    if what == 'add': nb = boot + 1 if boot < 100 else None
    elif what == 'dec': nb = boot - 1 if boot > 0 else None
    else: nb = v if v <= 100 else None
    if nb is None: return calls, boot
    calls.append(('write_int_config', nb, 'PLAYSET', 'BOOTVOLUME', (nb, flag)))
    if what == 'slider': calls.append(('reset_poweroptions_timer', 1, 1, 1))
    return calls, nb


def norm(calls, keep):
    """The recorded calls with the state cut to the words that matter: keep(state) -> a tuple."""
    return [c[:-1] + (keep(c[-1]),) if c[0] != 'reset_poweroptions_timer' else c for c in calls]


def pin_tests(ctx):
    """The entries, the events and every store, save and call of stock's three loudness pages are pinned; the payload binds exactly them."""
    expect = ctx.expect
    pins = {a: w for a, w, _ in pod.PLAYSET_PINS}
    expect(all(a in pins for a in H.values()), 'the twelve entries of stock\'s refresh, slider, dec and add handlers are pinned')
    expect(all(pins.get(a) == w for a, w in ((0x49f9c8, 0x2405011d), (0x49f9cc, 0x24c6fcac), (0x49fa14, 0x24c6fbcc), (0x49fa40, 0x24c6fb54), (0x49f8c8, 0x2405010c), (0x49d568, 0x2405011d), (0x49d56c, 0x24c6d7d8), (0x49d5b4, 0x24c6d8ac), (0x49d5e0, 0x24c6d738),
                                              (0x49d468, 0x2405010c), (0x49db3c, 0x2405011d), (0x49db40, 0x24c6de78), (0x49db88, 0x24c6ddfc), (0x49db10, 0x24c6df28), (0x49da34, 0x2405010c))),
           'stock\'s page inits bind the slider on 0x11d (EVT_VALUE_CHANGING only) and the two buttons on 0x10c, to the handlers we run')
    expect(O['EVT_VALUE_CHANGING'] == EVT_CHANGING and O['EVT_CLICK'] == EVT_CLICK_, 'the event numbers')
    expect(all(a in pins for a in (0x49fb9c, 0x49fc38, 0x49fc54, 0x49fc70, 0x49fd3c, 0x49fd58, 0x49fd74, 0x49fda0, 0x49d780, 0x49d7bc, 0x49d8f4, 0x49d930, 0x49d83c, 0x49d878, 0x49d890, 0x49de44, 0x49dedc, 0x49df0c, 0x49df70, 0x49ddc8, 0x49ddcc)),
           'every save, the device call and the timer reset of the three pages are pinned')
    expect((D['MAX_VOLUME'], D['BOOT_VOLUME'], D['BOOT_VOLFLAG'], D['BALANCE'], D['HEADSET_OUTPUT']) == ((0x981194, 'max_volume'), (0x981190, 'boot_volume'), (0xa0a1e8, 'boot_volflag'), (0x981188, 'balance'), (0xa0a130, 'headset_output')),
           'the words are stock\'s (checked against demo\'s dynsym by the build)')


def bootvol_tests(ctx):
    """Default Volume: Volume Memory (stock's switch repeated store for store) and the value row text."""
    expect = ctx.expect
    for flag in (0, 1):
        ms = LM(flag=flag)
        for n in ('bootvol_view', 'img_switchmemory', 'label_vol', 'vol_slider'): ms.widget(n)
        ms.call(SWITCH_STOCK, a0=WIN, count=3000000)
        mo = LM(flag=flag)
        r = mo.call(PSYMS['ps_bootmem_toggle'], count=2000000)
        expect(r == 1 - flag and mo.state() == ms.state() and loud_calls(mo) == loud_calls(ms) == [('write_int_config', 1 - flag, 'PLAYSET', 'BOOTVOLFLAG', (100, 20, 30, 1 - flag, 10, 0))] and mo.byte(BOOTFLAG) == 1 - flag,
               f'Volume Memory from {flag}: the byte is stored as the save starts and saved, the same as stock\'s click ({loud_calls(mo)} / {loud_calls(ms)})')
        expect(PM(flag=flag).call(PSYMS['ps_bootmem'], count=200000) == flag, f'the byte {flag} is shown')
    # the value row of the main page: Memory while the byte is set, else the number
    for flag, boot, want in ((1, 30, 'Memory'), (0, 30, '30'), (0, 0, '0'), (0, 100, '100')):
        m = LM(flag=flag, bootv=boot); buf = m.alloc(64)
        m.call(PSYMS['pod_value_str'], a0=pod_pages.ACT_BOOTVOL, a1=0, a2=buf, a3=64, count=2000000)
        expect(m.read_cstr(buf) == want, f'Default Volume row with the byte {flag} and the word {boot}: {m.read_cstr(buf)!r}')


def balance_tests(ctx):
    """Channel Balance: ps_value_text agrees with stock's BAL_REFRESH label for every value 0 .. 20."""
    expect = ctx.expect
    for b in range(0, 21):
        m = LM(bal=b)
        lab = m.widget('label_balance'); sl = m.widget('slider_balance')
        m.call(H['BAL_REFRESH'], a0=WIN, count=3000000)
        stock = [c[2] for c in m.calls if c[0] == 'widget_set_text_utf8' and c[1] == lab][-1]
        sv = [c[2] for c in m.calls if c[0] == 'slider_set_value' and c[1] == sl][-1]
        buf = m.alloc(32); r = m.call(PSYMS['ps_value_text'], a0=8, a1=buf, a2=32, count=200000)
        row = m.read_cstr(buf)
        want = f'L{10 - b}' if b < 10 else '0' if b == 10 else f'R{b - 10}'
        if not (r == 1 and stock == row == want and sv == float(b)): expect(False, f'balance {b}: stock\'s label {stock!r}, the row {row!r}, expected {want!r}, the slider {sv}'); break
    else: expect(True, 'balance 0 .. 20: stock\'s label, ps_value_text and the model say L10 .. L1, 0, R1 .. R10, and the slider is at the word')




def loudpages_tests(ctx):
    """The pages as built: the model's layout, stock's widget names and ranges, the buttons, the texts in 13 languages, and the main page's rows."""
    expect, P = ctx.expect, pod_pages
    import pod_i18n
    def desc(x): return (x.kind, x.part) if isinstance(x, P.VolCard) else 'row' if isinstance(x, P.Row) else 'gap' if x is P.GAP else '?'
    expect([(p.key, p.title, [desc(x) for x in p.layout]) for p in (P.PSMAXVOL_PAGE, P.PSBOOTVOL_PAGE, P.PSBAL_PAGE)] == [
        ('m1plus_psmaxvol', 'Max Volume', [('maxvol', 'value'), 'gap', ('maxvol', 'slider')]),
        ('m1plus_psbootvol', 'Default Volume', ['row', 'gap', ('bootvol', 'value'), 'gap', ('bootvol', 'slider')]),
        ('m1plus_psbal', 'Channel Balance', [('balance', 'value'), 'gap', ('balance', 'slider')])], 'the three pages: a value card, a gap and a control card; Default Volume starts with the Volume Memory switch row')
    expect([(r.label, r.action) for r in P.PSBOOTVOL_PAGE.rows] == [('Volume Memory', P.ACT_BOOTMEM)] and P.row_kind(P.PSBOOTVOL_PAGE.rows[0]) == 'switch' and not P.PSMAXVOL_PAGE.rows and not P.PSBAL_PAGE.rows, 'Volume Memory is the only row')
    for loc in pod_i18n.LOCALES:
        expect(all(pod_i18n.TEXT[k][pod_i18n.table_for(loc)] for k in ('Max Volume', 'Default Volume', 'Channel Balance', 'Volume Memory', 'Memory')), f'the loudness texts have a translation in {loc}')


SECTIONS = [toggle_tests, choice_tests, mode_tests, settings_tests, stereo_rows_tests, pin_tests, bootvol_tests, balance_tests, loudpages_tests]
