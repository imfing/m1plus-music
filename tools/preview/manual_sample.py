"""The user manual's sample library (tools/preview/preview_manual.py): well-known albums so the screens read like a real
player. Titles, years, track lengths and the real
front covers (COVER_MBID, the Cover Art Archive), podcast, book and station art (art_image); the lyrics are original placeholder lines.
"""
import collections

# (album, artist, year, genre, cover rgb, [(track, seconds)])
DSOTM = ('The Dark Side of the Moon', 'Pink Floyd', 1973, 'Rock', (52, 40, 92),
         [('Speak to Me', 67), ('Breathe (In the Air)', 169), ('On the Run', 225), ('Time', 426),
          ('The Great Gig in the Sky', 284), ('Money', 383), ('Us and Them', 469), ('Any Colour You Like', 206),
          ('Brain Damage', 226), ('Eclipse', 132)])
ALBUMS = [
    DSOTM,
    ('Abbey Road', 'The Beatles', 1969, 'Rock', (60, 120, 170),
     [('Come Together', 259), ('Something', 182), ('Here Comes the Sun', 185), ('Because', 165), ('Golden Slumbers', 91)]),
    ('Rumours', 'Fleetwood Mac', 1977, 'Rock', (170, 130, 80),
     [('Dreams', 254), ('Go Your Own Way', 218), ('The Chain', 270), ('Never Going Back Again', 134), ("Don't Stop", 193)]),
    ('Kind of Blue', 'Miles Davis', 1959, 'Jazz', (70, 110, 190),
     [('So What', 562), ('Freddie Freeloader', 586), ('Blue in Green', 337), ('All Blues', 693), ('Flamenco Sketches', 566)]),
    ('OK Computer', 'Radiohead', 1997, 'Alternative', (90, 150, 160),
     [('Airbag', 284), ('Paranoid Android', 383), ('Karma Police', 261), ('No Surprises', 229), ('Lucky', 259)]),
    ('Wish You Were Here', 'Pink Floyd', 1975, 'Rock', (180, 90, 60),
     [('Shine On You Crazy Diamond (Parts I–V)', 811), ('Welcome to the Machine', 451), ('Have a Cigar', 308), ('Wish You Were Here', 334)]),
    ('Blue', 'Joni Mitchell', 1971, 'Folk', (60, 90, 150),
     [('All I Want', 214), ('My Old Man', 214), ('Little Green', 207), ('Carey', 183), ('River', 244)]),
    ('Random Access Memories', 'Daft Punk', 2013, 'Electronic', (150, 150, 160),
     [('Give Life Back to Music', 274), ('Instant Crush', 337), ('Get Lucky', 369), ('Touch', 498), ('Contact', 381)]),
    ('Thriller', 'Michael Jackson', 1982, 'Pop', (200, 190, 170),
     [('Wanna Be Startin\' Somethin\'', 363), ('Thriller', 357), ('Beat It', 258), ('Billie Jean', 294), ('Human Nature', 246)]),
    ("What's Going On", 'Marvin Gaye', 1971, 'R&B', (110, 140, 90),
     [("What's Going On", 233), ("What's Happening Brother", 163), ('Mercy Mercy Me (The Ecology)', 193), ('Inner City Blues', 326)]),
    ('Nevermind', 'Nirvana', 1991, 'Alternative', (40, 130, 200),
     [('Smells Like Teen Spirit', 301), ('In Bloom', 254), ('Come as You Are', 219), ('Lithium', 257)]),
    ('Pet Sounds', 'The Beach Boys', 1966, 'Pop', (120, 170, 110),
     [("Wouldn't It Be Nice", 153), ("God Only Knows", 171), ('Sloop John B', 178), ('Caroline, No', 172)]),
    ('A Head Full of Dreams', 'Coldplay', 2015, 'Pop', (200, 90, 160),
     [('A Head Full of Dreams', 223), ('Birds', 229), ('Hymn for the Weekend', 258), ('Everglow', 282),
      ('Adventure of a Lifetime', 263), ('Fun', 267), ('Kaleidoscope', 111), ('Army of One', 376), ('Amazing Day', 271),
      ('Colour Spectrum', 60), ('Up&Up', 405)]),
]

