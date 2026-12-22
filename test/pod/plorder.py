"""A playlist's songs in insertion order (tools/plorder.py, docs/modules/playlists.md "The stock database calls"): demo's own code
under Unicorn, once with the stock words written back (V2.3's sorted query) and once as built.

- loadLocalClassList's class 0xff13 case (0x4eee0c .. 0x4eee20) and memeory_startplayer's playlist resume (0x4e3b80 .. 0x4e3b90): the
  statement that reaches toolsQueryDbTable (through the payload's real query hook, pq_filter), its callback and its sort flag, with the
  playlist sort setting on and off, and the id each passes;
- the pinned words themselves, and that apply() refuses a changed word and writes nothing.

rows_tests: which rows are playlists (tools/plrows.py): the built statements in real SQLite on stock's own table, against stock's.
newid_tests: createPlayListItem's id for a new playlist (hook 54, patch/playlists.c pl_new_id), its own code from the site on."""
import re, sqlite3, struct
import plorder, plrows
from unicorn.mips_const import UC_MIPS_REG_S0, UC_MIPS_REG_S1, UC_MIPS_REG_S2, UC_MIPS_REG_S3
from harness import *   # noqa: F401,F403

GP = 0xa08550
SORT_BYTE = 0xa0a5fc          # playlist_sort_by_alphabet (0x4d7334): lbu v0, -0x5a04(0xa10000)
CLASSINFO = 0xa10ed8          # GOT slot of loadLocalClassList's classinfo pointer; the playlist id is at +4
SQL_PLAIN, SQL_SORTED = 'select * from playlist where cd_num=%d and id<>cd_num', 'select * from playlist where id > 100 and cd_num=%d ORDER BY id DESC'


def libc(m):
    """demo's own libc imports the two statement builders call (dynamic GOT slots, empty in the image): memset, sprintf and snprintf, as a C library does them."""
    def fmt(m, f, args):
        out, ai = '', 0
        for part in re.split(r'(%[sd])', f):
            if part == '%s': out += m.read_cstr(args[ai]); ai += 1
            elif part == '%d': out += str(struct.unpack('<i', struct.pack('<I', args[ai]))[0]); ai += 1
            else: out += part
        return out
    def hook(u, address, size, _):
        a0, a1, a2, a3, sp, ra = (u.reg_read(r) for r in (UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3, UC_MIPS_REG_SP, UC_MIPS_REG_RA))
        if address == traps['memset']: m.u.mem_write(a0, bytes([a1 & 0xff]) * a2)
        elif address == traps['sprintf']: m.u.mem_write(a0, fmt(m, m.read_cstr(a1), [a2, a3]).encode() + b'\0')
        else: m.u.mem_write(a0, fmt(m, m.read_cstr(a2), [a3, m.word(sp + 16)]).encode() + b'\0')   # snprintf(buf, n, fmt, "playlist", id): the id is the stack argument
        u.reg_write(UC_MIPS_REG_PC, ra)
    traps = {}
    for name, slot in (('memset', -0xa74), ('sprintf', -0x9b0), ('snprintf', -0x9b4)):
        traps[name] = m.alloc(16); m.setword(GP + slot, traps[name]); m.u.hook_add(UC_HOOK_CODE, hook, begin=traps[name], end=traps[name])
    m.u.ctl_flush_tb()   # (blocks translated before a hook was added would run without it)


def machine(stock):
    m = Machine()
    libc(m)
    if stock:
        for a, old, _, _ in plorder.EDITS: m.setword(a, old)
    return m


def query(m, site, pid, sort):
    """The toolsQueryDbTable call a call site ends in: (statement, callback, flag)."""
    u = m.u
    m.calls = []; m.limit = 5000; m._icount = 0
    m.u.mem_write(SORT_BYTE, bytes([sort]))
    u.reg_write(UC_MIPS_REG_SP, STACK); u.reg_write(UC_MIPS_REG_GP, GP); u.reg_write(UC_MIPS_REG_RA, RET)
    if site == plorder.LCL_SITE:
        m.setword(CLASSINFO + 4, pid)
        start, end = site - 4, site + 16
    else:
        m.setword(STACK + 0x620, pid)
        start, end = site, site + 16
    u.emu_start(start, end, count=100000)   # (counted: an uncounted run from the middle of a function crashes Unicorn here)
    q = [c for c in m.calls if c[0] == 'toolsQueryDbTable']
    return [(c[2], c[3], c[4]) for c in q]


