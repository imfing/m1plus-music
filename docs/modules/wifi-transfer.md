# Wi-Fi Transfer

**Sources:** `patch/netservice.c` (switches and address), `patch/lvset.c` + `patch/lvgl/lvcard.c` (pages,
`lvs_wt_start` / `lvs_wt_stop`), `patch/qr.c` and its model `tools/qr.py`, `patch/webapi.c` (`api.cgi`),
`assets/webapp/index.html`, `tools/mod_webapp.py`, `NETSERVICE_PINS` in `tools/pod_pins.py`.

Stock runs `thttpd -C /etc/thttpd.conf` while Wi-Fi Transfer is on (port 8888, `dir=/usr/share/web`,
`cgipat=**.cgi`, `user=root`). We leave the player binary, thttpd and its config alone and replace what it
serves: one CGI (`/cgi-bin/api.cgi`) and one vanilla-JS page. No hook, nothing at boot or paint. Stock shipped a
GCDWebUploader port with shell-injection and JSON-escaping faults; the build removes all of it.

## Network Services and the device page

Settings > Network Services and its Wi-Fi Transfer page replace stock's `netservice_page` and
`wifitransport_page` (stock's stay under All System Settings). State is stock's own bytes.

- **Network Services:** AirPlay and DLNA switches (stock's `airplay_switch` / `dlna_switch`; no AirPlay-playing
  guard, unlike the [Control Center tiles](pulldown.md); without Wi-Fi a toast, the byte still stored),
  SyncLink (stock's page) and Wi-Fi Transfer.
- **Wi-Fi Transfer:** a hero or, in its place, the address as a QR code; the address `<ip>:8888` (`-` without a
  connection, refreshed by polling), a note and the Show / Hide QR Code pill.
- The row and the Control Center tile open the page only while Wi-Fi is connected (`ns_transfer_ok`). There is
  one window: one left behind the player is reused.

**Server lifecycle** (`patch/lvset.c`):

- Opening calls `stop_player()` then `switch_wifitransport(1)`, as stock does. Media keys `0xd5`..`0xd7` are
  swallowed; volume keys work.
- Leaving the page or closing the window calls `switch_wifitransport(0)`.
- The Now Playing button also stops the server; the page restarts it, without stopping the player again, when
  back in front. (Stock leaves it running under the player, with pull-down and standby blocked.)
- Wi-Fi dropping, USB, lock screen and power-off are as in stock.

## QR code

`HTTP://<ip>:8888` in capitals (alphanumeric mode has no small letters; a browser accepts the scheme in any
case). `qr_make` (`patch/qr.c`) makes version 2, level M; the longest address always fits. It follows ISO/IEC
18004 and is drawn dark on white in every theme (`put_qr`). With no address the pill is hidden.

## The page

`assets/webapp/index.html`: HTML, CSS and JS in one file, no libraries, external requests or fonts. A list view
only (the player's CPU serves every byte). It does browsing by URL hash, download, tar of folders or selections,
new folder, rename, move, delete and upload (files, folders, drag and drop), a hidden-files toggle, theme and
language choice (the mod's 13 languages).

Behaviour that depends on the server:

- Uploads go one file at a time; from 2 GiB in 1 GiB chunks (thttpd's limit). A name clash asks Replace / Skip /
  Keep Both. A cancelled chunked upload leaves its hidden `.part` (the next upload of the name truncates it).
  Empty folders in a dropped tree and dot files are skipped.
- `.m1plus` and everything below it is read-only, also with hidden files shown.

## Build and packaging

`tools/mod_webapp.py` removes the stock web files except `favicon.ico` (each pinned), replaces `index.html` and
installs `patch/webapi.c` as `usr/share/web/cgi-bin/api.cgi` (755); it declares the removed and added paths to
the packer. `tools/buildcache.py` records removed directories so a cached build has the same tree.

`api.cgi` is a static, libc-free MIPS32r2 o32 executable: its own `__start` and syscall stub, NaN 2008 as stock
(the kernel checks the NaN mode), soft float. The same source compiles for the host with `-DWEBAPI_HOST`
(`-DWEBAPI_ROOT` moves the root). Errors map to portable codes (MIPS errno numbers differ). It assumes `struct
statx`, `linux_dirent64` and o32 `struct statfs`; `df` rejects an implausible answer. Files open with
`O_LARGEFILE`. It cannot call a shell: `system`, `popen`, `exec` and libc are not in the binary.

## API contract

`/cgi-bin/api.cgi?op=<op>&...`. Parameters come from the query and, for POSTs other than `upload`, from a
urlencoded body (query first; bounded size, so large selections go in the body). Paths are card paths (`/` is
`/mnt/mmc`); repeated `path` names several items; `hidden=1` includes dot names. Read ops take GET or POST;
`mkdir`, `rename`, `move`, `delete`, `upload` take POST only (405).

**Mutating requests must send `Content-Type: application/octet-stream`** (403 otherwise). A cross-site page
cannot send that type without a CORS preflight, thttpd answers `OPTIONS` with 501, and a `<form>` posts only
form types, so another site cannot trigger a delete (the server has no login).

Errors are `Status:` plus `{"error":"..."}`: 400 bad request/name/path/length; 403 hidden name, read-only,
symlink, root or content type; 404; 405; 409 exists or offset mismatch; 500; 507 card full.

| op | parameters | answer |
|---|---|---|
| `list` | `path` | `{"path","entries":[{"name","dir","size","mtime","items"?}]}`, unsorted; symlinks and special files skipped; `items` capped |
| `df` | | `{"total","free"}` |
| `download` | `path` (file) | the file with `Content-Length` and `Content-Disposition`; no ranges |
| `tar` | `path`... (not `/`), `name`? | GNU tar stream without `Content-Length`; hidden and non-regular files left out. A dry run first refuses too deep, too long or unreadable selections with a JSON error; a read error while streaming ends without the end blocks |
| `mkdir` | `path` (parent), `name` | `{"name"}` |
| `rename` | `path`, `name` | `{"name"}`; case-only change allowed |
| `move` | `path`..., `to`, `conflict=fail\|keep` | `{"moved":[{"from","to"}]}`; `fail` 409s before anything moves; into itself 400 |
| `delete` | `path`... | `{"deleted"}`; recursive, never follows symlinks, all paths checked first |
| `upload` | `path`, `name`, `conflict=fail\|replace\|keep`, `offset`?, `last`? | raw body; `{"name","size"}` |

**Upload:** `Content-Length` required. The body streams into `<folder>/.<name>.part`, is `fsync`ed, then renamed.
Free space is checked up front; a short body or error deletes the `.part`, so a replaced file is untouched until
the rename. Chunked (above 2 GiB - 1): `offset=0` starts, later requests send the stored size (409 if it
differs), the last adds `last=1`; non-final answers are `{"size"}`.

### Path rules

- Paths are walked component by component: `.` / `..` and `%00` are 400; a dot component is 403 without
  `hidden=1`; a symlink anywhere is 403. The root is refused for delete, rename, move and tar.
- Created names: one component, 1..240 bytes, no control characters, `/` or leading dot. exFAT-illegal names
  (`" * : < > ? \ |`, trailing dot or space) are refused before any body is read.
- `/.m1plus` (any case) is read-only even with `hidden=1`; list, download and tar work.
- `rename(2)` replaces silently, so `rename` and `move` check first (one user, no lock). exFAT keeps the old case
  on a case-only rename, so that goes through a temporary `.rename<n>.tmp`.

## thttpd limits the design works around

From static reading of thttpd 2.29 (never executed):

- Only `GET`, `HEAD`, `POST`; hence POST uploads.
- Request line plus headers must fit 5000 bytes.
- A POST body is at most 2^31 - 1 bytes; hence chunked upload.
- Bodies and CGI output are streamed, never buffered; without `Content-Length` a truncated tar shows as a
  missing end block, not an HTTP error. There is no CGI time limit.
- A CGI runs as root in its own folder.