# The album and track shown playing (Now Playing, the mini player, Control Center, the lock screen): a colourful cover
# so the tinted backgrounds show; 1:42 into Adventure of a Lifetime
NOW_ALBUM = ALBUMS[-1]
Playing = collections.namedtuple('Playing', 'title artist album rgb length pos')


def playing(album, title, pos=102): return Playing(title, album[1], album[0], album[4], dict(album[5])[title], pos)


NOW, NEXT = playing(NOW_ALBUM, 'Adventure of a Lifetime'), ()   # NEXT: (album, track) pairs queued after it instead of the album's rest

# Lyrics: original placeholder lines (no real lyrics), timed like a synced .lrc
LYRICS = ['The lines of the song scroll here', 'in time with the music,', 'the current line lit up', 'and the next ones waiting below.',
          'Tap a line to jump to it,', 'or let it carry on', 'until the last verse fades.']

PLAYLISTS = [('Road Trip', ('Evolve', 'Loud', 'Doo-Wops & Hooligans', 'Hotel California')), ('Late Night', ('After Hours', 'SOS', 'channel ORANGE', 'Kind of Blue')),
             ('Focus', ('Currents', 'Random Access Memories', 'OK Computer', 'Homogenic')), ('Favorites', ('Lover', 'Thriller', 'Abbey Road', 'Future Nostalgia')),
             ('Sunday Morning', ('Golden Hour', 'Rumours', "Harry's House", 'Pet Sounds'))]

# What plays in a shot, (album, track) and the (album, track) pairs queued after it: another artist on every page, with a colourful cover; the other shots play NOW
PLAYS = {'home-shelf': ("Harry's House", 'As It Was'), 'home-shelf-light': ("Harry's House", 'As It Was'), 'home-pins': ('Rumours', 'Dreams'), 'home-pins-light': ('Pet Sounds', "Wouldn't It Be Nice"),
         'daily-mix-home': ('Doo-Wops & Hooligans', 'Just the Way You Are'), 'stats-home': ('Evolve', 'Believer'),
         'cc-music': ('Currents', 'Let It Happen'), 'lock-large': ('Lover', 'Cruel Summer'), 'lock-mini': ('÷', 'Shape of You'),
         'now-playing-light': ('Golden Hour', 'Slow Burn'), 'np-details': ('Life in Cartoon Motion', 'Grace Kelly'), 'cover-lookup': ('Thriller', 'Billie Jean'),
         'queue': ('Future Nostalgia', 'Levitating', (('SOS', 'Kill Bill'), ('Hot Pink', 'Say So'), ('After Hours', 'Blinding Lights'), ("Harry's House", 'As It Was'),
                                                      ('Wolfgang Amadeus Phoenix', '1901'))),
         'queue-light': ('Hot Pink', 'Say So', (('Lover', 'Lover'), ('Loud', "What's My Name?"), ('Doo-Wops & Hooligans', 'Grenade'), ('Evolve', 'Believer'),
                                                ('Dookie', 'Basket Case'))),
         'queue-history': ('Happier Than Ever', 'my future', (('SOUR', 'deja vu'), ('Golden Hour', 'Butterflies'), ('Loud', 'Fading'))),
         'cassette': ('Hotel California', 'Hotel California'), 'cassette-cover': ('SOUR', 'good 4 u'), 'vinyl': ('Supernatural', 'Smooth'),
         'vu-meter': ('Random Access Memories', 'Get Lucky'), 'lyrics-mode': ('After Hours', 'Blinding Lights'), 'pod': ('Dookie', 'Basket Case'),
         'pod-music': ('Loud', 'Only Girl (In The World)'), 'pod-cf': ('Happier Than Ever', 'my future'),
         'pod-coverflow': ('Rumours', 'Dreams'), 'pod-now': ('Nevermind', 'Come as You Are'),
         'pod-music-dark': ('Evolve', 'Believer'), 'pod-cf-dark': ('Lover', 'Cruel Summer'), 'pod-now-dark': ('Currents', 'Let It Happen'), 'radio-np': ('Homogenic', 'Jóga')}


