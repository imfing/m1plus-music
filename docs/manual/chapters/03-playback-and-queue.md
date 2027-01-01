# Now Playing & Queue

The moment you tap a song, Now Playing puts cover art, lyrics, technical file details, volume and your Up Next queue a swipe or tap away.

## Now Playing at a glance

Open **Now Playing** by tapping the mini player's cover on Home, or tapping the waveform Now Playing button in any page's top-right bar. The background softly tints to match the album cover.

<!-- callouts: now-playing | Tap top bar to go back @ 176,18 | Swipe for lyrics & details -> #lyrics-track-details-and-cover-lookup @ 300,180 | Favourite & more options -> #track-album-and-playlist-action-menus @ 300,350 | Progress bar (drag to scrub) @ 22,388 | Shuffle -> #playback-transitions-continue-playing-and-sleep-timer @ 32,462,b | Previous @ 95,466,b | Play / Pause @ 160,466,b | Next @ 225,466,b | Queue -> #queue @ 288,462,b -->

- **Transport & Cover Shrink:** Tap the centre button to pause or resume, and the side buttons to skip tracks. By default the artwork shrinks gently while paused and springs back on resume (**Settings → Now Playing → Cover Shrink**).
- **Precision scrubbing:** Drag along the progress bar to seek; the bar thickens under your finger and the timestamps update live so you know exactly where you will land.
- **Quick return:** Tap the bar at the top of Now Playing, or pull the page down, to return to the previous page (a one-time tip points out the bar on first use).
- **Center Info:** Between the elapsed and remaining times, show **Off** (default: the page dots), **Track Position** (such as `5/10`, hidden for single-track queues) or **Audio Quality** (such as `FLAC 16/44.1` or `MP3 320 kbps`, with Hi-Res and DSD highlighted in gold). Configure this in **Settings → Now Playing → Center Info**; page dots still appear briefly after each swipe.
- **Status Bar:** Off by default, so the page has the whole screen. Turn on **Settings → Now Playing → Status Bar** to keep the time and battery at the top.
- **More options (`…`):** The menu has two pages. The first holds **Go to Album**, **Go to Artist** (the server's own for Subsonic and Tidal songs), **Add to Playlist**, **Go to Track Radio** (Tidal songs), **Display Mode** (see [Display Modes & Pod](06-display-modes-and-pod.md)) and **Sleep Timer**. Swipe left for **Playback Speed**, **AB Repeat**, **Cover & Lyrics**, **Get Info** and **Delete**.
- **Speed and AB Repeat:** **Playback Speed** steps through 1× to 2× (not for DSD or above 48 kHz). For **AB Repeat**, tap to mark A, tap again to mark B and start looping, tap a third time to clear; the loop runs on if you leave Now Playing or the screen goes off.
- **Subsonic streams** go to the server's playlists with **Add to Playlist**, cannot be deleted, and do not count towards local Recently Played or Most Played. Tidal songs do not count towards them either.

## Lyrics, track details and cover lookup

Swipe left across the album cover to open **Lyrics** (or episode/book notes for podcasts and audiobooks), and swipe left again to open **Track Details**.

<!-- shots: lyrics, np-details, cover-lookup:Cover & Lyrics Lookup | From left: Synchronized lyrics, scrollable Track Details, and online Cover & Lyrics lookup. -->

- **Synced & plain lyrics:** Lyrics come from a `.lrc` file beside the track or, when there is none, from the lyrics saved in the track's own tags (MP3, FLAC and M4A files); a `.lrc` file always wins. Tidal songs show Tidal's lyrics. Files that time each word (Enhanced LRC) light up word by word. Timed lyrics scroll automatically in time with the music, highlighting the active line; tap a line to play from it. Lyrics without timestamps (a plain-text `.lrc` or untimed tag lyrics) display from the top as a scrollable page. Tap the expand button at the bottom right of the lyrics view for full-screen lyrics; tap anywhere to return.
- **Find Lyrics:** When a song has no lyrics and Wi-Fi is connected, an underlined **Find Lyrics** appears under "No lyrics". Tap it to open **Cover & Lyrics** on its Lyrics tab. **Save Lyrics** takes you back to the lyrics.
- **Lyrics Text Size:** Choose **Small**, **Medium** or **Large** (default) under **Settings → Now Playing → Lyrics Text Size**.
- **Track Details:** Displays format, sample rate, bit depth, bitrate, duration, file size and full path on the card. Drag to scroll; the page resets to the top the next time you open it.
- **Get Info:** In any song's **…** menu. For a song on the card, tap **Details** (album artist, composer, genre, year, track number, comments and the other tags in the file), **Lyrics** or **File** (format, sample rate, bit depth, channels, bitrate, duration, size, dates and location). Only what the song has is shown: a streamed song, a podcast or a track of a CUE sheet has one page without these tabs.
- **Online Cover & Lyrics lookup:** With Wi-Fi connected, open **Now Playing → …**, swipe to the second page and tap **Cover & Lyrics** to search for album artwork (iTunes, [Deezer](https://www.deezer.com), [NetEase Cloud Music](https://music.163.com) and [Kugou](https://www.kugou.com)) and synchronized or plain lyrics ([LRCLIB](https://lrclib.net), or NetEase Cloud Music and Kugou when it has none that fit). Tap a cover to apply it everywhere for that album; tap **Save Lyrics** (or **Replace Lyrics**) to write `<song>.lrc` next to the audio file and show it immediately. (Not offered for podcasts or audiobooks.)

## Volume and output controls

M1+ Music gives you both a dedicated **Volume** page and a non-intrusive hardware-key bar:

<!-- shots: volume-page:Volume Page & Shortcuts | Tap the status bar from any screen to open Volume with Max Volume, Equalizer and Volume & Sound shortcuts. -->

- **Volume page:** Tap the status bar at the top of any page to open **Volume**. Use **−** and **+**, drag the slider, or press the hardware volume keys. A small mark on the slider (and on the key bar) shows your **Max Volume** limit. Shortcuts underneath jump straight to **Max Volume**, **Equalizer** and **Volume & Sound**. If you trigger it accidentally, turn off **Tap for Volume** in **Settings → Buttons & Power**.
- **Volume HUD bar:** Pressing the hardware volume keys changes the volume immediately and shows a slim capsule with a speaker glyph and the volume number over the navbar row just below the status bar for about 1.5 seconds—never pausing or freezing the page below. Over a menu or dialog, the keys show the usual strip instead.
- **Bluetooth:** The keys and slider can set the headset's own volume: see [Sync Volume](10-connectivity-display-power.md#bluetooth).

## Queue

Tap the **Queue** button at the bottom right of Now Playing to open the Queue page: **Up Next** below the playing track (what plays next, even with Shuffle on) and **History** above it (what you already heard).

<!-- shots: queue, queue-history:History (pull down) | From left: Up Next below the playing track, and History revealed by pulling the page down. -->

- **Queue a song, album, playlist or folder:** Open **…** (or touch and hold an item) and choose **Play Next** (plays right after the current song) or **Play After** (appends to the end of the queue). Play Next and Play After are hidden while a folder, stream or Internet Radio is playing. To queue in one move, swipe a song right (**Play Next**).
- **Close the queue** by tapping the bar at the top, or the playing song's cover or title. In **Up Next**, you can also pull down on the **Queue** line. When **History** is visible, pulling that line scrolls through earlier songs.
- **Edit Up Next:** Drag the handle on the right of any upcoming row to reorder it, swipe a row left to remove it from the queue (this never deletes the file) or right to play it next. Touch and hold a row for more actions (**Go to Album**, **Go to Artist**, **Add to Playlist**, **Favorite**, **Play Next**, **Play After** or **Remove from Queue**). Tap **Clear** to remove all songs after the current track; playback then stops after it, even with **Continue Playing** on. An **Undo** banner brings removed or cleared songs back for four seconds; it says **Queue changed** if the queue or playing song has changed since.
- **After a restart:** With **Auto-Resume** or **Car Mode** on, the player restores queues of up to 4,096 songs on the card, including Up Next, the Shuffle order and lists from Split Artists or Split Genres. It skips deleted files and leaves out streams and radio. Longer split-artist or split-genre lists continue in library order. While M1+ Music is disabled with `m1plus-off`, the saved queue and position are left untouched.
- **History:** For local music queues (albums, playlists, Songs, Daily Mix), pull the Queue page down above the playing track to reveal **History**—the songs you already heard, newest closest to the playing track. Tap any history track to play it now (Up Next continues after it), touch and hold one to queue it or open its album or artist without interrupting, or tap **Clear** on the History header to empty it (with **Undo**). The playing song is not in it. (Podcasts, audiobooks and server streams are not kept in History.)
- **Podcasts and audiobooks:** The queue can be cleared and edited here too; playback stops at the end unless **Repeat All** is on (see [Podcasts & Audiobooks](08-podcasts-and-audiobooks.md)).
- **Playing a folder:** Pulling the page down shows the folder's earlier tracks instead of History, and your position (such as `5 of 17`) appears next to **Queue**. Tap an earlier track to play it. Row actions and Clear are unavailable during folder playback (from Folders, or an episode or book resumed after a restart) or DLNA.
- **Missing files:** If a queued song's file is no longer on the card, the player briefly shows **"File not found"** and skips to the next song. Playback stops only if the same track fails twice in a row (Repeat Track), every track in a short queue fails, or 20 tracks fail in a row. When you start a queue, **Play** begins at the first song whose file is present and **Shuffle** picks another song; a missing song you tap yourself is not replaced.

## Playback transitions, Continue Playing and Sleep Timer

Configure how tracks transition and how playback behaves in **Settings → Playback → Playback Settings**:

| Setting | What it does |
|---|---|
| **Play Mode** | Cycle **List Play**, **Repeat Track**, **Shuffle** or **Repeat All**. The Queue page has separate Shuffle and Repeat buttons. With both Shuffle and Repeat Track on, the song repeats and the mode shows as Repeat Track. |
| **Continue Playing** | Turn on **Next Albums** to continue seamlessly into the next album in the current sort order after an album started from Albums, Artists or Cover Flow (inactive during Repeat, Shuffle, Songs or Search; a brief gap separates albums). |
| **Gapless** | Plays consecutive tracks without silence between them. |
| **Crossfade** | Overlaps the end of one track with the start of the next (1–12 s, default 5 s). **Keep Albums Gapless** (on by default) keeps same-album tracks gapless while crossfading album changes, playlists and shuffle. Not applied to DSD, CUE, podcasts or audiobooks. When consecutive tracks differ in sample rate, the output holds its rate and resamples seamlessly; Track Details displays both rates (e.g. `44.1 → 96 kHz`); pausing or skipping returns to the track's own rate. |
| **Folder Skip** | A switch: when the current folder finishes, playback moves on to the next one. |
| **Auto-Resume** | Choose **Off**, **Track** to restart the current song, or **Location** to resume at the saved playback time. **Car Mode** always uses the saved time. |
| **Volume & Sound**, **Output** | See [Sound and output settings](07-equalizer-and-audio.md#sound-and-output-settings). |

When you start music from a list, album or folder, including on Subsonic, you can choose how to play it.

- **Tap a song** to start there and keep your play mode. With song shuffle on, the remaining songs play in random order. With album shuffle on, the rest of that album plays in track order, then the other albums play in random order.
- **Play** turns off Shuffle and starts at the beginning in order. **Shuffle** starts with a random song and shuffles the songs. Both buttons turn off Repeat Track and keep Repeat All if it is on.

To shuffle **Songs**, **Albums** or **Folders** across the library, open **Extras → Shuffle**.

For a sleep timer, open **Now Playing → … → Sleep Timer** (or the Control Center tile) and choose **Off** or 15 minutes to 2 hours. The player then shuts down; **Time Left** shows what remains. It is the same timer as **All System Settings → Power**.

## Track, album and playlist action menus

| Action | Where to find it |
|---|---|
| **Go to Album / Go to Artist / Add to Playlist / Favorite / Play Next / Play After / Pin Song / Get Info** | Tap **…** or touch and hold any song row on an album or Songs list; swipe the menu left for **Pin Song** and **Get Info**. For the two quickest, swipe the row right (**Play Next**) or left (**Favorite**). A favourite offers **Undo Favorite** instead; **Get Info** shows everything known about the song, see [Get Info](#lyrics-track-details-and-cover-lookup). In a playlist, **Remove from Playlist** is last on the second page, in red. |
| **Play / Shuffle / Pin Album / Add to Playlist / Play Next / Play After** | Touch and hold an album on Albums, Recently Added, Recently Played or Home pins (on the album page itself, **…** offers the same options plus **Select**). |
| **Play / Shuffle / Pin Playlist / Add to Playlist / Play Next / Play After** | Touch and hold a playlist on Playlists or Home pins (on the playlist page itself, **…** offers **Edit**, **Clean Up**, **Pin Playlist**, **Add to Playlist**, **Play Next** and **Play After**). |
| **Search result actions** | Touch and hold any song, album, playlist or artist in Library Search. |
