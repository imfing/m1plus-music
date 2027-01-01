# Streaming & Online Services

Stream internet radio stations, connect to your self-hosted Subsonic music server, stream and download from Tidal, and log listening history to ListenBrainz and Last.fm.

## Internet Radio

Open **Extras → Radio** over Wi-Fi (or add Radio to Home via **Settings → Home Screen → Main Menu**). Bluetooth audio output is supported.

<!-- shots: radio, radio-np | From left: My Stations list, and Radio Now Playing with live station metadata. -->

1. Choose **My Stations**, **Recently Played** or **Radio Browser** (browse top stations, countries and genres, or search [radio-browser.info](https://www.radio-browser.info) by name).
2. Tap a station to play. When a station sends ICY metadata as `Artist - Title`, Radio Now Playing, the mini player and the lock screen display it cleanly as a song title over the artist; otherwise they show the station's name and stream line. Previous and next move along the list; starting local music stops the radio.
3. Tap **…** on Radio Now Playing to add or remove the station in **My Stations**.

### Manage My Stations

Open **My Stations → …** to organize your saved stations (stored in `Radio/favourites.m3u`):

- **Edit:** Press and drag the **three-bar handle** on the right of a station to reorder it immediately (the list scrolls near the edges), or tick stations and tap the trash can to remove them. Tap the top-left checkmark when done. (In grid view, Edit temporarily switches to a list and restores the grid on Done.)
- **Add by URL:** Enter a stream URL (`http://` or `https://`) and station name.
- **Import from Card:** Copy `.m3u`, `.m3u8` or `.pls` files into `Radio/` on the card, then choose **Import from Card** to merge new stations without modifying your source files.
- **Grid / List:** Switch views. **Recently Played** has the same, plus **Clear History** (asks first). You can also touch and hold any station to **Remove from My Stations**.

## Subsonic (Navidrome, Gonic, Airsonic)

Open **Extras → Subsonic** to browse, stream and cache music from any Subsonic-compatible server, such as [Navidrome](https://www.navidrome.org), [Gonic](https://github.com/sentriz/gonic) or [Airsonic-Advanced](https://github.com/airsonic-advanced/airsonic-advanced).

<!-- shots: subsonic-root, subsonic-folders, subsonic-signin | From left: Subsonic library hub, server folder browser, and Add Server sign-in card. -->

### Connect a server

1. Connect to Wi-Fi and open **Extras → Subsonic → Add Server**.
2. Enter your server address (`http://` or `https://`, ports and subpaths supported), username and password, then tap **Sign In**.
3. Browse right away while the library, covers and artist photos sync in the background.

> **Note:** Self-signed or untrusted HTTPS certificates are not supported. Use trusted HTTPS whenever possible (plain HTTP only on a trusted home network), and use a dedicated server account: the card stores a sign-in token, not the password, in `.m1plus/subsonic.conf`, and anyone with it can access the server. Leave the password field blank when editing the address or username to keep the existing token.

### Browse, stream and download offline

- The Subsonic page opens **Albums**, **Artists**, **Songs**, **Playlists**, **Genres**, **Folders** (the server's own directory tree), **Favorites** (two-way synced with server stars) and **Downloads**. Below are shelves of albums: **Recently Added**, **Recently Played** and **Most Played**. Tap the magnifier to search.
- **Songs:** Use **…** to sort by **Recently Added**, **Title**, **Artist** or **Album** (saved across opens) or pull down to filter the list.
- **Artists:** An artist's page shows their photo, **Play** (their top tracks in order) and **Info** (the biography), then the first five **Top Tracks** and **Albums**, newest first. Tap a heading with an arrow for the whole list; **…** has **Go to Artist Radio** and **Favorite**. What appears depends on what your server knows: without top tracks there is no **Play**.
- **Folders** starts with an A–Z index (or your music folders, if there are several). A level with songs offers **Play** and **Shuffle**.
- A song's **…** menu has two pages. The first has **Go to Album**, **Go to Artist**, **Add to Playlist**, **Favorite**, **Play Next** and **Play After**; swipe left for **Download** and **Get Info**. An album's **…** has **Go to Artist**, **Favorite**, **Play Next**, **Play After** and **Download**. A line under the title shows a running sync, **Not Connected** or the songs downloading; **Sync Now** in Server Settings shows when the library was last synced.
- **Autoplay** adds similar songs when the last song of the queue starts. It is off by default; turn it on in **… → Server Settings**.
- The next song is loaded while one plays, so **Gapless** and **Crossfade** work and a short loss of Wi-Fi does not stop the music. Songs you have heard stay on the card and play from it next time, also offline. Choose how much room they take with **Audio Cache Size** in **Server Settings** (512 MB to 16 GB, 1 GB at first), or empty it with **Clear Audio Cache**.
- Lyrics come from the server when it has them, and are saved as an `.lrc` file beside a downloaded song.
- Streams play the original file with no transcoding. Tapping a DSD track asks **Download to Play?**.
- Songs played for half their length or four minutes are reported back to the server (updating play counts and server-side scrobblers while Wi-Fi is connected).
- **Favorites and playlists:** Star albums and artists from **…** on their pages. In **Playlists**, tap **+** to create one, or long-press your own to **Rename** or delete it. Use **… → Add to Playlist** on a song (or in Now Playing), and **Remove from Playlist** inside your own playlists. Playlists shared by other users are read only.
- **Download for offline listening:** Choose **… → Download** on an album, a playlist or a song. Files save to `Subsonic/<artist>/<album>/` and also appear in your local library. Open **Downloads** to view finished tracks and the **Downloading** queue (one at a time; open Subsonic on Wi-Fi to resume after a restart), and use **…** to switch between **Songs** and **Albums** views, choose the order or filter the list. Long-press a downloaded album for **Remove Download** to remove all its downloaded tracks after a question. Songs not downloaded are dimmed when offline.
- A song's **…** menu offers **Cancel Download** or **Remove Download** (asks first); **Clear** beside **Downloading** cancels the queue but keeps finished files.
- Open the main Subsonic page's **…** menu for **Sync Now** and **Server Settings** (account, Autoplay, audio cache or **Sign Out**—signing out clears the cache while keeping finished downloads). **Downloads** lists the songs of the server and user you are signed in with; another account's files stay on the card, and are listed again when you go back to it.

> **Limits:** Subsonic lists hold up to 10,000 songs; playlists and favourites hold up to 3,000 songs; a single play queue holds up to 500 songs (from the tapped song in a longer list).

## Listening Stats and Scrobbling

### Listening Stats

By default, M1+ Music records every local song you listen to (half its length or four minutes heard, plus actual listening time) in `.m1plus/listens` on the card. Podcasts, audiobooks, radio, Subsonic and Tidal songs are excluded. Toggle this in **Settings → Library → Listening Stats** (turning it off stops recording but keeps the history, which can still be viewed).

To see your stats, tap the **Last 7 Days** card on Home or open **Settings → Library → View Stats**. The page opens on the current week:

<!-- shots: stats-week, stats-top | From left: the Listening Stats page (Week) and its Most Played page. -->

- **Week or Month:** Choose at the top, and step to an earlier period with the arrows beside its name.
- **Totals:** How long you listened, the number of plays, songs and artists, and how much more or less than the period before.
- **Daily chart:** One bar a day; the most heard day takes your accent colour. On a week, touch and hold a day's bar (or slide along the bars) to see that day's date and time heard; let go to see the daily average again.
- **Most Played:** Your top song (by plays), artist and album (by time heard). Tap one for the 25 most played songs, artists or albums of that week or month. Tap a song to play the list from it, or an artist or album to open it in the library ("Not in Library" appears when it is gone).

### Scrobbling (ListenBrainz & Last.fm)

Send your plays to [ListenBrainz](https://listenbrainz.org) or [Last.fm](https://www.last.fm). Enable **Settings → Library → Scrobbling → Scrobbling** (off by default) to log local songs longer than 30 seconds to `.scrobbler.log` at the card root once half the song or four minutes have been heard. Seeks and pauses do not count. Podcasts, Subsonic and Tidal songs, and songs with an empty or Unknown artist are not logged, and songs played entirely on stock Shanling screens may be missed. You can also upload the log from a computer.

1. On a computer, create `scrobble.ini` at the card root (UTF-8, under 4 KB, one unquoted value per line; `;` or `#` comments) with the section(s) you use. The ListenBrainz token is on your [ListenBrainz settings](https://listenbrainz.org/settings/) page; a Last.fm key and secret come from [Last.fm API accounts](https://www.last.fm/api/account/create).

```ini
[LISTENBRAINZ]
TOKEN=your-listenbrainz-user-token

[LASTFM]
USER=your-username
PASSWORD=your-password
API_KEY=your-lastfm-api-key
API_SECRET=your-lastfm-api-secret
```

> **Note:** From 1 December 2026, creating a new Last.fm API key requires a **Last.fm Pro** subscription. Keys created before then keep scrobbling, and a key created with Pro keeps scrobbling after the subscription ends. ListenBrainz needs only a free account.

2. Reinsert the card and open **Settings → Library → Scrobbling** with Wi-Fi connected to verify your account status (no restart needed). **Not Set** means no complete account was found; **Invalid Token** or **Sign-in Failed** means the service refused it.
3. Tap **Upload Scrobbles** to send manually (also works with Scrobbling off; not while a computer is using the card over USB), or enable **Auto Upload** (off by default) to send waiting listens in the background within about 10 seconds of Wi-Fi connecting, whether music is playing or not. It never turns Wi-Fi on. Listens logged offline go up the next time Wi-Fi connects with the screen on. A failed upload retries after five minutes; a refused account waits until you correct the file.

Sent listens archive to `.scrobbler.log.sent` and permanently rejected entries to `.scrobbler.log.rejected`. The note under **Upload Scrobbles** shows the last upload, and recent summaries are recorded in `.m1plus/scrobble-uploads`.

`scrobble.ini` holds your token and password in plain text: anyone with the card can read them. To sign out, delete that service's section or the file.

<!-- shots: scrobble-settings:Scrobbling Accounts & Upload | Check ListenBrainz / Last.fm account status, upload manually or enable Auto Upload. -->

## Tidal

Open **Tidal** from the menu over Wi-Fi. You need a Tidal subscription. Tracks can be streamed, cached automatically as you listen, or downloaded to the card for offline playback.

<!-- shots: tidal-for-you:For You, tidal-discover:Discover, tidal-collection:Collection | From left: the three views of Tidal's home: For You, Discover and Collection. -->

1. Tap **Sign In** and scan the QR code with your phone, or open the address shown in a browser.
2. Confirm there. The player signs in by itself and loads your collection. If the code has expired, tap **Try Again** for a new one.

- **Home:** The icons in the bar at the bottom (a note, a compass and a bookshelf) switch between **For You**, **Discover** and **Collection**. The bar slides away as you scroll down and comes back when you scroll up a little; tap the icon of the view you are in to go back to the top. The view's name is in the bar at the top; pull down to see it as a large title. Tidal opens on **For You**, or on **Collection** when there is no Wi-Fi.
- **For You:** Tidal's own recommendations for you: shortcuts at the top, then rows such as recently played music, your mixes and albums like the ones you listen to. Swipe a row sideways, tap a cover to open it, or tap a heading with an arrow for the whole list.
- **Collection:** **Playlists**, **Albums**, **Tracks**, **Artists** and **Downloads**, followed by **Recent Activity** (played albums, playlists, mixes and artists, or **Recently Added** albums before you have play history). Pull down inside **Playlists**, **Albums**, **Tracks** or **Artists** (or choose **Search** in **…**) to filter your saved collection locally, even offline.
- **Discover:** The buttons at the top open **Genres** (sorted A–Z), **Moods**, **Decades**, **New**, **Top**, **Rising** and **Hi-Res**. Below them are **New Albums**, **Top Tracks**, the playlists and albums picked by Tidal's editors, **Top Albums** and **Rising Albums**, a few of each. Tap a heading with an arrow for the whole list.
- **Tracks:** Use **…** to sort by **Recently Added**, **Title**, **Artist** or **Album** (saved across opens) or pull down to filter the list.
- **Downloads & offline listening:** Choose **… → Download** on an album, a playlist or a track. Downloaded tracks are saved on the card together with their cover art and lyrics, and never evicted by the audio cache. Open **Downloads** to browse offline, and use **…** to show them as **Tracks** or **Albums**, to choose the order and to search the downloaded tracks (or pull the list down). Long-press an album for the same menu as its page's **…**: **Remove Download**, in red at the end, removes the whole album after a question. While tracks are being downloaded, a **Downloading** row stands at the top. Tap it to see the queue and its progress; tap a track there and choose **Cancel Download**, or tap **Clear** for all of them. Tracks not cached or downloaded are dimmed when offline, and **Play** and **Shuffle** then use only the tracks on the card. A download pauses while you browse or start a song, then goes on where it was; downloads still waiting when the player is turned off go on the next time you open Tidal on Wi-Fi. Manage or clear **Audio Cache** and **Downloads** in **… → Settings**.
- **Playlists & collection:** Choose **Add to Collection** or **Remove from Collection** in the **…** menu of a track, album, artist or playlist, or swipe a track left. In **Playlists**, tap **+** to create a playlist or long-press one of your own playlists to **Rename** or delete it (you can also **Rename** from **…** inside your own playlist). On any track, use **… → Add to Playlist** to add it to an existing or new playlist, or **Remove from Playlist** (on the menu's second page: swipe left) inside your own playlists. To keep a whole radio or mix, open it and use **… → Add to Playlist** at the top: its songs go to one of your Tidal playlists, or to a new one, and those already there are skipped. A radio shows up to 50 songs, and those are the ones added. If a radio or mix did not load completely, it is loaded again first: try once more when its songs are there.
- **Artists:** An artist's page shows their photo, **Play** (their top tracks in order) and **Info** (the biography), then the first five **Top Tracks**, **Albums** and **Singles & EPs** each. Swipe a row of covers sideways, or tap a heading with an arrow for the whole list.
- **A track's … menu** has two pages. The first has **Go to Album**, **Go to Artist**, **Add to Playlist**, **Add to Collection**, **Play Next** and **Play After**; swipe left for **Go to Track Radio**, **Download** and **Get Info**, or **Remove Download** in red at the end. An album's **…** has **Go to Artist**, **Add to Collection**, **Play Next**, **Play After**, **Download** and **Album Info**.
- **Radio, info & credits:** Open **Go to Track Radio** / **Go to Artist Radio** (playlist-style view showing the source track or artist), **Similar Artists** and **Album Info** from **…**. **Get Info** on a Tidal track shows its year, track number, audio specs and **Credits**, and its lyrics once they are loaded; Hi-Res albums show **MAX** in the header.
- **Lyrics & Search:** Tidal's lyrics appear in Now Playing, scrolling with the music when timed (and work offline for downloaded tracks). Tap the magnifier to search tracks, albums, artists and playlists, with recent searches saved on the card.
- **Refresh:** The collection updates when you open Tidal and persists on the card for offline browsing. Use **… → Refresh** after a change on another device; it also reloads **For You**, **Discover**, playlists and mixes when you open them next.
- **Settings & Quality:** Open **… → Settings**. **Playback** has **Autoplay**, **Streaming Quality** (**Hi-Res**, **Lossless**, **High** or **Low**), **Audio Cache Size** (512 MB to 16 GB; the oldest cached songs make room for new ones) and **Clear Audio Cache**; **Downloads** has its own **Download Quality** (**Same as Streaming**, or another level) and **Clear Downloads**. **Refresh Session** and **Sign Out** are at the bottom. Prefetched next tracks, replays and downloads save full 24-bit Hi-Res FLAC when available; uncached live starts fall back to Lossless if only DASH is offered.
- **Autoplay:** When the last song of a Tidal queue starts, similar songs are added after it, so the music goes on. You can see them in **Up Next**; **Clear** there ends the music after the current song. It needs Wi-Fi and does nothing while Repeat is on. It is on by default; turn it off in **… → Settings → Playback**.
- **Gapless & Crossfade:** Work between Tidal tracks that are on the card (downloaded, or cached before the current one ends). A play queue holds up to 500 tracks; **Shuffle** on a longer list picks them from the whole list.
