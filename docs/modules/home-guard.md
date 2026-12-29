# Home, the boot guard and the window stack

**Sources:** `patch/home.c`, `patch/home.h`.
`home_page_init` starts M1+ Music behind a durable crash marker and falls back to stock on failure.
It is the startup UI hook; the separately constrained podcast tag-reader hook can also run through
Memory Playback. See [payload safety](safety.md).

## Boot sequence

`main -> application_init -> navigator_to("home_page") -> page-init dispatcher -> home_page_init`
(the hook; `tools/reach.py` confirms it is the only route). The hook `m1plus_home_init`:

1. **runs the stock `home_page_init` to completion** (`stock_home_init_trampoline`) and returns its
   result;
2. only if it returned `RET_OK` for a non-null window, runs `home_boot(win)`. The state is stock until
   everything succeeded:
   1. **kill switch** `/mnt/mmc/m1plus-off` (SD, may not be mounted yet) or `/mnt/data/m1plus-off`:
      stop;
   2. **marker found** (`/mnt/data/m1plus-run`): the previous attempt never proved itself. Write the
      sticky note `/mnt/data/m1plus-bad`, set `/mnt/data/m1plus-start` to `0`, remove the marker,
      stop. If the note cannot be written the marker stays, so every later boot is stock too;
   3. **bad note found**: stop (sticky: a crash cannot alternate with good boots);
   4. read the setting (`/mnt/data/m1plus-start`: `0` = Shanling, missing or anything else = M1+
      Music). It does not stop the guard: the Shanling start is armed too, because step 7 adds the
      grid icon;
   5. **write the marker**: temp file, `fsync`, `rename`, directory `fsync`. The open and the
      `fsync` must succeed (an unconfirmed marker is not armed on); any failure stops with no marker
      left;
   6. **arm**: a one-shot UI timer (5 s, `CLEAR_MS`) removes the marker and fsyncs the directory;
      with no timer the marker is removed at once;
   7. if ready: **add the "M1+ Music" icon** to the grid (`hm_add_icon`; any failure adds nothing),
      register a Home `EVT_WINDOW_TO_FOREGROUND` handler and run the boot-time setup (`fr_boot` CJK
      forms, `kp_seek_boot`, `kp_home_boot`). `hm_swap_player` then replaces a stock `playing_page`
      that Memory Playback or Car Mode opened during stock init (not AirPlay or DLNA) with LVGL Now
      Playing, under the now-durable marker. When the setting is M1+ Music, the grid content is hidden
      (after the marker is durable) and the first menu open is scheduled.

`home_boot` first runs `vupage_boot`, `rd_icy_boot` and `xfade_boot`, before anything is armed: each
clears a mark an earlier run left ([vu](vu.md), [radio](radio.md), [crossfade](crossfade.md)).

Only one-shot UI-thread timers and plain file calls through demo's own GOT. No thread, no polling,
nothing in paint or the main loop.

**Why this hook and not the Home foreground handler:** the foreground event fires when a window above
Home closes but not at start-up (the first open dispatches `WILL_OPEN` / `OPEN`). Hooking
`home_page_init` gives the start-up trigger and lets the same function register an extra foreground
handler with `widget_on`, so the foreground path needs no second hook.

### The grid icon

`hm_add_icon` builds one cell exactly as stock's icon builder does and puts it in the last page's first
free slot, or a new page. Anything unexpected (no `home_sview`, not a `slide_view`, too many pages or
cells) or a failed constructor adds nothing. Stock's rebuild (Home customisation) drops the icon, so
`hm_fg` re-adds it.

## Guard guarantees and limits

The stock function completes before payload work. File or timer failures or a kill file leave startup
stock. Arming needs the marker and bad note absent. A start that dies after arming leaves the marker;
the next start writes the sticky note (or, if it cannot, leaves the marker) and runs stock; every
start after that finds the note or marker and runs stock. At most one crash, never an alternation.
The menu open is covered by the same marker.

Residual risks:

- A power-off within 5 s counts as a failed start (the next start is stock; turn **Boot to M1+
  Music** on again).
- A hang inside `fsync` on a broken flash filesystem would hang the UI thread before the marker is
  durable.
