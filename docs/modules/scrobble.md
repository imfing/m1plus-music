# Scrobbling

**Sources:** `patch/scrobble.c` (log, automatic upload), `patch/scrobup.c` / `.h` (upload worker, accounts),
`patch/scrobpage.c` (Settings pages), `patch/pcjson.c`; `SC_*`, `SU_*`, `SA_*` in `offsets.inc`.

Listens are appended to `/mnt/mmc/.scrobbler.log` in Rockbox's AudioScrobbler 1.1 format, so any uploader on a
computer can send them. The device can also upload them to ListenBrainz and Last.fm, by hand or automatically
when Wi-Fi is connected.

No hook of its own: logging uses the tag-reader hook ([payload](payload.md) hook 4) and the page ticks that watch
the playing track; the automatic upload also runs on the status bar's tick (hook 8, `bp_capacity`). Nothing runs
in the main loop.

## Settings

Settings > Library > **Scrobbling**: the Scrobbling switch (`/mnt/data/m1plus/scrobbling`, `1` = on, default off),
the ListenBrainz and Last.fm account rows, **Auto Upload** (`scrobble-auto`, default off) and **Upload
Scrobbles**, with a note of the last upload ([upload record](#upload-record)). The Scrobbling switch gates only
logging: an existing log still uploads with it off.

The switches are read once, together with [Listening Stats](listens.md)'s (`sc_read`), and each judges a listen on
its own. A switch changed during a play leaves that play out of its record, unless no switch was on for it, when
counting starts at the next look. The poll runs with both off too, for [Queue History](qhist.md). The tag-reader
hook never reads a file (it runs at boot) and does nothing until a poll has read them.

## The log

Header for an empty or missing file: `#AUDIOSCROBBLER/1.1`, `#TZ/UTC`, `#CLIENT/M1+ Music`. Each listen is one
line:

```
artist \t album \t title \t track number \t length (s) \t L \t start (Unix time) \t (MBID, empty) \n
```

- **Tags:** stock's `playsong_id3info` when it belongs to the track, else the song record. No title: the file
  name. Tabs and newlines become spaces; fields are cut on a UTF-8 boundary.
- **Time:** the play's start, pinned at the first look with a set clock, so a pause never moves it; a clock set
  later is back-computed. The system clock is UTC (stock's time zone only sets `TZ` for demo).
- **Write:** one `open(O_APPEND)` + `write` + `fsync` + `close` under `scrobble_lock`, which the upload also holds
  for its reads and rewrite. A short write is not repeated, to avoid a duplicated half line.
- **Not logged:** podcasts, an empty or `Unknown` artist, a track whose length the player never reported. With
  an unset clock, the kill switch, no card or a failed open, the write is retried while the track plays.

## A listen

A track longer than `SC_MIN_S` counts once half its length or `SC_MAX_S` has been **heard**. It is logged at that
moment, so the last track before power-off is not lost, and once per play; a position falling back under
`SC_SLACK_S` starts a new play. A forward step counts only up to the wall time since the last look, so seeks, the
resume jump and pauses add nothing and the polling rate does not matter.

- `scrobble_note` is the poll. It asks the player at most every `SC_POLL_MS`.
- `scrobble_started` runs on every fresh tag parse, including Memory Playback at boot, so it never asks the
  player. The replaced track is then judged.

Limits: a track no timer saw has no length and is not logged; a track last seen playing is extrapolated to its
end, so an unseen pause counts as heard; only the current track's pending line is kept; repeat one of a track no
timer sees is one play.

## The account's file

Both accounts live only in `/mnt/mmc/scrobble.ini`, written by the user on a computer:

```
[LISTENBRAINZ]
TOKEN=0f8fad5b-d9cb-469f-a165-70867728950e
USER=name

[LASTFM]
USER=name
PASSWORD=the account's password
API_KEY=0123456789abcdef0123456789abcdef
API_SECRET=fedcba9876543210fedcba9876543210
```

- **The file is the only way in and out**: no entry or sign-out on the device, because a file on flash could not
  be found or edited by the user. It is plain text, password included: whoever has the card has both.
- **No built-in Last.fm API key**: the user's own.
- The device writes one thing: `[LISTENBRAINZ] USER=` after a valid token check (a display cache).

Reading (`su_ini_scan`): BOM, CR and leading blanks dropped; `;` / `#` lines are comments; names are
case-insensitive; the value is everything after the first `=`, trimmed; the first section and key count. No
quotes or inline comments; UTF-16 reads as Not Set; only whole lines of the first `SU_INI_MAX` are read, so a cut
token is never sent. `su_ini_set` changes only the `USER` value, via temp file and rename.

The RAM copy is re-read when an account page opens, at each upload and job result, and before an automatic
upload, so an edit takes effect without a reboot. The worker thread never opens the file: the UI thread copies
credentials in.

## Upload

`patch/scrobup.c` runs one job at a time (upload or check) on a worker thread through demo's libcurl: HTTPS only,
no redirects, `M1_CA` verification, `SU_CONNECT_S` / `SU_TOTAL_S`. It has no hook or timer. Two owners start jobs,
the Settings UI and the automatic upload; **a caller polls only its own job** (`scrobup_owner()`), or a result is
lost or toasted for a job the user never started. USB mode and Wi-Fi are the caller's to check. The API is in
`patch/scrobup.h`.

### Upload run

1. The log is read in windows under the lock; comments, bad lines and times before `SU_TIME_MIN` are skipped
   (ListenBrainz refuses a whole request for one such line). A last line without a newline waits.
2. Batches go with no lock held. **200**: taken. **400 on a batch**: each listen is re-sent alone, and one
   answered 400 alone is refused for good, so a bad listen never blocks the rest. **Anything else**: stop;
   unanswered listens stay.
3. Retire once, under the lock (`su_retire`): answered bytes move to `.scrobbler.log.sent` (some service took
   them) or `.scrobbler.log.rejected` (all refused; the user can re-add them). Order: new log as `.tmp`,
   archives, rename, so a full card fails before anything is archived. The retired bytes are re-read and hashed
   first; if the log changed, nothing is retired. Listens appended during the upload stay.

The UI thread can wait on `scrobble_lock` for one window's read or the rewrite.

### Upload record

Every upload that sent at least one request appends one line to `/mnt/mmc/.m1plus/scrobble-uploads` from the
worker; a failed write changes nothing:

```
2026-11-16T14:32:05Z auto ok listenbrainz=12 lastfm=12 rejected=0
```

UTC (zeros while the clock is unset), `manual` / `auto`, `ok` / `fail` / `auth` / `disk`, the listens each service
took, then those refused for good. The file is trimmed to its newest half past `SU_UP_MAX`.

### Two services, one log

Each batch goes to ListenBrainz, then Last.fm; a listen leaves the log once every participating service has
taken or refused it.

- A temporary failure on either stops the upload; the next re-sends those listens to both, relying on the
  services to drop duplicates.
- **A refused account is left out** so it never holds the log back. The refusal is RAM only and follows the file:
  new credentials, a valid check, a successful upload or a reboot clear it. When every service is refused, a
  manual upload asks them all again.

### Requests

**ListenBrainz:** `POST https://api.listenbrainz.org/1/submit-listens` (`listen_type: import`), header
`Authorization: Token ...`. Invalid UTF-8 is sent as U+FFFD so one bad tag cannot fail a batch. Check:
`GET /1/validate-token`. The returned name is untrusted and filtered (`su_name`); it is written back only if the
file's token is still the one checked.

**Last.fm:** `POST https://ws.audioscrobbler.com/2.0/`, form-encoded; `api_sig` is MD5 of the parameters sorted by
name bytes, plus the secret (libcrypto, imported by demo).

- `auth.getMobileSession`'s key is kept in RAM only, asked again each boot; error 9 drops it and retries once.
- An invalid UTF-8 tag byte goes as U+FFFD into both body and signature, or the signature would be wrong.
- `track.scrobble`: an `ignoredMessage` other than 0 is refused for good, except 5 (daily limit), a failure. An
  answer that does not cover every listen confirms nothing.
- Errors 4, 10, 13 and 26 refuse the account; every other error is a plain failure.

## Automatic upload

A connection is used as soon as it is seen: Wi-Fi may drop when the screen goes dark. It has two clocks, the poll
and `scrobble_auto_tick` on the status bar (any page, and at every wake; not with the kill switch). With Auto
Upload off a tick costs one compare. The log earlier boots left is looked at once a boot (`sa_old`).

While something waits (`sa_tick`, at most every `SA_EVAL`): not within `SA_RETRY` of a failure or `SA_ACCOUNT` of
finding no usable account; Wi-Fi connected (never switched on); USB mode off; no job running; only then is
`scrobble.ini` read.

Results are silent. An upload that sends nothing and gets a refusal stops automatic uploads until reboot, so a
service that takes nothing cannot drain the log into `.rejected`. It starts no token check, so it adds no `USER`
line. Nothing keeps the device or Wi-Fi awake for it.

## Settings pages

`patch/scrobpage.c` (`lb_*`, `lf_*`). The pages show accounts and change nothing; the token and password are never
shown. Opening one checks an unchecked token or new credentials when Wi-Fi is up and no job runs. Upload
Scrobbles refuses with a toast while a job runs, in USB mode, without a card, account or Wi-Fi; otherwise it ends
in one result toast. A page timer runs only while a job is in flight, and keeps the device awake during the
user's own upload.

## Limits

- 429 and 5xx are plain failures: no back-off, `Retry-After` is not read.
- A batch answered 400 costs one request per listen.
- Listens sent while a service stood refused are never sent to it later.
- Last.fm error 6 is a plain failure: a line that always triggers it holds the log back until removed.
- A wrong Last.fm key or secret marks the whole account refused. A password with a leading or trailing blank
  cannot be written in the file.
- A `scrobble.ini` over 4 KB never gets the name saved.
- The log rewrite replaces another writer's header (Rockbox's `#CLIENT/`) with ours.
- A 400 that every request gets (a service API change) empties the log into `.rejected`; nothing re-sends it.
- A failed archive write can leave duplicate lines in `.sent` / `.rejected`.
- An upload running when the card goes to a computer over USB still reads and may rewrite the log.