def order_tests(ctx):
    ex = ctx.expect
    stock, built = machine(True), machine(False)
    CB = 0x4e9698
    for name, site in (('loadLocalClassList, class 0xff13', plorder.LCL_SITE), ('memeory_startplayer, the resume', plorder.RESUME_SITE)):
        for sort in (0, 1):
            ex(query(stock, site, 123, sort) == [(SQL_SORTED % 123, CB, sort)], f'stock V2.3 {name}: ORDER BY id DESC, the sort flag {sort}')
            ex(query(built, site, 123, sort) == [(SQL_PLAIN % 123, CB, 0)], f'built {name}: the unsorted statement for playlist 123, flag 0, whatever the sort setting is ({sort})')
        ex(query(built, site, 105, 1) == [(SQL_PLAIN % 105, CB, 0)], f'built {name}: the playlist id comes from the caller\'s own argument')
    ex(all(built.word(a) == new for a, _, new, _ in plorder.EDITS) and all(built.word(a) == w for a, w, _ in plorder.PINS), 'the built demo holds both new words and every pinned neighbour')
    diff = [a for a in range(0x4e3a00, 0x4eef00, 4) if built.word(a) != stock.word(a)]
    ex(sorted(diff) == sorted(a for a, *_ in plorder.EDITS), f'only the two pinned words differ from stock ({[hex(a) for a in diff]})')
    ex(built.word(plorder.PLAIN_GOT) == plorder.PLAIN and (plorder.NEW & 0xffff) == (plorder.PLAIN_GOT - GP) & 0xffff and (plorder.OLD & 0xffff) == (plorder.SORTED_GOT - GP) & 0xffff,
       'the new word loads the slot that holds getMusicByPlayList, the old one the sorted function\'s')
    # apply() refuses a changed word and writes nothing
    img = bytearray(0x1000000)
    ident = lambda b, a: a
    for a, old, _, _ in plorder.EDITS: struct.pack_into('<I', img, a, old)
    for a, w, _ in plorder.PINS: struct.pack_into('<I', img, a, w)
    for a in [e[0] for e in plorder.EDITS] + [plorder.PLAIN_GOT, plorder.RESUME_SITE + 4, plorder.LCL_SITE + 8, 0x4ee4d8]:
        bad = bytearray(img); bad[a] ^= 1; before = bytes(bad)
        try: plorder.apply(bad, ident); refused = False
        except ValueError: refused = True
        ex(refused and bytes(bad) == before, f'plorder refuses a changed stock word at {a:#x} and writes nothing')
    plorder.apply(img, ident)
    ex(all(struct.unpack_from('<I', img, a)[0] == new for a, _, new, _ in plorder.EDITS), 'apply writes both new words')


def rows_tests(ctx):
    """tools/plrows.py: a playlist is the row whose cd_num is its id. On a database stock made the built statements give stock's rows; past 100 playlists, theirs too."""
    ex = ctx.expect
    stock, built = stock_demo_bytes(), built_demo_bytes()
    text = lambda b, a: b[pod.fileoff(b, a):].split(b'\0', 1)[0].decode()
    LIST, SONGS = 0x750564, 0x750b40
    ex(all(len(o) == len(n) and n.endswith(b'\0') for _, o, n, _ in plrows.EDITS) and [text(built, a) for a in (LIST, SONGS)] == [n.rstrip(b'\0').decode() for _, _, n, _ in plrows.EDITS],
       'both statements are in the built demo, each inside its stock slot')
    # the two builders' own code hands them to the query
    m = Machine(); libc(m)
    m.calls = []; m.limit = 5000; m._icount = 0
    for r, v in ((UC_MIPS_REG_SP, STACK), (UC_MIPS_REG_RA, RET), (UC_MIPS_REG_T9, 0x4ecb28)): m.u.reg_write(r, v)
    m.u.emu_start(0x4ecb28, RET, count=100000)   # (counted, as query())
    ex([c[2] for c in m.calls if c[0] == 'toolsQueryDbTable'] == ['select*from playlist where id=cd_num'], f'getAllPlayList asks for the rows whose cd_num is their id ({m.calls})')
    # real SQLite, stock's own create table statement
    def database(playlists, songs):
        db = sqlite3.connect(':memory:'); db.execute(text(stock, 0x75c614) % 'playlist')
        put = lambda i, name, pl: db.execute('insert into playlist(id,filename,name,cd_num) values(?,?,?,?)', (i, name, name, pl))
        for i in playlists: put(i, f'P{i}', i)
        for i, pl in songs: put(i, f'S{i}', pl)
        return db
    fill = lambda f, *a: f.replace('%s', 'playlist') % a if '%d' in f.replace('%s', '') else f.replace('%s', 'playlist')
    ask = lambda db, b, a, *args: db.execute(fill(text(b, a), *args)).fetchall()
    db = database(range(100), [(101 + k, k % 7) for k in range(400)])   # as stock leaves it: 100 playlists, songs from 101 on
    ex(ask(db, built, LIST) == ask(db, stock, LIST, 100) and len(ask(db, built, LIST)) == 100, 'a database stock made: the same 100 playlists in the same order')
    ex(all(ask(db, built, SONGS, p) == ask(db, stock, SONGS, p) for p in range(100)) and len(ask(db, built, SONGS, 3)) == 57, 'and the same songs of each, in the same order')
    more = [501, 700, 1200]   # playlists made after songs were there: ids among the song rows
    db = database([*range(100), *more], [(101 + k, k % 7) for k in range(400)] + [(502 + k, 501) for k in range(5)] + [(1201, 1200), (1202, 0)])
    ex([r[0] for r in ask(db, built, LIST)] == [*range(100), *more], 'playlists past the first 100 are listed, no song is')
    ex([r[0] for r in ask(db, built, SONGS, 501)] == list(range(502, 507)) and [r[0] for r in ask(db, built, SONGS, 1200)] == [1201] and ask(db, built, SONGS, 700) == [] and ask(db, built, SONGS, 0)[-1][0] == 1202,
       'their songs are theirs alone: the playlist\'s own row is not one of them')
    keys = db.execute('select cd_num,min(id),max(id) from playlist where id<>cd_num group by cd_num').fetchall()
    ex([k for k in keys if k[0] > 100] == [(501, 502, 506), (1200, 1201, 1201)], 'the date keys (pl_keys) count songs only')
    db.execute(fill('delete from %s where id=%d', 501)); db.execute(fill(text(built, 0x75cbe4), 501))   # deletePlaylist, deleteAllMusicByPlaylist
    ex(not db.execute('select 1 from playlist where cd_num=501').fetchall() and [r[0] for r in ask(db, built, LIST)][-2:] == [700, 1200], 'stock\'s delete takes such a playlist and its songs')
    # apply() refuses a changed byte and writes nothing
    ident = lambda b, a: a
    img = bytearray(0x760000)
    for a, old, _, _ in plrows.EDITS: img[a:a + len(old)] = old
    for a, near in plrows.NEIGHBOURS: img[a:a + len(near)] = near
    for a in [e[0] for e in plrows.EDITS] + [n[0] for n in plrows.NEIGHBOURS]:
        bad = bytearray(img); bad[a] ^= 1; before = bytes(bad)
        try: plrows.apply(bad, ident); refused = False
        except ValueError: refused = True
        ex(refused and bytes(bad) == before, f'plrows refuses a changed byte at {a:#x} and writes nothing')
    plrows.apply(img, ident)
    ex(all(img[a:a + len(new)] == new for a, _, new, _ in plrows.EDITS), 'apply writes both statements')


