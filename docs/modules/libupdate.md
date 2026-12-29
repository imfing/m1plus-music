# Update Library

**Sources:** `patch/libupdate.c`, `patch/lvset.c` (page), `patch/lvedit.c` + `patch/lvgl/lvlist.c`
(`lvlupick_open`, Choose Folders), `patch/lupick.c`, `patch/m1plus.c` (entries), `tools/pod_pins.py`
(`LIBUPDATE_PINS`, `LIBUPDATE_SITE`, `LIBUPDATE_PATH_SITE`), `tools/mod_polish.py` (`edit_scan`).

Our page replaces stock's `systemset/updatemusic_page` (All System Settings keeps stock's). The scan stays
stock's (the scan dialog and its two workers); Choose Folders is our picker. It adds the song count and the last
scan time.

## The page

| Row | What it does |
|---|---|
| Songs | stock's own count query on `songtable`; `-` on failure |
| Last Updated | the recorded scan time, `-` when none |
| Update Now | stock's handler `0x4afad0`: the scan dialog, a full scan that drops and rebuilds `songtable` |
| Choose Folders | stock's card check (`0x4afc54`, else `msg_nottf`), then [our picker](#the-folder-picker-choose-folders) |
| Auto Update | stock's toggle `0x4afb1c`: `autoscan_flag`, `[SYSSET] AUTOSCAN` |

Values are re-read whenever the page comes to the front. Notes explain that Choose Folders only adds (use Update
Now to remove deleted songs) and when Auto Update runs. Stock's triggers are unchanged: a hot card insert and
the end of a USB transfer set a pending flag (`0xa088c0`) and the main loop opens the scan dialog.

## Last Updated

`/mnt/mmc/.m1plus/library-updated` holds the Unix time, written atomically by `m1_card_write` (library state
lives on the card). No card, an unset clock (`M1_MIN_EPOCH`) or a failed write keep the old record. It shows as
Today / Yesterday / date in local time, following 24-Hour Time.

### The hook (payload hook 34)

The scan dialog's 200 ms timer (`0x47c0c0`) polls the state word `0xa08150` (0 running, then counting up) and at
3 quits. Its first "finished" refresh call (`0x47c0fc`) becomes `lu_scan_finish`: stock's refresh, then the
record if the state is 1, `toolsGetUserStop()` is 0 and the scan committed. All scans (Update Now, Choose
Folders, Auto Update) pass here.

- **Commit flag:** both scan functions end with `toolsDatabaseCommit` (`0x5f1b60`); the two calls (`0x4ea4b0`,
  `0x4ea5dc`) become `lu_commit` / `lu_commit_folders`, which also handle [sort tags](sorttags.md). Stock drops
  the COMMIT result, so `lu_commit` runs COMMIT itself when uncommitted rows remain (word `0xa0f7f0`) and sets
  `lu_committed` only on `SQLITE_OK`.
- **Batch COMMIT:** the insert path commits every 100 rows and drops the result (`0x5f2280`); `lu_batch_exec`
  sets `lu_failed` on a failure or on any statement other than `COMMIT;` (the error path's `ROLLBACK;`).
- A failed `toolsInitDatabase` skips scan and commit, so nothing is recorded.
- Cancel sets the stop byte `0xa0f7f8`, which the worker does not clear (the dialog's init does); that byte tells
  a cancelled scan from a finished one. A cancel in the 200 ms after the worker returns is also not recorded.
- Pinned by `LIBUPDATE_PINS`. One small write per scan on the UI thread. Not on the boot path; no kill-switch
  read, like other tap-only hooks.

## The scan dialog's folder line

Stock shows the folder being scanned on one line, so a deep path ran off both edges. `edit_scan` makes the label
two lines, and `lu_scan_path` (hook 34, around the label's `widget_set_text_utf8` at `0x47bda8`) re-sets a long
path as two lines, breaking at `/` or a space and eliding the middle so the folder's own name stays. Short paths
keep stock's text.

## Entry points

| Entry | Path |
|---|---|
| Settings > Library > Update Library | our page |
| Menu / Extras "Update Library" (item id 2) | `home_open`: ours, stock's dispatcher where it will not open |
| Stock Home grid tile | `m1plus_home_click` (hook 1): ours unless the kill switch exists or it will not open |
| All System Settings | stock's page; Control Center and Pod have no entry |

## The folder picker (Choose Folders)

`lu_folders` keeps stock's card check, then opens `lvlupick_open`, stock's `systemset/specfolder_page` if that
fails.

- **Listing** as stock's `toolsLoadDirectory` (`0x5ec414`): folders only, no dot names, `lost+found`,
  `System Volume Information`, `RECYCLER`, `$RECYCLE.BIN` or `lockscreenimage`; `Android/data` lists nothing.
  Order is our lists' name order. Limits are the `LVE_LP_*` constants.
- A chevron means the folder holds folders (probed lazily).
- **Selection:** a set of full paths, at most 256 across levels. A selected folder covers its subtree (shown
  ticked and dimmed); selecting a folder drops its selected descendants. Select All / Deselect All acts on the
  current level (`lve_lp_selall_action`) and fills up to the limit.
- The pill is "Scan N Folders". Back pops a level; the hardware Back key closes the page.
- **Scan** as stock's `btn_startscan` (`0x4ad458`): `stop_player`, a deque of paths, close the picker, then the
  scan dialog (`scanSpecFolder`, add only), which returns to Update Library.
- Stock destroys the deque right after opening the dialog while its worker still reads it; the picker keeps it
  and `lvlupick_scan_done` destroys it at the first finished tick.
