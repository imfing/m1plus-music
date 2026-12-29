# Sleep Timer

**Sources:** `patch/sleeptimer.c`, `patch/lvset.c` (page), `tools/pod_pages.py` (`SLEEP_PAGE`),
`SLEEPTIMER_PINS` in `tools/pod_pins.py`.

Our Sleep Timer page replaces the two routes to stock's Power page (`powermanager_page`, `view_sleep`): Now
Playing's More sheet ([playmore](playmore.md)) and the Control Center tile ([pulldown](pulldown.md)). There is no
Settings row. It writes stock's state words as stock's handlers do, saves nothing, has no hook and nothing
boot-reachable. Stock's page stays under All System Settings and shows the same state.

## The page

One card of seven check rows (Off, 15 / 30 / 45 minutes, 1 / 1.5 / 2 hours), a note, and a **Time Left** row
(`H:MM`, rounded up) shown only while a timer runs, refreshed while the page is in front.

- **Which row is checked** (`st_choice`): a row picked here stays checked while the word only counts down; a
  higher value or 0 forgets the pick. Without a pick, only an exact match is checked. A lower time set on stock's
  page cannot be told from the countdown and keeps the old check.
- Stock's Spanish title does not fit, so `pod_i18n.STOCK_FIX` shortens `powerm_sleep`.
- Opened with `pd_open_own`: a window in front is left alone, one in the stack is restacked.
- While a timer runs, the status bar shows a moon icon ([lineout](lineout.md#sleep-timer-icon)) and the tile
  lights ([pulldown](pulldown.md#tiles-of-ours)).

## Stock state and handlers

`sleepflag` (byte `0xa0a1b4`) is the switch, `sleep_time` (word `0xa0a1b0`) the seconds left. Nothing is saved:
a reboot clears the timer.

| Stock handler | does |
|---|---|
| switch click | byte ^= 1, word 0 |
| Back (and the Now Playing button) | word = the hour and minute selectors, whatever the byte is |
| countdown (`to_poweroptions`) | byte and word nonzero: word -= 1 per tick; at 0 the byte is cleared and `poweroff_page` opens. Runs while playing too |

`st_set` repeats these stores: Off is the switch; a time from Off is the switch then Back's store; from a running
timer it is the store alone, so choosing the current time restarts it. All our times fit stock's selectors
(maximum 3:59).