- Misbehaviour after the 5 s window is not caught.
- The SD kill switch is read inside the hook, so a real boot loop before the hook runs needs a
  reflash ([payload safety](safety.md)).

## Files and the kill switch

| path | meaning |
|---|---|
| `/mnt/mmc/m1plus-off` | SD kill switch: the payload does nothing at boot (no icon), the icon does nothing, the row fit is off |
| `/mnt/data/m1plus-off` | the same in flash (cannot be created without a shell) |
| `/mnt/data/m1plus-run` | the crash marker: exists from "armed" until 5 s later |
| `/mnt/data/m1plus-bad` | the sticky note when a marker was found; removed by turning on **Boot to M1+ Music** |
| `/mnt/data/m1plus-start` | the setting: `0` = Shanling, missing or anything else = M1+ Music (temp + `fsync` + `rename`) |
| `/mnt/data/m1plus/home-menu` | the menu's items in order and the turned-off ones: [menu](menu.md) |
| `/mnt/mmc/m1plus-log` | opt-in: if this empty file exists, events are appended to `/mnt/mmc/m1plus.log` |

Page settings files: [settings](settings.md).

The setting is an own file, not `config.ini [M1PLUS]`: `write_int_config` rewrites the shared config
the stock app parses at start-up, and a bad write there is a boot risk.

`home-menu` is on the boot path (the menu is the Home screen at start-up), so it is read with one
small plain `read` and never written while reading; a missing, corrupt or duplicated file gives the
default list, and Settings stays reachable from any file ([menu](menu.md)).

## Window stack

The menu is not the bottom window: stock code looks Home up by name (`home_page`; the "play from here"
loops stop at it, `navigator_back_to_home` closes down to it), so the menu is opened with `window_open`
above the stock Home. Home's `TO_FOREGROUND` is the single "we are home again" trigger: `hm_fg` only
schedules a short timer, and `hm_open` opens the menu only if the topmost visible normal window is the
opened stock Home (retrying while Home is not opened yet). Whatever else is on top wins. The open is a
one-shot timer, never inside the event, so no window opens while the manager is closing one.

- The go-home idle callback and `navigator_back_to_home` force-close everything above Home, menu too;
  `TO_FOREGROUND` then reopens it. A hardware Back on the menu closes it and it reopens (the loop
  breaks through Settings > Developer > Open Shanling Home, which `hm_fg` honours).
- "Play from here" and jump-list loops pop with `navigator_back` until `playing_page` or `home_page`, so
  they can pop every payload page down to Home. A change that adds a page to the stack must be checked
  against them.
- No close animations on payload pages, and nothing in the payload loops on `navigator_back`.

**The grid is never shown under the menu and never blank.** The grid content is hidden from
`home_boot` on, the window under the menu is plain black, and every give-up (kill switch, no top
window, Home never opened, `window_open` failure, a refused timer) shows the grid again. Home coming
to the foreground with no menu to follow (the kill switch appeared, or Boot to was switched to
Shanling) shows it too (`hm_fg`). Stock Home keeps all its widgets, so every stock `widget_lookup`
resolves. Hiding `app_gesture` assumes stock never toggles its visibility itself.

## Recovery

Any bad state: reflash a stock image (`tools/build.py --restore`); it does not touch `/mnt/data`,
where the marker and settings live, and nothing stock reads them. A start that cannot proceed falls
to stock by itself after one bad boot.

A fallback boot is stock and adds no grid icon (the icon is boot code, so it sits behind the sticky
note like everything else). The way back is the **recovery fallback** in the Home icon tap hook: while
the bad note exists, a tap on the Tidal icon (id 1) opens the M1+ Music menu (with Back) instead of
Tidal. Settings > Developer > **Boot to M1+ Music** (switch on) clears the note and sets the start
file, and the next boot arms the guard again. Settings is reachable there even when a saved menu
hides it, through the always-shown Extras row. Without the note, or with the kill switch on, Tidal is
stock; if the menu cannot open, the tap falls through to stock. From a shell, deleting
`/mnt/data/m1plus-bad` and writing `1` to `/mnt/data/m1plus-start` does the same.