def newid_tests(ctx):
    """createPlayListItem from PLID_SITE: s0 = the lowest free id, s1 = how many playlists there are, once as stock and once as built."""
    ex = ctx.expect
    PL_MAX = O['PL_MAX']
    ex(MANIFEST['hook_playlist_id'] == {'addr': pod.PLID_SITE, 'target': PSYMS['pod_plid_site']}, 'the manifest lists the hook')
    def new_id(low, count, top, stock=False):
        """The id the record gets, or -1 for the "full" end."""
        m = Machine(); u = m.u
        if stock:
            for a, w, _ in pod.PLID_PINS: m.setword(a, w)
        m.pl_rows = [(top, 0, '', '')]
        sp = STACK - 0x200; ends = []
        def stop(uc, at, size, _): ends.append(at); uc.emu_stop()
        for a in (pod.PLID_RESUME, pod.PLID_FULL): u.hook_add(UC_HOOK_CODE, stop, begin=a, end=a)
        for r, v in ((UC_MIPS_REG_SP, sp), (UC_MIPS_REG_GP, GP), (UC_MIPS_REG_S0, low), (UC_MIPS_REG_S1, count), (UC_MIPS_REG_S2, 0x1234), (UC_MIPS_REG_S3, 0x5678)): u.reg_write(r, v)
        m.calls = []; m.limit = 5000; m._icount = 0
        u.emu_start(pod.PLID_SITE, 0, count=100000)
        ex(len(ends) == 1 and u.reg_read(UC_MIPS_REG_SP) == sp and u.reg_read(UC_MIPS_REG_GP) == GP and (u.reg_read(UC_MIPS_REG_S2), u.reg_read(UC_MIPS_REG_S3)) == (0x1234, 0x5678),
           f'low {low}, count {count}: one way out, the frame, $gp, the name and the list as they were')
        return u.reg_read(UC_MIPS_REG_S0) if ends == [pod.PLID_RESUME] else -1
    for low, count, top in ((0, 0, 0), (7, 7, 300), (5, 60, 900), (99, 99, 4000)):
        ex(new_id(low, count, top) == new_id(low, count, top, True) == low, f'below 100 the id is stock\'s: the lowest free one, {low}')
    ex(new_id(100, 100, 4000, True) == -1, 'stock: full at 100 playlists')
    ex(new_id(100, 100, 99) == 100 and new_id(100, 100, 4000) == 4001 and new_id(100, 137, 9000) == 9001, 'from there the highest id of the table + 1, which no song has')
    ex(new_id(42, 300, 9000) == 42, 'a low id that came free is used again')
    ex(new_id(100, PL_MAX - 1, 9000) == 9001 and new_id(100, PL_MAX, 9000) == -1 and new_id(3, PL_MAX, 9000) == -1, f'full at PL_MAX ({PL_MAX}) playlists')
    ex(new_id(100, 100, 0) == -1 and new_id(100, 100, 0xffffffff) == -1 and new_id(100, 100, 0x7fffffff) == -1, 'a highest id that cannot be right (the statement failed), or none above it: full, no playlist on a guessed id')


SECTIONS = [order_tests, rows_tests, newid_tests]
