# List gestures

**Sources:** `patch/scroll.c`, `tools/pod.py` (`patch_scroll`), `SCROLL_PINS` in `tools/pod_pins.py`.
A swipe on a list must never play the song under the finger, and a touch on a list that is still coasting must stop it
and press nothing. This covers stock `scroll_view` lists only; LVGL pages handle their own touches
([lvgl-lists](lvgl-lists.md#touch)). The fix is one data word in AWTK's input path, not a code hook.

## Stock behaviour

- Pointer events go to the window, which dispatches to each widget: an optional before-children slot (zero in stock),
  then the **children first**, then the widget's own handler.
- A `list_item` grabs its gesture on DOWN, cancels on a MOVE of 11 px or more, and on UP clicks if still pressed, with
  no position check. `EVT_POINTER_DOWN_ABORT` clears the press.
- A `scroll_view` marks a drag on a MOVE of 10 px or more along a slidable axis and only then aborts its children.
  **The abort is never sent from UP**, and UP reaches it after its rows.

Two holes follow:

1. A gesture without such a MOVE (a quick flick with sparse samples, or DOWN and UP only) reaches the row's UP still
   pressed: a song starts while the list flings.
2. Nothing in DOWN looks at the running scroll animator: a touch on a coasting list presses the row and the tap clicks.

## The fix

The scroll_view vtable's before-children slot is set to `m1plus_scroll_event` (`demo_diff` allows exactly this word):

- **DOWN on a coasting list** (not `snap_to_page`): stop the animator, run stock's end handler, let the scroll_view
  take the press and keep it from the rows.
- **UP after a late drag** (not yet dragged, released 10 px or more away along a slidable axis): send stock's abort
  before the rows see the UP. The fling is unchanged.
- Everything else passes. Only slidable axes count, so a horizontal slider in a vertical list is not aborted.

## Safety

- `SCROLL_PINS` must all match or the build refuses, and the slot must be zero.
- UI thread, input path only: never at boot, in paint or in a timer. No allocation, log or syscall on the hot path.
- The kill switch is read once, when first needed, and the hook is then a no-op for the session.

## Limits

- Any scroll animation counts as a coast, including a programmatic scroll: tap again.
- A swipe starting on a button inside a row is aborted like any swipe; a plain tap still clicks it.
