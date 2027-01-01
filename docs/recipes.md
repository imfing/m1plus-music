# Change recipes

Every touchpoint of the common changes. Copy the precedent; read only the feature's module doc.

## Where things live

| What | Where |
|---|---|
| Page registry: `Page`, `Row`, `PAGE_ORDER`, `*_PAGE_INDEX`, `ACT_*`, `*_ACTIONS`, `VALUE_INIT`, `SETTING_FILES`, `INFO_*` | `tools/pod_pages.py` |
| Settings cards: generated table, values and taps, drawing | `POD_LVSET_PAGES` in `tools/pod.py`; `patch/lvset.c`; `patch/lvgl/lvcard.c` |
| Payload build: `SOURCES`, `FUNCTIONS`, `DATA`, `POD_<X>_PAGE` (`gen_stock_h`), `--undefined=`, hooks & `check_pins` (`patch_demo`), `hook_*` | `tools/pod.py` |
| Pinned sites and words (`<X>_SITE`, `<X>_PINS`) | `tools/pod_pins.py` |
| Crossfade decoder calls (`AO_SLOTS`, `UNINIT_CALLS`) | `patch/xfade.c`, `patch/xfsrc.c`, `tools/mod_player.py`; [Crossfade](modules/crossfade.md) |
| Translations (`_t`) | `tools/pod_i18n.py` |
| Row icons | `tools/mod_icons.py` `CARD_GLYPHS`; menus: [icons](modules/icons.md#menus) |
| Row dispatch (`acts.h` generated): `on_row`, `pod_switch`, `open_page`, `pod_open_*` | `patch/m1plus.c` |
| `*_FILE`, `pod_open_*` | `patch/home.h` |
| Payload entry points & hooks; stock offsets & constants | `patch/entries.h`; `patch/offsets.inc` |
| Settings Files | `patch/setfiles.c` |
| Emulator (`test/pod/harness.py`) | Guard `m.count()` and cost assertions with `if PERF`. Register subprocess tests in `SUBPROC_MODS` or `_needs_fork` in `tools/check.py`. |
| Cache | Use literal `sibling('module')`. Add host helpers to `_dev_test_keys` in `tools/check.py`. |
| Real frames of our pages (`SHOTS`, `@live`) | `tools/preview/manual_shots_*.py`, `tools/preview/manual_frames.py` |
| Hook inventory (numbered); stock addresses table | [payload](modules/payload.md) "Hook sites"; [addresses](modules/addresses.md) |
| Multi-select (`m1_sel_*`) | `patch/selmode.c`; [select mode](modules/selmode.md) |
| Which file draws which page | [LVGL pages](modules/lvgl.md#pages); lists [LVGL lists](modules/lvgl-lists.md) |

`uv run python -I tools/check.py --list` lists every test section.

## Switch row (a persisted on/off setting)

Precedent: Buttons & Power > the swipe up to Home (`git show 97e39839`; skip its hook parts).

1. `tools/pod_pages.py`: new `ACT_<X> = <next unused id above the maximum>` with a comment saying
   where it is used. Add it to `SWITCH_ACTIONS` and a `Row('<Label>', ACT_<X>)` to the page's
   `layout`. If persisted, append its file name to `SETTING_FILES`, then increase `INFO_DUR` and
   `INFO_SFOLD` by one. The id is written only here: `tools/pod.py` generates `acts.h`.
2. `patch/m1plus.c`: add `{ACT_<X>, <x>_setting, <x>_toggle}` to the `pod_switch` table.
3. `patch/home.h`: `<X>_FILE` (`/mnt/data/m1plus/<name>`; state about library items goes on the
   card in `/mnt/mmc/.m1plus/`), plus the setter and getter declarations. Implement them in the
   feature's `.c` file with `home_write_atomic` or `home_set_digit` (temp file, then rename).
4. `patch/setfiles.c`: add `{<X>_FILE, K_CHAR}` and bump the count in the comment.
5. `tools/pod_i18n.py`: `_t(...)` for the label and any note; `tools/mod_icons.py`: the row icon.
6. Tests: the feature's module test, `settings/layout_tests`, `i18n`.
7. Docs: [settings files](modules/settings-files.md), the module doc, the manual's chapter (`docs/manual/chapters/`).

## Value row and picker page

Precedent: Lyrics Text Size (`ACT_LYRSIZE`, `ACT_LYRSIZESET`).

- The value row's `ACT_` goes into `VALUE_ACTIONS` and `VALUE_INIT`; the picker's rows use a second
  `ACT_..SET` in `CHECK_ACTIONS`. The picker is its own `Page` (next recipe).
- `patch/m1plus.c`: add the pick definition that `pick_set_of` finds, and the value text.

## Settings page

`tools/pod.py` generates the table for `patch/lvset.c`.

1. `tools/pod_pages.py`:
   - `<X>_PAGE = Page('m1plus_<x>', 'm1plus_<x>_page', '<Title>', layout=[...])`.
   - Append `'m1plus_<x>'` to `PAGE_ORDER` to preserve page numbers.
   - `<X>_PAGE_INDEX = page_index('m1plus_<x>')` and the parent row `Row('<Title>', ACT_PAGE, <X>_PAGE_INDEX)`.
2. For `POD_<X>_PAGE`, add `'<X>'` to the macro tuple in `gen_stock_h`. For external callers add
   `pod_open_<x>` in `patch/m1plus.c` and `patch/home.h`.
3. New card type: class in `tools/pod_pages.py`, height in `tools/pod_settings.py` (`item_h`), `LVP_*` branch
   in `tools/pod.py` (`POD_LVSET_PAGES`), item in `patch/lvset.c`, drawing in `patch/lvgl/lvcard.c`.
4. Register link icons in `tools/mod_icons.py` (`CARD_GLYPHS`), strings in `tools/pod_i18n.py` and
   untranslated terms in `SAME_AS_ENGLISH` (`test/pod/i18n.py`).
5. Update page keys in `test/pod/settings.py`. Run `lvset`, `settings/layout_tests`, `i18n`, `assets`.
6. Preview (below). Update the module doc, [settings](modules/settings.md) "Page tree" and the manual chapter.

## LVGL page

Precedents: `patch/lvalbums.c` for a list, `patch/lvstats.c` with `patch/lvgl/lvst.c` for an own view.

1. `patch/lv<x>.c` (stock side: `lvh_page`, data, actions) and, unless it is a list, `patch/lvgl/lv<x>.c`
   (view). The two sides share plain structs only ([LVGL pages](modules/lvgl.md#build)).
2. New `patch/*.c` files go in the sources list in `tools/pod.py`; `patch/lvgl/*.c` are picked up.
3. An opener that returns 0 or -1, in `patch/entries.h`; a page with a number gets its line in `open_page`.
4. Tests: `test/pod/lv<x>.py` after the precedent's, in Dark and Light. Docs: `docs/modules/<x>.md`, its row in
   [architecture](architecture.md) and in [LVGL pages](modules/lvgl.md#pages).

## Looking at a page

Real frames: the built payload in the tests' emulator. Any built tree will do:

```sh
uv run python -I tools/preview/preview_manual.py --tree work/check/release/work/mod-release --out out/preview NAME
```

`NAME` is a `SHOTS` entry in `tools/preview/manual_shots_*.py`. A new page or state gets a function under
`@live` there (`manual_frames.settings` opens a Settings page by its key). Crop with `tools/peek.py`.
Several older `tools/preview/preview_*.py` painters need page files that no longer exist and fail.

## Call-site hook (stock calls ours instead of a stock function)

Precedent: the Volume page's tap (`VOLUME_SITE`, hook 33); its pins, stub and tests, not its page. Read
[safety](modules/safety.md) first. A boot-reachable site needs bounded work and must fall back
to stock.

1. `tools/pod_pins.py`: add `<X>_SITE = 0x...` and `<X>_PINS`: the site word, its delay slot, the
   instructions the hook relies on, and the prologue of every stock function it calls, each as
   `(addr, word, reason)`. Read words with `uv run python -I tools/stock.py addr ADDR [LEN]`
   (also `sym`, `callers`, `strings`).
2. `tools/pod.py`:
   - `<X>_PINS` into the `check_pins(...)` sum in `patch_demo`.
   - The `struct.pack_into(... jal(ps['<fn>'], <X>_SITE))`.
   - The site into the hook-overlap tuple (`HOME_CLICK, HOME_INIT, ...`).
   - `--undefined=<fn>` and `'hook_<x>'` in `main`'s manifest.
   - Stock symbols the C code calls go in `FUNCTIONS` and `DATA`.
3. `patch/entries.h`: declare the hook with a `payload hook N` comment. On any failure it calls
   the stock function it replaced.
4. Tests that list every hook: `test/demo_diff.py` (`allow(...)` and its check),
   `test/pod/rows.py` (`allowed`), `test/pod/lyrics.py` (the manifest `hook*` keys), and the
   harness stub if the hook calls an unstubbed stock function.
5. Docs: a row in the [payload](modules/payload.md) "Hook sites" table (the next free number) and
   the [addresses](modules/addresses.md) row.

## New payload source file

1. Add `patch/<x>.c` to the sources list in `tools/pod.py` and declare its entry points in
   `patch/entries.h`.
2. Stock calls go through the `FUNCTIONS` table (it generates `stock.h`); grep it before adding one.

## Rootfs binary patch (`tools/mod_<x>.py`)

Precedent: `tools/mod_bluealsa.py` (call-site hooks and a C payload in `bluealsa`).

1. `tools/mod_<x>.py`: pin the stock input by SHA-256 and exact offsets/bytes/ELF fields, raise
   `ValueError` on a mismatch, keep stock mode and mtime with `write_keep_mode`, leave the kernel
   `xImage` untouched.
2. `tools/build.py`: append `('mod_<x>', [])` to `STEPS` (implement `added_rels` if adding files;
   add to `DEMO_STEPS` if it edits `demo`).
3. `test/pod/<x>.py`: stock pin, determinism, mode/mtime, refusals on bad input, ELF/disasm
   checks, Unicorn execution of injected machine code.
4. Docs: `docs/modules/<x>.md` with rows in [architecture](architecture.md) and
   [pipeline](modules/pipeline.md); run `make test TEST=<x>,docs`.

## New stock firmware version

1. Put the package in `firmware/`, pin its SHA-256 in `tools/build.py`, set `STOCK_VERSION`, unpack
   it, then update the base steps and `DEMO_SHA` in `tools/mod_space.py`.
2. `tools/stockmap.py inventory`, `apply --write`, `verify`; `residual` lists the sites inside
   functions stock rewrote, which need reading.
3. The map cannot see: literals in the address range that are not addresses (colours), assembly text in
   `tools/pod.py` stubs (gp-relative offsets), stand-alone words (tool edits, displaced words, test
   expectations), GOT offsets in test fixtures, jump tables relative to `$gp`, fake memory images sized for
   the old binary, machine-code blobs.
4. `hciplayer` (`tools/mod_player.py`; payload base against `.bss`) and `bluealsa`
   (`tools/mod_bluealsa.py`) are separate. Check each stock change against the hook's
   assumptions, not only the bytes. Pin each payload address (tests check).
5. Read stock's behaviour changes in the functions we call before trusting green tests, then `make dev`.

## Collateral to expect

- Route manual fullscreen opens through `lvh_open_fullscreen` even if the page exists.
- Use named `lvh_page` fields. Keep `park` read-only and save view state in `suspend` before `wake`.
- A new top-level icon PNG prefix goes into `NEW_IMAGES` in `test/pod/navbars.py`.
- A change to stock `ui/*.bin` changes `test/navbars-stock.sha256`; regenerate only if intended.
