# Equalizer & Audio

Turn up the bass or treble with one drag, choose a preset or download your headphones' correction from [AutoEq](https://autoeq.app), and edit every band when you want to. Each output remembers its own EQ.

## Equalizer overview

Open **Settings → Playback → EQ** (or use the Equalizer shortcut in Control Center or on the Volume page).

- **Per-output memory:** **Headphones**, **Line Out** and **USB DAC** each remember their own EQ state (on/off and chosen preset) and switch automatically when you plug or unplug outputs. The grey subtitle under the switch names the output currently being configured.
- **Bit-perfect bypass:** When the EQ switch is off, audio passes untouched. When on, **EQ** appears next to the volume in the status bar. EQ works at every PCM sample rate on every output; DSD plays without EQ.

<!-- shots: eq-page, eq-bands, eq-autoeq:AutoEq Preset Download | From left: Bass and Treble on top of a preset, the band sliders, and downloading a headphone curve from AutoEq. -->

## Bass and Treble

Drag **Bass** or **Treble** from **−12 dB to +12 dB** in 0.5 dB steps. For a finer setting tap **−** or **+** (0.1 dB, hold to go on), or tap the value to type it. The arrow beside a value takes it back to 0. The sound and the curve follow. With the EQ switched off, both are grey. Both work on top of any preset, stay when you choose another one and are not saved in preset files. In the curve, the thin grey line is the preset alone.

## Presets

Tap **Preset** and choose; the list opens at the checked one, which is what plays.

- **My Presets:** **Custom**, which holds your own bands, and every preset file on the card.
- **Built-in:** **Flat** and eight genre curves.
- **New Preset:** Name it, then set its bands.
- **Rename or delete:** Touch and hold one of your preset files.

### Download headphone corrections from AutoEq

1. Connect to Wi-Fi and open **Settings → Playback → EQ → Preset → Download from AutoEq**.
2. Search the AutoEq database by headphone or IEM model name.
3. Tap a result to save its correction to the card and use it.

### Import your own files

Copy [Equalizer APO](https://sourceforge.net/projects/equalizerapo/) / AutoEq parametric `.txt` files into the `EQ/` folder on the microSD card (up to **64 files** of up to **64 bands** each, supporting `Preamp`, `Channel` and `Filter` lines with peak and shelf filters).

## Edit Bands

Tap the curve or **Edit Bands**.

- **Sliders:** Drag anywhere inside a band's column to set it from **−12 dB to +12 dB**; the curve and the sound follow. With more than ten bands, **<** and **>** at the top show the others.
- **Bands:** The same bands as a list. Tap one to change its **type** (peak or shelf), **frequency**, **gain** or **Q**, or to delete it; tap a value to type it. **Add Band** adds another, up to 64.
- **Preamp:** Leave on **Auto** (lowers the level by the largest boost to prevent clipping) or set a fixed cut.
- **Save as New Preset:** Keeps the bands as a preset file in `EQ/` on the card.

A changed built-in curve becomes **Custom** and is kept at once; **Reset** makes Custom flat again. A changed preset file plays at once, but the file itself changes only when you save: leaving the editor or choosing another preset asks whether to **Save**, **Save As** or **Don't Save**.

## Sound and output settings

Open **Settings → Playback → Playback Settings** for **Volume & Sound** and **Output** controls:

| Setting | What it does |
|---|---|
| **Gain** | Switch **Low** or **High** gain (unavailable on Line Out). |
| **Max Volume** | Cap volume from 0 to 100. Hardware keys stop at this limit, and a higher current volume is lowered immediately. |
| **Default Volume** | Set the startup volume, or turn on **Volume Memory** to restore your last level instead. |
| **ReplayGain** | Apply loudness normalization by **Off**, **Track** or **Album**. |
| **Channel Balance** | Shift left/right stereo balance (not applied to Line Out or USB audio). |
| **Mono Audio** | Mix both stereo channels equally on every output, even with EQ off. |
| **Crossfeed** | Choose **Off**, **Low**, **Medium** or **High** to blend a subtle amount of each channel into the opposite ear for a natural speaker-like stage (for headphones and Bluetooth; not applied to Line Out, USB DAC or DSD). |
| **Digital Filter** | Choose the DAC's reconstruction filter. |
| **DSD Output Mode** | Choose **D2P**, **DoP** or **Native**. On a USB DAC, changing this restarts the track at the current position. |
| **USB Mode & USB Volume** | Configure USB DAC/storage mode and choose **Fixed** or **Variable** USB volume. |
| **Digital Output** | Turns the digital output on or off. |
