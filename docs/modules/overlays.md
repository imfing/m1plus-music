# Overlay screens

**Sources:** `patch/lvconfirm.c`, `patch/m1plus.c` (`pod_confirm_dialog`, `pod_scrim_push`), `tools/mod_overlays.py`,
`tools/mod_overlays_pins.txt`, `assets/overlays/`.
The confirm dialog (drawn by hook 57), and the asset restyle of the message dialogs and the power-off splash.

## Confirm dialog

Yes/no questions, ours and stock's, open stock's `dialog/confirminfo_dialog` with `navigator_to_with_context`. The
context is `{kind, ms, text[0x200], text2[0x200]}`; the text starts at +8. Only `CONFIRM_YES` (`0xa`) or the delete
kind's checked result acts; No or a failed dialog does nothing.

Hook 57 (`lvconfirm_init`) draws our card over that dialog: it wraps the message (a long one scrolls), hides stock's
buttons (names kept) and takes its labels from `lvconfirm_labels` (one use, the next dialog), else Cancel / OK. The
delete and overwrite kinds add a checkbox. A dialog opened by stock code gets the scrim too. Our questions before
something is deleted go through `lvconfirm_ask`, whose red button names the act.

**Stock's dialog is the fallback:** under the kill switch, for a kind the hook does not know, or when the font, memory
or a widget fails.

- `pod_confirm_dialog` puts a dim full-window view in the top main window before opening, and destroys it after; the
  status bar dims with it (`m1_bar_scrim`). If the view fails, the dialog opens without it.
- In the fallback, **kind 5** gives wrapped text and **kind 1** scrolls one line, so kind 1 must not be used for a long
  message.

## Message dialogs and the power-off splash (assets)

The step runs after `mod_polish`, with assets only (no new or renamed widget). It copies committed PNGs, refuses any
file that is not the pinned stock one and keeps mode and pixel sizes.

- `msginfo_bg`, `confirminfo_bg` and the black bordered dialogs (`CARD_DIALOGS`) are translucent glass cards; the
  stock buttons over them are made transparent. `btscan_dialog` is left.
- A dialog opened over the More sheet would show it through, so the sheet closes first ([playmore](playmore.md)).
- Stock's kind-5 message label gets side padding (`edit_confirm_label`); `test/pod/i18n.py` checks every such message
  still fits three lines in all languages.
- **Power-off splash** (`ui/poweroff_page.bin`, the page is stock): the boot splash raster; an imported card logo
  replaces it at run time ([boot](boot.md#card-logo)).
