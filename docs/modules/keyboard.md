# Keyboard

**Sources:** `patch/lvkb.c` + `patch/lvgl/lvkb.c` (LVGL keyboard), `patch/keyboard.c`, `patch/keyboard.h` (AWTK keyboard
for Tidal Search, settings, shared constants); `build_keyboard_page` and `keyboard_pad_widgets` in `tools/pod_ui.py`,
`tools/pod_keyboard.py`.

Our own on-screen keyboard replaces stock's T9 popup (laid out 640 px wide in a 320 px popup) wherever we use it, and
types English, French (AZERTY) and Chinese. LVGL pages embed the pure-LVGL keyboard (`lvkb_*`): iOS layout,
Dark/Light, long-press accent strip, spacebar caret trackpad, delete repeat and Pinyin candidates. The AWTK keyboard
remains only for Tidal Search, whose stock page hosts its pad ([tidalkb](tidalkb.md)). No hook, no new import, no
thread.

## Behaviour

Both keyboards behave alike; geometry and timings are in `patch/keyboard.h` and `patch/lvgl/lvkb.c`.

- **Pages:** lowercase, uppercase, 123 and #+=. Every printable ASCII character is typeable.
- **Shift** is one-shot: an empty field starts on capitals, the first letter returns to lowercase. Space is ignored at
  the start and after a space (except in password or literal fields).
- **Caps lock:** a second tap on shift within `KB_CAPS_MS` locks capitals. A tap on shift, the language key, a text the
  page sets or a new keyboard ends it.
- A char key types when the finger lifts on it. Delete acts on touch down and repeats while held.
- **Gap rule:** a touch on the pad that hits no key goes to the nearest key, as on an iPhone, so every key's touch area
  fills the gaps and margins (on the device 6% of taps missed, all in 1 to 4 px gaps). `nearest_key` in
  `tools/pod_keyboard.py` is the model.
- **Caret:** letters, candidates and delete act at the caret. A tap in the field puts it at the nearest character
  boundary. Holding space (`KB_ACC_MS`) makes the pad a trackpad until the finger lifts, and types no space. There is
  no magnifier or drag in the field: nothing can be drawn above the finger at the top of the window.
- **Long-press accents** (English and French letter pages): holding a key with accents shows a strip of variants, French
  first (`KB_ACCENTS`); slide to pick, lift to type. A quick tap types the letter once.
- A field takes `KB_MAX` (63) bytes unless the caller asks for more (`KB_MAX_LONG` 255 for feed and stream addresses).
  Text is cut only between characters.

## Keyboards setting and the language key

Three switches in Settings > General > Keyboards: English (`/mnt/data/m1plus/keyboard-english`, `0` = off, default on),
French (`keyboard-french`) and Chinese (Pinyin) (`keyboard-pinyin`) (`1` = on, default off). The last one on cannot be
turned off ([settings](settings.md)).

- With more than one on, a language key cycles EN, FR, 中 and shows the next one. With one, there is no key.
- The Chinese layer is offered only when `gpinyin.dat` exists; if the engine will not open it leaves the cycle. With no
  layer left the keyboard is English.
- The last chosen layer is saved in `keyboard-last` (`0` English, `1` Chinese, `2` French). A saved layer that is off
  starts the first one on and the file is removed.
- A password field has one letter layer, English or French when English is off; it never removes `keyboard-last`.

## The Chinese layer

Lowercase only, no shift (the pinyin separator `'` takes its place), ASCII punctuation. The engine opens when the layer
is first used and closes with the page.

- Letters build a pinyin string (at most 39); nothing enters the field while composing. A candidate strip above the pad
  shows the syllable breaks and scrollable candidates.
- Taking a candidate fixes its text and searches the rest of the pinyin fresh; the engine's fixed prefix and context are
  dropped on purpose, so delete and the strip have one simple state.
- Space commits candidate 0; unreadable letters are committed as typed. Search does the same first, so it never loses
  what was typed. Back cancels. 123 and the language key flush first.