def tracks():
    """Every track as (title, artist, album, year, genre, rgb, seconds, track number), album order."""
    return [(t, ar, al, y, g, rgb, s, i + 1) for al, ar, y, g, rgb, tl in ALBUMS for i, (t, s) in enumerate(tl)]


def mmss(seconds):
    return f'{seconds // 60}:{seconds % 60:02d}'


# Two more Pink Floyd albums for an artist page (not part of ALBUMS)
PINK_FLOYD_MORE = [
    ('Animals', 'Pink Floyd', 1977, 'Rock', (100, 120, 80),
     [('Pigs on the Wing 1', 85), ('Dogs', 1024), ('Pigs (Three Different Ones)', 684), ('Sheep', 622), ('Pigs on the Wing 2', 85)]),
    ('The Wall', 'Pink Floyd', 1979, 'Rock', (150, 150, 150),
     [('In the Flesh?', 199), ('Another Brick in the Wall, Part 2', 239), ('Mother', 332), ('Comfortably Numb', 382)]),
]

# Three more Coldplay albums: the artist page's example (with A Head Full of Dreams in ALBUMS)
COLDPLAY_MORE = [
    ('Parachutes', 'Coldplay', 2000, 'Alternative', (210, 180, 60),
     [("Don't Panic", 137), ('Shiver', 304), ('Spies', 318), ('Sparks', 227), ('Yellow', 269), ('Trouble', 273)]),
    ('A Rush of Blood to the Head', 'Coldplay', 2002, 'Alternative', (120, 110, 100),
     [('Politik', 318), ('In My Place', 228), ('God Put a Smile upon Your Face', 297), ('The Scientist', 309), ('Clocks', 307)]),
    ('Viva la Vida or Death and All His Friends', 'Coldplay', 2008, 'Alternative', (180, 120, 90),
     [('Life in Technicolor', 149), ('Cemeteries of London', 201), ('Lost!', 235), ('42', 237), ('Viva la Vida', 242)]),
]


