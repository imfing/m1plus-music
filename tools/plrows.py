"""Which rows of the `playlist` table are playlists and which are songs (docs/modules/playlists.md "The stock database calls").

Stock tells them apart by number: `id <= 100` is a playlist, `id > 100` a song, so there can be 100 playlists. But a playlist's own
row always has cd_num = its id (createPlayListItem stores the id in both) and a song's row never has: its cd_num is its playlist's id,
which another row holds, and ids are unique. Two NUL-padded statement literals are overwritten in place, within their slots, to ask that instead. A
playlist can then have any free id, and a database stock made reads the same rows as before: nothing is renumbered.

The ids themselves are given out by payload hook 54 (patch/playlists.c pl_new_id, tools/pod_pins.py PLID_SITE).
`delete from %s where id > 100 and cd_num = %d` stays: its one caller path deletes the playlist of that id too.
"""

# (address, stock slot bytes, new slot bytes, what); a slot runs to the next string, so len(old) == len(new)
EDITS = (
    (0x750564, b'select * from %s where id <= %d\0', b'select*from %s where id=cd_num\0\0',
     'getAllPlayList: the playlists (its sprintf still passes 100, which no conversion reads)'),
    (0x750b40, b'select * from %s where id > 100 and cd_num=%d\0\0\0', b'select * from %s where cd_num=%d and id<>cd_num\0',
     'getMusicByPlayList: the songs of one playlist'),
)
# neighbours that must stay as they are: the next literal of each slot, the code that uses the two, and the column's type
NEIGHBOURS = (
    (0x750584, b'select * from %s ORDER BY id DESC\0'), (0x750b70, b'Playlist%d\0'),
    (0x4ecb80, bytes.fromhex('6405a524')),   # getAllPlayList: addiu a1, a1, 0x564 (the sprintf's delay slot)
    (0x4ee4d4, bytes.fromhex('400ba524')),   # getMusicByPlayList: addiu a1, a1, 0xb40
)


def apply(patched, fileoff):
    """Check every stock slot and neighbour in the bytearray `patched`, then write the new text; a mismatch changes nothing."""
    for a, old, new, what in EDITS:
        assert len(old) == len(new) and new.endswith(b'\0'), what
    for a, text, what in [(a, old, what) for a, old, _, what in EDITS] + [(a, text, 'neighbour') for a, text in NEIGHBOURS]:
        o = fileoff(patched, a)
        got = bytes(patched[o:o + len(text)])
        if got != text: raise ValueError(f'{a:#x} ({what}): {got!r} != pinned {text!r}')
    for a, _, new, _ in EDITS:
        o = fileoff(patched, a)
        patched[o:o + len(new)] = new
