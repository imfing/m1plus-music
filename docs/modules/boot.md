# Boot logo, quotes, settings slides

**Sources:** `tools/mod_boot.py`, `tools/boot_logo.py`, `assets/boot-logo.svg`, `patch/power.c`,
`assets/S11logo_display_shell`.

## Logo

`/etc/init.d/S11logo_display_shell` runs `display_logo` on `images/xx/logo180.jpg` when `/mnt/data/config.ini` has
`ROTATEMODE=1`, else on `logo.jpg`. These are the only splash images. `display_logo` draws 1:1, so a replacement must be
a 320x480 baseline JPEG (`logo180` is `logo` turned 180 degrees).

The built-in logo is the outlined **M1+** wordmark on black, with no product name, so renaming the launcher does not
touch it. `tools/boot_logo.py` renders the SVG into the committed JPEGs; `mod_boot.py` pins both stock files.

## Card logo

The stock splash script (pinned by SHA-256) is replaced by `assets/S11logo_display_shell`, in shell only.

- **Display:** `/mnt/data/m1plus/boot-logo.jpg` (or `boot-logo180.jpg` under `ROTATEMODE=1`) when present, else the
  built-in file. There is one `display_logo` call.
- **Import** (in the background, beside the display): waits for `/mnt/mmc` in `/proc/mounts`, since the card mounts
  after the splash. `/tmp/mmc_add` is no sign: `add_removesd.sh` touches it even when the mount fails. Then it follows
  `/boot-logo.jpg` on the card:
  - **Changed** (md5 differs from `boot-logo.md5`): the size is read from the JPEG's frame header before anything is
    decoded; stock `ffmpeg` scales it to 320x480 (aspect not kept) with a `-max_pixels` bound, since it follows a later
    frame header the script never reads. Results are installed by `mv`; the md5 is written only once both are in.
  - **Unchanged** or **no card:** nothing happens.
  - **Missing** from a mounted card: the three files are deleted.
- **Limits:**
  - Files over 2 MB are ignored.
  - **Refused**, with the md5 kept so the file is not looked at again: no JPEG frame header, over 4096 px a side or over
    8 megapixels. ffmpeg decodes the whole frame before scaling, about 2 bytes a pixel, and the player has 128 MiB.
  - **A failed conversion** keeps the old logo and writes no md5, so the next boot tries again.
  - A JPEG's EXIF orientation is not applied.
- A new file shows from the second power-on: the first imports it.
- The power-off page shows the imported logo too (payload hook 48, `pwr_shutdown_image`). No file, a failed decode or a
  size other than 320x480 keeps the built-in picture. Under `ROTATEMODE=1` AWTK turns the page, so the upright copy
  serves both. Every power-off opens this page.

## Quotes

The stock font gives the curly quotes the CJK em advance, so "Paul's" shows a wide gap. The build step can map them to
the straight glyphs, but it accepts a non-stock font only if every curly quote is already mapped and narrower than half
an em; with Inter the release keeps them curly.

## Slides

Every settings window in `ui/systemset/` slides in from the right and back out (`mod_boot.apply_anim`).
`fwupdate_page` and `fwdownload_page` stay stock, the way back to a known build. There is no switch; a stuck page needs
a code change.

## Slide safety rule

A close animation keeps the window in the stack, visible, until it ends in the main loop. Code that pops windows in a
loop and expects the stack to change synchronously (`while (top != X) navigator_back();`) would spin until the watchdog
reboots. The only such loops in stock are Album detail "play from here" and the jump list. Both stop at the first
`playing_page` or `home_page` and are reached only from library pages, the More dialog, the Home dispatcher and search,
never from settings code. So the slides stay on all settings windows; new code must not add such a loop reachable from
them.

Behaviour differences without hanging: the folder-scan dialog on the specified-folder page opens late after Back, two
closes or opens within one slide share a pending slot, and the pull-down to settings slides in while the finger is down.

## Theme at boot

The stock theme choice is forced to `default` by a pinned clamp ([theme](theme.md) "theme1 is off").