- Delete removes pinyin letters first, then text.
- After a commit the strip offers predictions from the last Chinese characters; the first delete hides them and deletes
  a character.

## API

### LVGL pages

A page embeds the keyboard by filling an `lvk_cfg` with `lvkb_config` and uses `lvkb_text`, `lvkb_set_text`,
`lvkb_show`, `lvkb_shown` (`patch/lvhost.h`). `lvkb_prompt_open` (`patch/lvkb.c`) is the one-field page for a name: Done
with a non-empty trimmed text closes the page, then calls back; Back closes without a call.

| Flag | Effect |
|---|---|
| `KB_PASSWORD` | masked, one letter layer, starts lowercase, spaces typed anywhere, text untrimmed, `KB_PASS_MAX` (127) bytes |
| `KB_LITERAL` | plain text, capital start, clear button, spaces typed as pressed |
| `LVK_NOMASK` | with `KB_PASSWORD`: its layer and case rules, the text shown (a URL, a revealed password) |

Callers: [search](search.md), [radio](radio.md), [podcasts](podcasts.md), audiobooks, [peq](peq.md),
[playlists](playlists.md), [wifi](wifi.md), Subsonic sign-in.

### In a stock page

`keyboard_attach` (`patch/keyboard.h`) puts the pad on an AWTK window's own widgets (`keyboard_pad_widgets()`), found by
name. One keyboard at a time; `keyboard_detach` on the page's destroy. `on_change` runs at every refresh (the caller
ignores a repeat) and does not include a candidate being composed.

Stock behaviour the AWTK keyboard relies on:

- A button's own `on_event` emits `EVT_CLICK` before `widget_on` handlers see the pointer up, so the accent strip
  suppresses the click and commits on the lift only.
- Stock's hit test skips an insensitive parent, so the field must stay sensitive.
- Space lies on the top of stock's swipe-up-to-Home zone, where a press gets no moves; the trackpad clears
  `BEFORE_PRESS_Y` so moves arrive and the lift is no Home swipe.
- Stock queues only a few events per tick and drops the rest, and `widget_measure_text` walks the glyph cache, so a
  trackpad move must measure no text.
- A button grabs its touch itself; the pad does not, so a gap touch that opens the accent strip grabs explicitly.

## Pinyin engine

Stock's Google Pinyin engine (AOSP PinyinIME), with the dictionary stock ships. Pins: `PINYIN_PINS`;
[addresses](addresses.md#pinyin-engine).

- **The dictionary** `/release/assets/default/raw/data/gpinyin.dat` is stock's and nothing names it, so it is opened in
  place (both the system and the user path are required). `tools/mod_space.py` must never remove it.
- **Lifetime:** the C entry points work over one global engine. It is open only while a keyboard is on the Chinese layer
  or a page holds it (`pinyin_hold` / `pinyin_release`), about 1 MB.
- **Stock's own Chinese input stays dead.** After any stock keyboard was shown the global holds a dead object, which is
  closed before opening ours. Stock asks for `/usr/dict_pinyin.dat`, which the rootfs lacks; shipping it would wake
  stock's input for 1 MB of rootfs: not done.
- Predictions use `get_predicts` (a member call, no C entry point). Candidates are UTF-16.
- Jianpin, syllable plus initials and whole sentences work. **No fuzzy matching** and **no learning**, so nothing is
  re-ranked or saved.

### Hanzi to pinyin

For library search ("zjl" finds 周杰伦) the same dictionary gives each character's readings. **Never call
`get_splids_for_hanzi` for a character without the `get_lemma_id` check**: it dereferences its binary-search result and
crashes (Latin and fullwidth letters, rare characters, unassigned code points). The engine must be open. Used by
[search](search.md).

## Limits

- No number row, no accents on the Chinese layer or symbol pages, no fullwidth punctuation, no Korean or Japanese
  layers.
- Stock's T9 popups in other stock windows are unchanged.
