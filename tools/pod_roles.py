"""The colour roles the asset builders share (docs/modules/ui-rules.md "Text and colour roles"): one name for each value that more than one page uses. The three
near-black rest fill (SURFACE_RGB: cards, fields, flat pills, tiles) is one value; a per-page constant names the role it takes, never repeats the literal."""
INK_RGB = '#FFFFFF'           # the ink of every label on black
SUB_RGB = '#AAAAAA'           # the secondary text grey of every page: sub lines, footers, values, keys, credits, headers
SURFACE_RGB = '#1C1C1E'       # the one near-black rest fill: Settings cards, the cache pill, keyboard and search fields, flat pills, a dialog button, the Library tiles' square, the dark ink on a light pill
SECTION_PX = 20               # a content section title (Songs' letters, the Podcasts sections, the Recently Played / Made for You shelf headings): 20 px INK_RGB
LINE_RGB = '#333333'          # a card's hairline, a flat pill pressed
