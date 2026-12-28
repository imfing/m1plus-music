# Equalizer

[User guide](guide.md) · [Settings](settings-guide.md) · [Features](features-guide.md)

**Settings → Playback → EQ** opens the Equalizer. Its switch turns the EQ on or off; when off,
the EQ does not alter playback. The EQ works at every sample rate and on every output; DSD plays
without it.
While the switch is on, the status bar shows **EQ** after the volume.

Headphones, Line Out and a USB DAC each keep their own EQ (on or off, and what plays), and it
switches by itself when the output changes. The grey line under the switch names the output you
are setting.

## Bass and Treble

Open **Settings → Playback → EQ** and drag **Bass** or **Treble** (±12 dB in 0.5 dB steps). For a finer
setting tap **−** or **+** (0.1 dB, hold to go on), or tap the value to type it. The sound and the
curve follow. Both work on top of any preset and stay when you choose another one; with the EQ
switched off they are grey.

## Choose a preset

Tap **Preset**, then a preset; the check marks the one that plays, and the list opens there.

- **My Presets:** Custom, which holds your own bands, and the preset files on the card.
- **Built-in:** Flat and eight genre curves.
- **Download from AutoEq:** with Wi-Fi, search the AutoEq database for your headphones; tap a result
  to save its correction and use it.
- **New Preset:** name it, then set its bands.

Touch and hold one of your preset files to rename or delete it.

Presets are Equalizer APO / AutoEq parametric `.txt` files in the `EQ` folder on the card (up to
64 files of up to 64 bands each; `Preamp`, `Channel` and `Filter` lines with peak and shelf filters), so you can also copy your
own there.

## Edit the bands

Tap the curve or **Edit Bands**. The bright curve is what you hear; with Bass or Treble set, the grey
one under it is the preset alone.

- **Sliders:** drag anywhere in a band's column (±12 dB in 0.5 dB steps). With more than ten bands, **<**
  and **>** at the top show the others.
- **Bands:** the same bands as a list. Tap one to change its type, frequency, gain or Q (tap a value
  to type it), or to delete it. **Add Band** adds another, up to 64.
- **Preamp:** **Auto** lowers the level by the largest boost to prevent distortion; or pick a fixed cut.
- **Save as New Preset** keeps the bands as a preset file. Bass and Treble are not in it: they stay as
  you set them, whatever the preset.

A changed built-in curve becomes **Custom** and is kept at once (**Reset** makes it flat). A changed
preset file plays at once, but the file changes only when you save: leaving the editor or choosing
another preset asks whether to **Save**, **Save As** or **Don't Save**.
