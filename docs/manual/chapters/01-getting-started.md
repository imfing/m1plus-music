# Getting Started

M1+ Music replaces the Shanling M1 Plus interface with a fast, modern music player built on the official V2.3 firmware. It has its own Tidal app, and the stock settings remain accessible whenever you need them. M1+ Music is open source: releases, the source code and issue reports are on [GitHub](https://github.com/imfing/m1plus-music).

## At a glance

Home lists your library—Cover Flow, Albums, Artists, Songs, Playlists and Extras—with **Daily Mix**, **Recently Played** and your **Last 7 Days** listening card below. While music plays, the floating mini player at the bottom shows the track and its controls.

It comes in a dark and a light look: choose **Black**, **Light** or **Auto** (light during the day) in **Settings → Appearance → Background** (see [Light Mode](10-connectivity-display-power.md#light-mode)).

<!-- shots: home-shelf:Home in Black, home-shelf-light:Home in Light | M1+ Music Home in Black and in Light: the library rows, Recently Played and the mini player. -->

## Install M1+ Music

Install M1+ Music from a microSD (TF) card using Shanling's built-in updater. Only the kernel and root filesystem are updated; your music, bootloader and recovery stay untouched.

1. Back up the card, power off the M1 Plus, remove the microSD card and copy `update.bin` from the [latest release](https://github.com/imfing/m1plus-music/releases/latest) to the card's root folder.
2. Insert the TF card back into the powered-off player, then power it on into the official Shanling system.
3. On Shanling Home, open **System settings → System Update → TF card update** and confirm.
4. Wait for the player to flash and restart into M1+ Music. The **M1+ Music** row in **Settings → General → About** shows the version.

> **Important:** Keep the battery charged and do not remove the TF card until the update completes.

## Update M1+ Music

Once M1+ Music is installed, you can update directly over Wi-Fi without removing the card:

1. Connect to Wi-Fi and open **Settings → General → Software Update**.
2. Tap **Check for Update**. Open **Release Notes** to see what changed.
3. Tap **Download and Install** and confirm. The download is roughly 60 MB, requires at least 110 MB of free card space and replaces `update.bin` on the card.
4. Follow the firmware's update confirmation when the download finishes; it checks the battery and the file before flashing. If you decline, the page offers **Install** again and **Check Again**.

To stop a download in progress, tap **Cancel** on the progress popup (or press **Back**). The old file and your current version stay as they are.

<!-- shots: software-update:Software Update | Checking for and installing an update over Wi-Fi. -->

Without Wi-Fi (or when updating from version 1.0.0), copy the new `update.bin` over the old file at the card root and repeat the TF card update steps above. On older versions, **Software Update** may be elsewhere in Settings.

From 1.12.0, M1+ Music is built on the official V2.3 firmware and the update brings V2.3's system along, so there is no need to install V2.3 first.

## Add music and update your library

Music can live in any folder on the microSD card; the library is built from the files' tags. A few top-level folders have a special purpose:

| Folder on the card | What goes there |
|---|---|
| `Music/` (any name) | Your albums, for example `Music/Artist/Album/01 Song.flac`. |
| `Podcasts/<Show>/` | Podcast episodes you copy yourself; subscribed shows download here too (see **Podcasts & Audiobooks**). |
| `Audiobooks/<Book>/` | One folder per book with its chapter files, plus an optional `cover.jpg`; LibriVox downloads land here. |
| `Radio/` | Station lists (`.m3u`, `.m3u8`, `.pls`) to import into **Internet Radio**. |
| `EQ/` | AutoEq / Equalizer APO parametric presets (`.txt`). |

The full list of special files and folders is in [MicroSD card folder and file map](11-settings-and-reference.md#microsd-card-folder-and-file-map).

1. Turn off the player, copy your music to the microSD card and reinsert the card.
2. On Home, open **Extras → Update Library** and tap **Update Now** to scan the card.
3. Return to Home and open **Albums**, **Artists**, **Songs** or **Cover Flow**.
4. Tap any song to start listening.

<!-- shots: update-library | Update Library: what the library holds, the two scans and Auto Update. -->

After adding, moving or deleting music on the card, run **Update Now** again; it also removes songs you deleted. The page shows how many songs the library holds and when it was last updated.

- **Choose Folders:** Scan only new music in specific folders. Tick the circle beside each folder (open a folder with its chevron to pick subfolders), use **Select All** for the current level, and tap **Scan N Folders**.
- **Auto Update:** Turn this switch on to scan automatically after a microSD card is inserted or a USB transfer finishes.

### The first visit to Home

After the first scan (and after adding many new albums), Home prepares the library in the background: it builds the album covers, measures track lengths and fetches artist photos. A pill at the top of Home shows the progress, such as **Preparing covers 336/840**, and a sync icon appears in the status bar on every page while it runs. Music keeps playing meanwhile, and covers fill in as they are ready. The work runs only while Home is open: it pauses when you open another page and carries on when you return. With a large library it can take a while, so leave the player on Home to let it finish.

<!-- shots: library-build:Preparing covers | Home preparing covers after the first scan; tap × to stop for now. -->

Tap **×** on the pill to stop the work until the next restart (what is done so far is kept). **Settings → Library → Rebuild Covers** asks first, then rebuilds every cover.

## Navigate M1+ Music

M1+ Music is designed for one-handed touch control alongside the M1 Plus physical keys.

| To | Do this |
|---|---|
| Open an item or play a track | Tap it. |
| Scroll a list or grid | Drag up or down. |
| Jump alphabetically or by decade | Drag along the **A–Z** or **Decades** rail on the right edge. |
| Return to the previous page | Tap **Back** at the top left, or swipe right from the left edge of the screen. On Now Playing, tap the top bar or pull the page down. |
| Go to Home | Swipe up from the bottom edge. |
| Cancel a tap on a setting or the queue's **Clear** | Slide your finger off the control before lifting it. |
| Open page or row options | Tap **…**, or touch and hold a row, album, playlist or tile. |
| Play a song next, or make it a favourite | Swipe its row right for **Play Next** or left for **Favorite**. |
| Open Control Center | Pull down from the top edge of the screen. |
| Open Volume | Tap the status bar at the top of any page, or press the volume keys. |
| Open Settings | Go to **Extras → Settings** (or use the optional **Settings** tile in Control Center, which you can add under **Settings → Appearance → Control Center**). |
| Switch to Shanling Home | Open **Settings → Developer → Startup → Open Shanling Home**. Tap the **M1+ Music** icon on Shanling Home to return (no icon after a failed start: see [Player stays on Shanling Home](11-settings-and-reference.md#player-stays-on-shanling-home)). |

## Disable M1+ Music or restore stock

If you ever need stock firmware temporarily or permanently:

- **Disable temporarily:** Create an empty file named exactly `m1plus-off` at the root of the microSD card. Delete the file to re-enable M1+ Music. The recovery button combination of the M1 Plus is unknown, so try this first if something fails.
- **After a failed start** the player stays on Shanling Home: see [Player stays on Shanling Home](11-settings-and-reference.md#player-stays-on-shanling-home).
- **Restore official firmware:** Download the official Shanling M1 Plus [V2.3 firmware](https://shanling.com/download/134), copy its `update.bin` to the card root and install it via **System settings → System Update → TF card update**.

## Support

- **Problems:** See [Troubleshooting and recovery](11-settings-and-reference.md#troubleshooting-and-recovery), or open an issue on [GitHub](https://github.com/imfing/m1plus-music/issues) with your version from **Settings → General → About**.
- **Support development:** If M1+ Music is useful to you, you can support its development on [Ko-fi](https://ko-fi.com/imfing) or [GitHub Sponsors](https://github.com/sponsors/imfing).
