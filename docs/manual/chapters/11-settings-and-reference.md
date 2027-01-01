# Settings Reference & Troubleshooting

Find any setting quickly, configure General options, review every special file and folder on your microSD card, and troubleshoot common issues.

## Quick settings finder

Open **Extras → Settings**, then follow the path below. Grey text on the right side of each row shows the current value. **All System Settings** at the bottom opens Shanling's full stock settings list (including Firmware Update, Regulatory, Format Storage and Factory Reset).

<!-- callouts: settings | Back to previous page @ 10,54 | Jump to Now Playing -> 03-playback-and-queue.md @ 310,54 | Wi-Fi -> 10-connectivity-display-power.md#wi-fi @ 20,114 | Bluetooth -> 10-connectivity-display-power.md#bluetooth @ 302,166 | Network Services -> 10-connectivity-display-power.md#airplay-dlna-and-synclink @ 20,218 | Home Screen -> 02-home-and-control-center.md#customize-home-and-extras @ 302,290 | Library -> 04-browse-your-music.md @ 20,342 | Now Playing -> 03-playback-and-queue.md @ 302,394 | Playback & EQ -> 07-equalizer-and-audio.md @ 12,438 -->

| To change… | Open Settings → |
|---|---|
| Wi-Fi or Bluetooth | **Wi-Fi** or **Bluetooth** |
| AirPlay, DLNA, SyncLink or Wi-Fi Transfer | **Network Services** |
| Main menu, Extras, Daily Mix, Recent Albums or the Listening Stats card | **Home Screen** (**Main Menu**, **Sections**, **Extras**) |
| Pull-down tiles and labels | **Appearance → Control Center** |
| Library scan, covers, artist photos, Split Artists/Genres, Use Sort Tags, Index Rail, Cover Flow | **Library** |
| Listening Stats (recording, View Stats), Podcast discovery, Auto-Delete Played or Scrobbling | **Library → Listening Stats / Podcasts / Scrobbling** |
| Display modes, Idle Display, Lyrics size, Cover Shrink, Status Bar or Center Info | **Now Playing** |
| Bass, Treble, Equalizer or AutoEq presets | **Playback → EQ** |
| Play Mode, Crossfade, Gapless, Continue Playing, Volume & Sound or Output | **Playback → Playback Settings** |
| Brightness, timeout, Lock Screen, Rotation or LED Light | **Display** |
| Button Lock, Tap to Wake, Swap Prev / Next, Hold to Seek, Swipe Up for Home, Auto-Shutdown or Car Mode | **Buttons & Power** |
| Light or dark Background, Accent colour, Tinted or Control Center | **Appearance** |
| Battery Percentage, Charge Limit or Battery History | **Battery** |
| About, Software Update, Storage, Date & Time, Keyboards or Language | **General** |
| Startup screen, screenshots, caches, card script or reset | [**Developer**](#developer-settings) |

## Status bar indicators

The status bar at the top of every screen shows the time, volume, active audio indicators and battery level. Tap it to open **Volume**.

| Indicator | What it means |
|---|---|
| **EQ** | The Equalizer is active for the current output (shown next to the volume). |
| **LO** | Line Out is enabled (shown in amber). |
| **Moon icon** | A Sleep Timer is running (shown when the status bar has room). |
| **Sync icon** | Home is preparing album covers, track lengths and artist photos in the background (shown on every page while it runs; see [The first visit to Home](01-getting-started.md#the-first-visit-to-home)). |
| **Battery %** | Exact battery charge inside the battery icon, when enabled in **Settings → Battery**. |

## General settings

Open **Settings → General**:

- **About:** Displays M1+ Music version, stock firmware version, device, network and storage details.
- **Software Update:** See [Update M1+ Music](01-getting-started.md#update-m1-music).
- **Storage:** Free space on the card and what uses it. See [Storage and files](#storage-and-files).
- **Date & Time:** Enable **Set Automatically** to sync over Wi-Fi, choose your **Time Zone**, set Date/Time manually when automatic sync is off, and toggle **24-Hour Time**.
- **Keyboards:** See [the on-screen keyboard](04-browse-your-music.md#search-and-the-on-screen-keyboard).
- **Language:** Lists all **13 supported languages** in their native scripts; selecting one switches the interface and returns to Home.

## Storage and files

Open **Settings → General → Storage** to see how much of the microSD card is used by **Music**, **Podcasts**, **Audiobooks**, **Subsonic** and everything else. The first visit counts every file, which can take a while on a full card; later visits show the numbers at once.

<!-- shots: storage, files | From left: Storage, and Files inside an album's folder. -->

Tap a row to open its folder, or **Browse Files** for the whole card:

- **Open:** Tap a song to play its folder from there in the order shown. Text files and pictures open in a preview (very large pictures cannot be shown). For any other file, **View as Text** tries to show what is in it.
- **Sort:** Tap **…** for **Name**, **Date Modified** or **Size**; tap the same one again to reverse it. **Show Hidden Files** is there too, and shows M1+ Music's own `.m1plus` folder.
- **Get Info:** Touch and hold a file or folder for its size, date and location. A song shows its tags, lyrics and audio details, also when it is not in your library.
- **Move:** Touch and hold an item, or tap **… → Select** to mark several, then choose a folder and tap **Move Here**. Nothing is replaced: if a name is already there, nothing moves. Songs stay in your library, playlists, Favorites and Home pins.
- **Rename:** Touch and hold an item. A file keeps its extension.
- **New Folder:** Tap **…**, or **New Folder** while you choose where to move something.
- **Delete:** Touch and hold an item, or tap **… → Select** to mark several. A folder is deleted with everything in it, and this cannot be undone. Deleted songs also leave the library.

The file that is playing cannot be changed, and the `.m1plus` folder can only be looked at. The `Podcasts`, `Audiobooks` and `Subsonic` folders cannot be moved or renamed. Moving an episode or audiobook can reset its progress, and a moved song counts as a new one in Listening Stats.

## Developer settings

Open **Settings → Developer**:

- **Startup:** **Boot to M1+ Music** chooses the startup screen; **Open Shanling Home** returns to stock Home.
- **Tools → Screenshot:** Confirm with a 5 s or 10 s delay, then leave the page to capture another screen (you can cancel during the countdown). Pictures go to `screenshots/` on the card.
- **Tools → Cache:** Cover counts and current work, artists with or without photos, and measured track durations. **Clear Track Durations** removes the measurements; **Clear Cover Cache** asks first, then Home rebuilds covers (artist photos stay).
- **Tools → Settings Files:** Tap a file to delete it. **Unsupported Files** removes leftovers of older builds.
- **Tools → Card Script:** Runs `m1plus-run.sh` from the card root by hand (never at boot), with **Run Now** / **Stop**, its status, **View Script** and **View Log**.
- **Reset → Reset All Settings:** Asks first and deletes the settings files; restart the player to apply.

## MicroSD card folder and file map

Every special file or folder M1+ Music reads or writes on your microSD card:

| Path on card | Purpose |
|---|---|
| `update.bin` | Firmware package installed via **TF card update** or **Software Update**. |
| `m1plus-run.sh` | Script run from **Developer → Tools → Card Script**. |
| `_explaylist_data/` | Playlist files to import; exports are written here. |
| `m1plus-off` | Empty file that disables M1+ Music and boots stock firmware until deleted. |
| `boot-logo.jpg` | [Custom boot logo](10-connectivity-display-power.md#custom-boot-logo). |
| `EQ/` | Equalizer APO / AutoEq parametric `.txt` presets (up to 64 files, 64 bands each). |
| `Podcasts/<Show>/` | Local podcast episodes and downloaded subscription episodes. |
| `Audiobooks/<Book>/` | Local audiobooks (`cover.jpg` / `folder.jpg` optional) and LibriVox downloads. |
| `Radio/` | Saved stations (`favourites.m3u`) and `.m3u` / `.m3u8` / `.pls` files to import. |
| `Subsonic/` | Offline tracks downloaded from your Subsonic server. |
| `lockscreenimage/` | Up to five 320 × 480 JPG/PNG lock screen wallpapers (under 1 MB each). |
| `screenshots/` | Screen captures saved using the Screenshot Control Center tile. |
| `scrobble.ini` | ListenBrainz token and/or Last.fm credentials for on-device scrobbling. |
| `.scrobbler.log` | Pending offline scrobble queue (`.sent` and `.rejected` store processed entries). |
| `artist-exceptions.txt` | Protected artist names that **Split Artists** must never split (one per line). |
| `genre-exceptions.txt` | Protected genre names that **Split Genres** must never split (one per line). |
| `.m1plus/` | Internal M1+ Music data: `home-pins`, `listens`, `subsonic.conf`, `scrobble-uploads`. |

## Troubleshooting and recovery

| Problem | What to try |
|---|---|
| **Player boots into stock Shanling Home** | See [Player stays on Shanling Home](#player-stays-on-shanling-home). |
| **New music does not appear** | Run **Extras → Update Library → Update Now** (or **Choose Folders** for new folders). |
| **Playlist tracks say "File not found"** | [Repair the playlist](05-playlists.md#repair-a-playlist-and-missing-files). |
| **Pinned item says "Not found" or "Can't play"** | Unpin and re-pin the item. For a guest artist pin, ensure **Settings → Library → Split Artists** is on. To reset pins completely, delete `.m1plus/home-pins`. |
| **Downloads stall in Podcasts or Audiobooks** | Keep Podcasts or Audiobooks open while downloading so the player stays awake, and verify Wi-Fi is connected with free space on the card. |
| **Bluetooth audio stutters** | Turn off Wi-Fi while listening over Bluetooth, or switch **Settings → Bluetooth → Audio Codec** to **LDAC Connection** or **AAC**. |
| **Something else is wrong** | Search or open an issue on [GitHub](https://github.com/imfing/m1plus-music/issues) with your version from **Settings → General → About**. |
| **Need to disable or uninstall M1+ Music** | See [Disable or restore stock](01-getting-started.md#disable-m1-music-or-restore-stock). |

### Player stays on Shanling Home

If M1+ Music fails to start once, the player falls back to Shanling Home and stays there on every restart, without the M1+ Music icon. Switching off within 5 seconds of Home appearing also counts as a failed start. Reinstalling `update.bin` does not change this. To go back:

1. Charge the battery, and check that there is no `m1plus-off` file on the card.
2. On Shanling Home, tap **Tidal**. It opens the M1+ Music menu while the fallback is active.
3. Open **Extras → Settings → Developer → Startup** and turn on **Boot to M1+ Music**.
4. Restart the player. Tidal opens Tidal again.

If it falls back again, [open an issue](https://github.com/imfing/m1plus-music/issues) and say what was playing before it happened.