# Records with a bright cover, so each page can show its own (not part of ALBUMS)
MORE = [
    ('FOR YOU', '山下達郎', 1982, 'Pop', (40, 60, 160),
     [('SPARKLE', 253), ('MUSIC BOOK', 308), ('INTERLUDE A part I', 23), ('MORNING GLORY', 208), ('INTERLUDE A part II', 25), ('FUTARI', 346),
      ('LOVELAND, ISLAND', 269), ('INTERLUDE B part I', 16), ('LOVE TALKIN’ (honey it’s you)', 350), ('HEY REPORTER!', 333), ('INTERLUDE B part II', 17), ('YOUR EYES', 194)]),
    ('Currents', 'Tame Impala', 2015, 'Alternative', (130, 70, 150),
     [('Let It Happen', 466), ('Nangs', 107), ('The Moment', 255), ("Yes I'm Changing", 270), ('Eventually', 319), ('The Less I Know the Better', 218), ("'Cause I'm a Man", 241)]),
    ("Sgt. Pepper's Lonely Hearts Club Band", 'The Beatles', 1967, 'Rock', (123, 113, 106),
     [("Sgt. Pepper's Lonely Hearts Club Band", 122), ('With a Little Help From My Friends', 164), ('Lucy in the Sky With Diamonds', 208), ('Getting Better', 168), ('Fixing a Hole', 156)]),
    ('Dookie', 'Green Day', 1994, 'Rock', (195, 188, 172),
     [('Burnout', 127), ('Having a Blast', 164), ('Chump', 174), ('Longview', 233), ('Welcome to Paradise', 224), ('Basket Case', 181)]),
    ('Loud', 'Rihanna', 2010, 'Pop', (187, 98, 131),
     [('S&M', 243), ("What's My Name?", 264), ('Cheers', 261), ('Fading', 207), ('Only Girl (In The World)', 235)]),
    ('+', 'Ed Sheeran', 2011, 'Pop', (205, 122, 69),
     [('The A Team', 258), ('Drunk', 200), ('U.N.I.', 228), ('Grade 8', 179), ('Wake Me Up', 229)]),
    ('×', 'Ed Sheeran', 2014, 'Pop', (17, 124, 53),
     [('One', 253), ("I'm a Mess", 244), ('Sing', 235), ("Don't", 219), ('Nina', 225), ('Photograph', 259)]),
    ('÷', 'Ed Sheeran', 2017, 'Pop', (55, 147, 177),
     [('Eraser', 227), ('Castle on the Hill', 261), ('Dive', 238), ('Shape of You', 233), ('Perfect', 263)]),
    ('=', 'Ed Sheeran', 2021, 'Pop', (147, 44, 31),
     [('Tides', 195), ('Shivers', 207), ('First Times', 185), ('Bad Habits', 230), ('Overpass Graffiti', 236)]),
    ('Lover', 'Taylor Swift', 2019, 'Pop', (214, 190, 206),
     [('I Forgot That You Existed', 170), ('Cruel Summer', 178), ('Lover', 221), ('The Man', 190), ('The Archer', 211)]),
    ('Happier Than Ever', 'Billie Eilish', 2021, 'Pop', (164, 133, 106),
     [('Getting Older', 244), ("I Didn't Change My Number", 158), ('Billie Bossa Nova', 196), ('my future', 208), ('Oxytocin', 210)]),
    ('Evolve', 'Imagine Dragons', 2017, 'Alternative', (35, 58, 58),
     [('Next To Me', 229), ("I Don't Know Why", 190), ('Whatever It Takes', 200), ('Believer', 202), ('Walking The Wire', 233)]),
    ('SOUR', 'Olivia Rodrigo', 2021, 'Pop', (137, 126, 167),
     [('brutal', 144), ('traitor', 229), ('drivers license', 242), ('1 step forward, 3 steps back', 164), ('deja vu', 215), ('good 4 u', 178)]),
    ('Supernatural', 'Santana', 1999, 'Rock', (128, 69, 100),
     [('(Da Le) Yaleo', 351), ('Love of My Life', 348), ('Put Your Lights On', 287), ('Africa Bamba', 280), ('Smooth', 296), ('Maria Maria', 261)]),
    ('Hotel California', 'Eagles', 1976, 'Rock', (104, 90, 84),
     [('Hotel California', 390), ('New Kid in Town', 304), ('Life in the Fast Lane', 286), ('Wasted Time', 296)]),
    ('Off the Wall', 'Michael Jackson', 1979, 'Pop', (122, 92, 79),
     [("Don't Stop 'Til You Get Enough", 364), ('Rock with You', 219), ("Workin' Day and Night", 312), ('Get on the Floor', 278), ('Off the Wall', 245)]),
    ('Bad', 'Michael Jackson', 1987, 'Pop', (123, 116, 115),
     [('Bad', 247), ('The Way You Make Me Feel', 298), ('Speed Demon', 242), ('Liberian Girl', 232), ('Man in the Mirror', 318), ('Smooth Criminal', 257)]),
    ('Dangerous', 'Michael Jackson', 1991, 'Pop', (115, 104, 96),
     [('Jam', 339), ('Why You Wanna Trip on Me', 325), ('In the Closet', 392), ('She Drives Me Wild', 221), ('Black or White', 256)]),
    ('Doo-Wops & Hooligans', 'Bruno Mars', 2010, 'Pop', (243, 186, 97),
     [('Grenade', 222), ('Just the Way You Are', 220), ('Our First Time', 243), ('Runaway Baby', 148), ('The Lazy Song', 196)]),
    ('In Rainbows', 'Radiohead', 2007, 'Alternative', (174, 103, 52),
     [('15 Step', 238), ('Bodysnatchers', 242), ('Nude', 255), ('Weird Fishes/Arpeggi', 318), ('All I Need', 229)]),
    ('Future Nostalgia', 'Dua Lipa', 2020, 'Pop', (121, 110, 118),
     [('Future Nostalgia', 185), ("Don't Start Now", 183), ('Cool', 210), ('Physical', 194), ('Levitating', 204)]),
    ('SOS', 'SZA', 2022, 'R&B', (36, 68, 98),
     [('SOS', 118), ('Kill Bill', 154), ('Seek & Destroy', 204), ('Low', 181), ('Love Language', 184)]),
    ('Hot Pink', 'Doja Cat', 2019, 'Pop', (245, 111, 158),
     [('Cyber Sex', 166), ("Won't Bite", 195), ('Rules', 187), ('Say So', 238)]),
    ('After Hours', 'The Weeknd', 2020, 'R&B', (111, 77, 53),
     [('Alone Again', 250), ('Too Late', 239), ('Hardest to Love', 211), ('Scared to Live', 191), ('Snowchild', 247), ('Blinding Lights', 200)]),
    ("Harry's House", 'Harry Styles', 2022, 'Pop', (197, 165, 129),
     [('Music for a Sushi Restaurant', 194), ('Late Night Talking', 178), ('Grapejuice', 192), ('As It Was', 167), ('Daylight', 165)]),
    ('Wolfgang Amadeus Phoenix', 'Phoenix', 2009, 'Alternative', (195, 91, 123),
     [('Lisztomania', 241), ('1901', 193), ('Fences', 224), ('Love Like a Sunset, Pt. I', 338), ('Love Like a Sunset, Pt. II', 116)]),
    ('channel ORANGE', 'Frank Ocean', 2012, 'R&B', (243, 117, 36),
     [('Start', 46), ('Thinkin Bout You', 201), ('Fertilizer', 40), ('Sierra Leone', 149), ('Sweet Life', 263)]),
    ('IGOR', 'Tyler, The Creator', 2019, 'Hip-Hop', (236, 171, 191),
     [("Igor's Theme", 201), ('Earfquake', 190), ('I Think', 212), ('Boyfriend', 240), ('Running Out of Time', 177)]),
    ('The Velvet Underground & Nico', 'The Velvet Underground', 1967, 'Rock', (219, 196, 16),
     [('Sunday Morning', 173), ("I'm Waiting for the Man", 277), ('Femme Fatale', 157), ('Venus in Furs', 309), ('Run Run Run', 259)]),
    ('Golden Hour', 'Kacey Musgraves', 2018, 'Country', (55, 135, 172),
     [('Slow Burn', 246), ('Lonely Weekend', 226), ('Butterflies', 219), ('Oh, What a World', 241), ('Mother', 78)]),
    ('Life in Cartoon Motion', 'MIKA', 2007, 'Pop', (182, 150, 111),
     [('Grace Kelly', 188), ('Lollipop', 184), ('My Interpretation', 215), ('Love Today', 235), ('Relax (Take It Easy)', 225)]),
    ('Homogenic', 'Björk', 1997, 'Electronic', (152, 117, 144),
     [('Hunter', 255), ('Jóga', 305), ('Unravel', 201), ('Bachelorette', 312), ('All Neon Like', 353)]),
    ('Hounds of Love', 'Kate Bush', 1985, 'Pop', (146, 103, 142),
     [('Running Up That Hill (A Deal With God)', 298), ('Hounds Of Love', 183), ('The Big Sky', 278), ('Mother Stands For Comfort', 188), ('Cloudbusting', 310)]),
    ('Parallel Lines', 'Blondie', 1978, 'Rock', (151, 98, 92),
     [('Hanging On The Telephone', 142), ('One Way Or Another', 211), ('Picture This', 176), ('Fade Away And Radiate', 237), ('Pretty Baby', 196)]),
]


