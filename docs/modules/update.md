# Software Update

**Sources:** `patch/lvextra_pages.c` (`lvupdate_open`, `lvtext_open`), `patch/lvgl/lvcard.c`, `patch/update.c` (entry),
`patch/upver.c` (version rules, notes parser), `patch/pcnet.c` (check and download jobs).
Over Wi-Fi the page finds the newest GitHub release, downloads its `update.bin` to `/mnt/mmc/update.bin`, then calls
the firmware's own TF card update. **Stock still does the battery check, the confirmation, the MD5 checks and the
flash**; nothing here touches flashing, the bootloader or the recovery kernel.

No hook. The entry is a row on Settings > General, the network is the shared libcurl worker (one job slot,
[network](network.md)), and the hand-over is a pinned call of stock's TF card update click handler. Stock's TF card
update page stays under All System Settings.

## The page

The states and their texts are in `patch/lvextra_pages.c` (strings are translation keys, [i18n](i18n.md)). A failed
check or download names its cause (Wi-Fi, clock, CA bundle, certificate, connection, not a release answer, wrong
package, card full, write failure, memory) and Try Again repeats the job that failed.

- **Download and Install** asks first in the confirm dialog ([overlays](overlays.md)), labelled Cancel / Download.
  `lvconfirm_labels` names the buttons; a timer relabels stock's dialog when the fallback shows. Cancel or Back starts
  nothing and makes no request.
- **Download popup:** progress and Cancel. Cancel or Back stops the worker, deletes the `.part` and keeps the old
  `update.bin`.
- **When the download finishes**, stock's TF card update is called on the next tick. The page clears its block first:
  stock's fallback dialog is translucent and the pills would show through. After a No, the page offers Install again.
- **Check Again** asks GitHub again; an already downloaded version can be downloaded again, and the old file stays until
  the new one is verified.
- Opening the page forgets an old answer or failure but keeps a finished download. Closing the page cancels what runs.
- While a job runs, the page calls `reset_poweroptions_timer(1, 1, 0)` once a second: standby would stop the Wi-Fi. The
  screen light is left alone.
- **One job at a time**, the worker slot of `pcnet.c`. A running Podcasts download has its own thread and goes on
  beside it.

## Release notes

After a check that ends in an offer, the same job asks the GitHub API for the release of the tag found (never `latest`)
and keeps its `body` in memory (nothing on the card).

- **Only HTTP 200 counts and every failure is non-fatal** (rate limit, network, an answer over `PN_UP_API_CAP`, a
  missing or malformed `body`): the offer stays without notes. A new check clears old notes.
- `up_notes` reads only the top-level `"body"` (never one inside `author` or `assets`), cleans the Markdown to plain
  text and cuts it at `UP_NOTES_MAX` on a character boundary.
- The `Accept` header is not sent: it needs `curl_slist_append`, which the payload does not import.

The notes open with `lvtext_open` (also used by the Lock Screen's wallpaper instructions, [lockscreen](lockscreen.md)).

## Version rules (`patch/upver.c`)

- **The tag** is exactly `D+.D+.D+` (1 to 5 digits each, nothing before, between or after). Anything else is "can't
  check", never "newer".
- **The comparison** is numeric, major then minor then patch.
- **The build's version** is `tools/build.py VERSION`; `REPO` there is the one place the repository is named.
- **A release build** is offered only a strictly newer tag. **A development build is always offered the latest
  release.** Stock's updater refuses only an identical version, so this page is the only downgrade guard.

## The check

`pn_up_check` (after the guards: card, Wi-Fi, clock, CA bundle) sends a header-only request to
`https://github.com/<repo>/releases/latest` without following redirects, https only, verification on. Only a redirect to
exactly `https://github.com/<repo>/releases/tag/<tag>` with a tag that parses is accepted; anything else is "can't
check", never "up to date". The offered tag is held for the download.

## The download

`pn_up_download` needs an offered release and at least `PN_UP_FREE` (110 MB) free on the card. Then:

1. `update.bin.part` is deleted and created fresh (no resume: a half file is not trusted).
2. It fetches `releases/download/<tag>/update.bin` **by the tag the page showed**, so a release published meanwhile
   cannot swap in another version. Redirects are followed, https only, at most `PN_UP_CAP` (128 MB); a stalled
   transfer ends.
3. On success (HTTP 200, length matches `Content-Length` when given): `fsync`, close.
4. **The package must say it is the version offered** (`up_info_ok`): a tar whose first member is exactly
   `firmware_v20.info`, line 1 `Shanling M1 Plus`, line 2 `<prefix>-<tag>` with any `V<n>.<n>` prefix. Stock checks the
   other members' MD5s at install time.
5. `rename(.part, update.bin)`, then `fsync` of `/mnt/mmc`. **Any failure before the rename deletes the `.part` and
   leaves the old `update.bin`.**

`SHA256SUMS` (uploaded by `make publish`) is not verified: the file is trusted by TLS to GitHub, curl's length check,
the info lines and stock's MD5 check.

## Development channel

A local server can stand in for GitHub; its address goes in a card file (`UP_CHAN_FILE`, `tools/ota_server.py`); see
[workflow](../workflow.md) (`make ota-serve`, `make ota`). The package checks still apply. A development tag is a
package prefix, `z` and 1 to 12 capital letters (`V2.1zABCDAAAB`); line 2 of its package is the tag itself
(`up_devtag`).

## Pinned stock call

`tf_update_click` is the click handler of stock's "TF card update" row (`TF_UPDATE`, `TFUPDATE_PINS` in `tools/pod.py`).
It ignores its arguments and uses no page state: it shows stock's confirm (only Yes goes on), checks the package and
opens the flash dialog or one of stock's messages (low battery, no firmware, latest, no card, no memory). The payload
calls it directly on the UI thread, so no hook, patched word or import is needed.
