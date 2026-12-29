# Language

**Sources:** `patch/language.c`, `tools/pod_pages.py` (`LANGUAGE_PAGE`), `LANGUAGE_PINS`.

Settings > General > Language is our picker for stock's UI language: a value row (the loaded language's own name)
opening one card of 13 check rows. The state is stock's; stock's `language_page` stays under All System Settings
and shows the same.

## Stock behaviour we rely on

- The word `language`: 0..12 = simplified, traditional, English, Japanese, Korean, French, German, Spanish,
  Italian, Thai, Polish, Russian, Ukrainian, from `[SYSSET] LANGUAGE` with no clamp. A missing key also sets the
  first-run flag.
- `switch_language` loads the locale for 1..12; anything else loads `zh_CN`. `lang_get` likewise answers 0.
- The row keys `lan_*` hold each language's own name in every table.
- Stock's row handler: nothing if unchanged; else store, `write_int_config`, `switch_language` (re-translates
  open windows; our CJK forms follow `EVT_LOCALE_CHANGED`, [fonts](fonts.md), [i18n](i18n.md)), set
  `change_lanflag` 1 and `homemenu_changeflag` 2 (Home rebuilds its menu), `navigator_back_to_home()`.

## What ours does

`lang_set` repeats exactly that, without the stock page's image marks (pinned, compared with stock's handler in
the emulator). It ends on Home, so nothing of ours needs a refresh; the row and picker re-read the word on every
return to the front.

Texts are stock keys: the title is `system_language`, the rows use `pod_pages.StockText`, because `English` is
also a key of ours and `key_for` would pick that one.