# The real front covers: MusicBrainz release groups, art from the Cover Art Archive (downloaded once into work/manual/covers/)
COVER_MBID = {
    'The Dark Side of the Moon': 'f5093c06-23e3-404f-aeaa-40f72885ee3a', 'Abbey Road': '9162580e-5df4-32de-80cc-f45a8d8a9b1d',
    'Rumours': '416bb5e5-c7d1-3977-8fd7-7c9daf6c2be6', 'Kind of Blue': '8e8a594f-2175-38c7-a871-abb68ec363e7',
    'OK Computer': 'b1392450-e666-3926-a536-22c65f834433', 'Wish You Were Here': '1a272023-10d3-38ee-bab3-317b55fcc21d',
    'Blue': '42d725fb-a8b7-388c-8866-3b02789af326', 'Random Access Memories': 'aa997ea0-2936-40bd-884d-3af8a0e064dc',
    'Thriller': 'f32fab67-77dd-3937-addc-9062e28e4c37', "What's Going On": 'c1fa4d2c-ec62-37d5-b01d-6df7f8fd2c90',
    'Nevermind': '1b022e01-4da6-387b-8658-8678046e4cef', 'Pet Sounds': 'fdd96703-7b21-365e-bdea-38029fbeb84e',
    'Animals': '20c77fb4-1c9f-33c8-9d7e-c4977f11e847', 'The Wall': 'f2026101-945b-3d05-9ef4-aa718fc3feef',
    'Parachutes': '1dc4c347-a1db-32aa-b14f-bc9cc507b843', 'A Rush of Blood to the Head': '120c786d-a3b2-3c19-b4ff-2b7b3b4435bf',
    'Viva la Vida or Death and All His Friends': 'a1084754-8bb5-3ebc-bbd2-6a27d48e798a',
    'A Head Full of Dreams': '27da3ef8-f3b0-47bf-898d-9bdf4af7fc04', 'FOR YOU': '1bc1ba12-6114-3ef9-89e6-3f4c8f5e0bb3',
    'Currents': '08aa7a6c-3e43-4459-87b2-e47faf3a088a',
    'Doo-Wops & Hooligans': 'b3d1fbf7-dd1c-4119-a16e-58c2feb5bcb0',
    'In Rainbows': '6e335887-60ba-38f0-95af-fae7774336bf',
    'Future Nostalgia': 'aa366795-92d7-4d67-91fa-6741f82a4858', 'SOS': '1646286a-d0ad-4288-bfab-34b0fb7b22c1',
    'Hot Pink': '88e46272-f172-42ad-ae4a-6df5dbfb5ae0', 'After Hours': '78570bea-2a26-467c-a3db-c52723ceb394',
    "Harry's House": 'd712ba0e-25fa-4c03-aecd-ec0c100deba5', 'Wolfgang Amadeus Phoenix': '32304f6e-5b80-3818-a66b-47f09efff0d9',
    'channel ORANGE': 'f8f4167d-897c-4b25-a171-638374d1dfa4',
    'IGOR': '0f1b9e07-b38b-4bba-9794-55e0924d7177', 'The Velvet Underground & Nico': '5cbd9d7b-597a-3c5e-bfd1-c2b364215560',
    'Golden Hour': '56713bde-f9de-4097-bbe3-41d9d7af32c4', 'Life in Cartoon Motion': '7b429dae-00d0-3e2e-a2a4-f88c88bd1f69',
    'Homogenic': '810272e0-aef1-3d85-b2d3-e512e87fc38c', 'Hounds of Love': '017f2a37-a78f-3578-9611-fa40408e5d90',
    'Parallel Lines': '0c1a4d70-5926-3ae8-aa25-466fe65639fe',
    "Sgt. Pepper's Lonely Hearts Club Band": '9f7a4c28-8fa2-3113-929c-c47a9f7982c3',
    'Dookie': '314cffd4-daa5-3337-85e5-e54165a96113',
    'Loud': '7c6de97d-bf6a-4793-82f5-f142baed33e6', '+': '05ce100c-eddf-4967-8d7e-33fc0883fe39',
    '×': 'c24e5416-cd2e-4cff-851b-5faa78db98a2', '÷': 'e05f9927-e24b-41c5-928d-d0e008a12444',
    '=': '51182052-d6d4-49a0-bd87-a88cdb211bed',
    'Lover': '30e9785b-7b50-4d29-b3d1-96fb55e3397f', 'Happier Than Ever': '3ac5236a-3bd8-44c6-ab60-69b013594ae6',
    'Evolve': '8341c952-694d-4866-870e-df48c9e10f17', 'SOUR': '2ae2e504-7116-4b4f-b632-9748bb18ccd2',
    'Supernatural': '70e23797-9da2-33bb-be6f-a85e7b581b69', 'Hotel California': '836f349a-0434-3e8b-a0bc-261f77a9f99c',
    'Off the Wall': 'ee749c63-5699-38e0-b565-7e84414648d9', 'Bad': 'a5711a77-42d1-3f4c-830c-e27a96f0800f',
    'Dangerous': 'd6b52521-0dfa-390f-970f-790174c22752',
}


