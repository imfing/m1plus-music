# Browse Your Music

Explore your local library through Cover Flow, album grids and lists, artists with photos, A–Z song lists, folders and instant keyboard search.

## Cover Flow

Cover Flow lets you flip visually through your album artwork in portrait or landscape, making it effortless to browse large libraries by cover.

<!-- shots: coverflow, cf-scrub, cf-menu | From left: Cover Flow at rest with the Slider ticks, dragging along the ticks to jump by letter, and the … menu. -->

- Drag through covers, tap a side cover to centre it, and tap the centre cover to open the album.
- Drag along the **Slider** ticks below the covers (in portrait or landscape) to jump quickly across a large library—a large letter or year shows your position.
- Tap **…** to search, jump straight to the currently playing album, or change the sort order (shared with Albums).
- Configure Cover Flow in **Settings → Library → Cover Flow**: enable landscape orientation, browse with the **Volume Buttons**, choose **Start At** (playing album, last position or first album), or turn **Slider** ticks off.

## Albums

Open **Albums** from Home to view your collection as a dense artwork grid or a detailed list with artist and year metadata.

<!-- shots: albums-grid, albums-wall, albums-list | From left: Albums in the 2-column grid, the 4-column wall of covers, and the list view. -->

1. Tap an album to open its track list.
2. Tap a song to start there in the current [play mode](03-playback-and-queue.md#playback-transitions-continue-playing-and-sleep-timer), tap **Play** to play in order from track 1, or tap the **Shuffle** button beside it.
3. Below the last track, a footer shows the number of tracks and the total length, such as `13 tracks, 49 minutes`. The length is measured in the background, so the footer appears once every track's duration is known.

Tap **…** on the Albums page to customize the view (choices are remembered):

- **Grid / List:** Switch between list and grid. Tap **Grid** again to cycle between 2, 3 or 4 covers per row (3- and 4-column grids show covers alone, with the title drawn on albums that have no cover art).
- **Sort:** Order by **Title**, **Artist**, **Recently Added** or **Year**. Year order groups the list by year (with a **Decades** rail on the right) and the grid by decade; albums without a year appear under **Unknown**.
- **Search Albums:** Search by album title.

In list view, swipe an album right for **Play Next** or left for **Add to Playlist**.

<!-- shots: albums-card:Albums … menu, albums-year:Year order | From left: the … menu (Search Albums, Grid or List, the sort order), and the grid in Year order, grouped by decade. -->

**Multi-disc albums:** Tracks with disc-number tags are automatically grouped under **Disc 1**, **Disc 2**, and so on, numbered from 1 per disc. Run **Update Library** after editing tags.

## Artists and artist photos

Open **Artists** to browse by performer, with circular artist photos and quick album access. Tap **…** to switch between **Artists** and **Album Artists**, toggle grid or list view, and choose the album sort order. **…** also offers artist photos. Open an artist to play or shuffle all of their songs, or pick one of their albums.

Artists are listed alphabetically. Chinese names file under their pinyin initial, Japanese kana under their romaji initial and accented letters under their base letter (Ólafur Arnalds files under O); numbers in names sort by value.

<!-- shots: artists, artist-albums, genres | From left: Artists list with A–Z rail, an artist's album page, and Genres. -->

### Find an artist photo online

1. Connect to Wi-Fi and open the artist's page.
2. Tap **… → Find Artist Photo** (searches [Deezer](https://www.deezer.com) and [NetEase Cloud Music](https://music.163.com)).
3. Tap a result, then tap **Use This Photo**.

If one of the two services is down, you see the other's results. Your chosen photo is kept until you pick another; rebuilding photos or adding a card file will not overwrite it. A Subsonic server supplies its own artist photos after a sync.

### Add an artist photo from the card

1. Name the image `artist.jpg`, `artist.jpeg` or `artist.png` (square images fit best; other shapes are cropped).
2. Place it inside an album folder, or in a parent folder containing only that artist's albums (for example, `Music/Adele/artist.jpg` beside `21/` and `25/`). Mixed-artist folders such as `Music/` or `Various Artists/` and disc folders such as `CD1` are ignored.
3. Open the artist's page, or run **Settings → Library → Rebuild Artist Photos** to scan every artist. Home also looks for photos after a library change.

## Songs, Recently Added and Composers

- **Songs:** Lists every track on your card with an **A–Z** jump rail on the right. Favourite songs show a subtle grey star right after their title (also on album pages, Up Next, Folders and Search). Tap **…** to change the sort order or enter multi-select mode.
- **Recently Added:** Lists your newest tracks so freshly copied music is easy to find; tap **…** and choose **Albums** to see the newest albums instead.
- **Composers:** Available under **Extras** for classical and soundtrack libraries.

<!-- shots: songs, recent-songs, recent-albums | From left: Songs with A–Z rail, Recently Added songs, and Recently Added albums. -->

### Albums or songs in a genre

A genre, **Hi-Res** and **Recently Added** can show whole albums or single songs. Tap **…** and choose **Albums** or **Songs**; the rows below change with the view:

- **Albums:** Choose **Grid** (tap it again for 3 or 4 columns) or **List**, and order by **Title**, **Artist**, **Recently Added** or **Year**. Tap an album to open it.
- **Songs:** Order by **Title**, **Artist** or **Album**, or choose **Select**. By album, each album stays together in track order. By artist, each artist's songs are grouped by album, so an album by several artists is split up. Songs play in the order shown.

<!-- shots: genre-albums:Genre albums, genre-albums-card:Albums … menu, genre-songs-card:Songs … menu | From left: a genre as albums, the … menu in the Albums view, and in the Songs view. -->

Tap the ticked order again to reverse it. Genres, Hi-Res and Recently Added each remember their own view. Recently Added always shows the newest first.

> **Tip:** Toggle **Index Rail** and **Section Headers** under **Settings → Library** (both are on by default).

## Folders

Open **Extras → Folders** to browse the microSD card's directory structure directly—useful when your music is organized by folder rather than ID3 tags.

<!-- shots: folders-browser:Folders Browser | Browse the microSD card's directory tree with Folder Album Covers. -->

- Tap a song to play the folder from that track in the current [play mode](03-playback-and-queue.md#playback-transitions-continue-playing-and-sleep-timer). Tapping a podcast episode or audiobook chapter starts there in folder order, turns off Shuffle and Repeat Track, and keeps Repeat All if it is on.
- Touch and hold a song for the usual song menu, or a folder to **Play**, **Shuffle**, **Add to Playlist**, **Play Next**, **Play After** or **Pin Folder**. Folder actions apply to songs directly inside that folder (not subfolders), and **Play** / **Shuffle** also open the folder.
- **Folder Album Cover:** Enabled by default under **Settings → Library → Folder Album Cover**, showing cached album art on folders (using the first library song inside, including subfolders) and audio files (their album's cover). Rows without a cached cover keep their icon.
- To see every file on the card, not only music, use [Storage and files](11-settings-and-reference.md#storage-and-files).

## Search and the on-screen keyboard

Pull down from the top of **Albums**, **Artists**, **Songs** or **Playlists** to search. Albums, Artists and Songs also offer search under **…**. Search opens on the current list's tab, and you can switch tabs at any time. You can also put **Search** on Home in **Settings → Home Screen → Main Menu**.

Tap a song to play just that song. To keep the music going, open an artist, album or playlist from the results, or add songs with **Play Next** and **Play After**. Touch and hold a result to open its action menu (**Play Next**, **Add to Playlist** and **Pin** on songs; the album and playlist menus; **Play**, **Shuffle** and **Pin Artist** on artists). **Search** is hidden from Home by default.

<!-- shots: search | Instant library search with the on-screen QWERTY / AZERTY / Pinyin keyboard. -->

M1+ Music includes a full on-screen keyboard used across Library Search, Podcasts, Radio, Subsonic and Tidal:

- **Layouts:** Enable **English**, **French (AZERTY)** and **Chinese (Pinyin)** under **Settings → General → Keyboards**. At least one layout must stay on (enabling French alone gives an AZERTY-only keyboard). With multiple layouts enabled, tap the language key next to `123` to cycle; the keyboard remembers your last layout even after a restart. Passwords use English, or French when English is off.
- **Accents:** On English and French layouts, touch and hold a letter such as `e`, `a`, `c`, `u`, `i`, `o`, `y` or `n` for half a second, slide to the accented character and lift.
- **Caps lock:** On English and French layouts, double-tap **shift** to keep typing capitals (the arrow is underlined); tap it again to unlock.
- **Chinese Pinyin:** Candidate characters appear above the keys; swipe sideways to browse or tap **space** to pick the first candidate. A leading **…** means the start of your typing is hidden to keep the newest letters in view.
- **Cursor control:** To fix a typo, touch and hold **space** and slide left or right to move the cursor, or tap directly in the text field.
- **Search and Tidal:** Search hides the keyboard (tap the search bar to bring it back); Tidal Search uses this keyboard too.

## Split Artists and Split Genres

Songs tagged with multiple artists or genres can appear under every individual name instead of one combined entry.

<!-- shots: split-artists, split-genres | From left: Split Artists listing featured performers separately, and Split Genres separating multi-genre tags. -->

### Split Artists

Enable **Settings → Library → Split Artists** and choose which separators to split on (defaults: `;`, `/`, `&` and `feat.`; word separators require spaces around them).

- Search, **Go to Artist** (the first name) and playback from an artist page use the split names too.
- Built-in exceptions protect names such as `AC/DC` and `Simon & Garfunkel`.
- Add your own protected names (one per line; `#` comments and blank lines ignored) in `artist-exceptions.txt` at the card root.
- After changing the switch, reopen the Artists page and run **Rebuild Artist Photos**. A name that only appears after another needs an online photo; a combined name without its own photo can use the first artist's. Album Artist view, Genres, Composers, Subsonic, Pod and Continue Playing order are not split.

### Split Genres

Enable **Settings → Library → Split Genres** to list multi-genre tags such as `Rock; Pop` under each genre. A genre opens the songs of every tag that names it.

- Choose separators from `;`, `/`, `&`, `,` and `+` (only `;` is on by default).
- Common compound genres such as `R&B`, `Drum & Bass`, `Rock & Roll`, `Stage & Screen`, `Singer/Songwriter` and `Folk, World, & Country` are never split.
- With `/` on, joined names such as `Hip-Hop/Rap` split too.
- Add custom protected genres (case-insensitive, one per line; `#` comments and blank lines ignored) to `genre-exceptions.txt` at the card root.
- Reopen the Genres page to see a change. Genres on albums and in Search are not split.

## Sort tags

Artists, albums and song titles written in Chinese characters are filed by their Chinese reading, so 米津玄師 is under M. If your files carry sort tags, turn on **Settings → Library → Use Sort Tags** (off by default) to order them by those tags instead.

1. Run **Extras → Update Library → Update Now** once, so the player reads the tags.
2. Turn on **Use Sort Tags** and reopen the page: an artist tagged `Yonezu Kenshi` or `よねづけんし` moves to Y.

- The tags are `ARTISTSORT`, `ALBUMARTISTSORT`, `ALBUMSORT` and `TITLESORT` (`TSOP`, `TSO2`, `TSOA` and `TSOT` in MP3 files). They set the order and section letters in Artists, Album Artists, Albums, Cover Flow and Songs, as well as songs inside a genre, Hi-Res and local playlists; the names you see stay the same.
- Turning **Use Sort Tags** on also switches Songs' Title order to the same name order as Artists and Albums (ignoring a leading "The", filing Japanese kana under their romaji letters and sorting numbers by value), so untagged songs follow that order too. Names without a sort tag in Artists and Albums keep their place, and `Bowie, David` files under B. The Genres and Composers lists, Search and server libraries do not use sort tags.
- After editing tags, run **Update Library** and reopen the page.

## Multi-select mode

On **Songs**, **Folders**, **Playlists**, **Podcasts** or an **Album** page, choose **Select** (in **…** on an album) to act on many tracks at once:

<!-- shots: multiselect:Multi-Select Mode | Mark multiple items and use the bottom pill to add to a playlist or delete. -->

1. Tap rows to mark them, or tap **Select All** at the top right.
2. Use the bottom action pill to **Add to Playlist** or **Delete** (inside a playlist, deleting removes songs from that playlist only, not from the card). Icons stay dim until at least one item is marked.
3. Tap **×** to exit selection mode.

In **Select** and **Add Songs**, dragging sideways leaves the selection unchanged.