def _root():
    import os
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _download(path, url, headers=None, params=None):
    """Fetch url once into path (an image, written atomically; a page that is not an image is refused), pausing a second after a
    download. Returns path, or None offline or on any failure."""
    import io, os, tempfile, time, urllib.request
    from PIL import Image
    if os.path.isfile(path): return path
    os.makedirs(os.path.dirname(path), exist_ok=True)
    req = urllib.request.Request(url, headers={'User-Agent': 'm1plus-manual/1.0', **(headers or {})})
    try:
        data = urllib.request.urlopen(req, timeout=30).read()
        Image.open(io.BytesIO(data)).load()
    except (OSError, ValueError):
        return None
    # Several shot workers can miss the same cache entry before any of them publishes it.
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, 'wb') as f: f.write(data)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
    time.sleep(1)
    return path


def cover_file(album):
    """The album's front cover (500 px JPEG) from the Cover Art Archive, cached in work/manual/covers/; None if unknown or offline."""
    import os
    mbid = COVER_MBID.get(album)
    if not mbid: return None
    return _download(os.path.join(_root(), 'work/manual/covers', mbid + '.jpg'), f'https://coverartarchive.org/release-group/{mbid}/front-500')


# Real show, book and station art, cached in work/manual/art/. Podcasts: the iTunes Search API's artworkUrl600 for (search term,
# collection name); books: the LibriVox cover on archive.org; stations: the logo from the station's own site (radio-browser.info's favicon field)
PODCAST_ART = {
    'radiolab': ('Radiolab', 'Radiolab'), '99pi': ('99% Invisible', '99% Invisible'), 'hardcore': ('Hardcore History', "Dan Carlin's Hardcore History"),
    'planetmoney': ('Planet Money', 'Planet Money'), 'sysk': ('Stuff You Should Know', 'Stuff You Should Know'),
    'tal': ('This American Life', 'This American Life'), 'freak': ('Freakonomics Radio', 'Freakonomics Radio'),
}
BOOK_ART = {   # LibriVox catalogue titles
    'Pride and Prejudice': 'https://archive.org/download/pride_and_prejudice_librivox/Pride_Prejudice_1104.jpg',
    "Alice's Adventures in Wonderland": 'https://archive.org/download/alice_in_wonderland_librivox/Alice_in_Wonderland.jpg',
    'Moby-Dick': 'https://archive.org/download/moby_dick_librivox/Moby_Dick_1002.jpg',
    'Treasure Island': 'https://archive.org/download/treasureisland_librivox/treasure_island_1.jpg',
    'Frankenstein': 'https://archive.org/download/frankenstein_shelley/Frankenstein_1109.jpg',
    'The Adventures of Sherlock Holmes': 'https://www.archive.org/download/LibrivoxCdCoverArt4/Adventures_of_Sherlock_Holmes_1003.jpg',
    'The Odyssey (Butler translation)': 'https://www.archive.org/download/librivox_cd_covers/odyssey.jpg',
}
STATION_ART = {
    'BBC Radio 3': 'https://cdn-radiotime-logos.tunein.com/s24941q.png',
    'Radio Paradise': 'https://radioparadise.com/apple-touch-icon.png',
    'FIP': 'https://upload.wikimedia.org/wikipedia/commons/thumb/1/16/FIP_logo_2021.svg/960px-FIP_logo_2021.svg.png',
    'SWR3': 'https://swr3.de/assets/swr3/icons/apple-touch-icon.png',
    'Triple J': 'https://live-production.wcms.abc-cdn.net.au/c170c3d8b69f13bf43865be27b027687',
    'SomaFM Groove Salad': 'https://somafm.com/img3/groovesalad-400.jpg',
}


def _podcast_url(term, name):
    import json, urllib.parse, urllib.request
    q = urllib.parse.urlencode({'media': 'podcast', 'limit': 5, 'term': term})
    req = urllib.request.Request('https://itunes.apple.com/search?' + q, headers={'User-Agent': 'm1plus-manual/1.0'})
    try:
        for r in json.load(urllib.request.urlopen(req, timeout=30))['results']:
            if r.get('collectionName') == name: return r['artworkUrl600']
    except (OSError, ValueError, KeyError):
        pass
    return None


def artist_photo(name):
    """The artist's photo (Deezer's picture_xl, the source Find Artist Photo searches) as a square RGB image, cached in
    work/manual/art/; None offline."""
    import json, os, re, urllib.parse, urllib.request
    from PIL import Image
    path = os.path.join(_root(), 'work/manual/art', f'artist-{re.sub("[^a-z0-9]+", "-", name.lower()) if name.isascii() else name}.img')
    if not os.path.isfile(path):
        try:
            req = urllib.request.Request('https://api.deezer.com/search/artist?q=' + urllib.parse.quote(name), headers={'User-Agent': 'm1plus-manual/1.0'})
            hits = json.load(urllib.request.urlopen(req, timeout=30)).get('data') or []
        except (OSError, ValueError):
            return None
        hit = next((h for h in hits if h.get('name', '').lower() == name.lower()), hits[0] if hits else None)
        if not hit or not _download(path, hit['picture_xl']): return None
    return Image.open(path).convert('RGB')


def art_image(kind, key):
    """The real art as a square RGB image (kind 'podcast', 'book' or 'station'; transparent logos go on white, a wider one is cropped
    to its middle); None if the key is unknown or the download failed, so the caller keeps its drawing."""
    import os, re
    from PIL import Image
    path = os.path.join(_root(), 'work/manual/art', f'{kind}-{re.sub("[^a-z0-9]+", "-", key.lower())}.img')
    if not os.path.isfile(path):
        if kind == 'podcast': url = _podcast_url(*PODCAST_ART[key]) if key in PODCAST_ART else None
        else: url = {'book': BOOK_ART, 'station': STATION_ART}[kind].get(key)
        if not url or not _download(path, url): return None
    im = Image.open(path).convert('RGBA')
    flat = Image.new('RGBA', im.size, (255, 255, 255, 255)); flat.alpha_composite(im)
    w, h = flat.size; n = min(w, h)
    return flat.crop(((w - n) // 2, (h - n) // 2, (w - n) // 2 + n, (h - n) // 2 + n)).convert('RGB')


def media_cover(kind, key):
    """A book or podcast cover, with the same stand-in on every page if the download fails."""
    im = art_image(kind, key)
    if im is not None: return im
    from preview_icons import sample_cover
    colours = ((62, 115, 162), (177, 87, 68), (48, 134, 121), (130, 88, 153), (187, 137, 61))
    return sample_cover(colours[sum(key.encode()) % len(colours)], 600).convert('RGB')


def cover_by_rgb():
    """{cover rgb: album}: the previews key their stand-in covers by colour, so a colour names its album."""
    return {a[4]: a[0] for a in ALBUMS + PINK_FLOYD_MORE + COLDPLAY_MORE + MORE}
