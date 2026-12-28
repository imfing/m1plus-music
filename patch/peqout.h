/* Per-output EQ (patch/peqout.c, docs/modules/peq.md "Per-output EQ"): constants the payload and test/pod/peq.py share.
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 */
#pragma once
#include "peq.h"

enum { PO_HEADPHONES, PO_LINEOUT, PO_USB, PO_N }; /* the outputs that keep an EQ of their own */

#define PO_OUTPUT_FILE \
    "/mnt/data/m1plus/playback-eq-output" /* which output the playing record belongs to, and each output's Equalizer switch */
#define PO_MAGIC "M1PEQO1" /* 8 bytes with its NUL */

int peqout_current(void); /* the output now: PO_HEADPHONES (the jacks, and Bluetooth), PO_LINEOUT or PO_USB */
const char *peqout_key(
    int output); /* its translation key for the Equalizer page's grey line: "For Headphones", "For Line Out", "For USB DAC" */
int peqout_sync(
    int notify); /* the output changed since the last call: the playing record goes to the old output's slot and the new output's comes back; 1 when it switched. notify 1: the UI thread, and the player is told; 0: the caller starts the player next */
void peqout_tick(
    void); /* the status bar's timer: peqout_sync(1), then the open EQ page follows a switch by either thread */
void peqout_hold(
    void); /* the UI thread, around a read, change and write of the playing record: no switch until peqout_release (a peqout_sync does nothing and is tried again within a second) */
void peqout_release(void);
unsigned peqout_switches(
    void); /* the switches so far, by either thread: a record read with the output held is still the playing one while this is the same */
int peqout_owner(
    void); /* the output the playing record belongs to: peqout_current, but while a switch is due or has failed */
int peqout_failed(
    void); /* the output changed and the playing record could not follow: it is still peqout_owner's, and no change to it is meant for that one */
int peqout_renamed(
    const char *from,
    const char
        *to); /* a preset file was renamed: the output slots that name it follow; 0 when one could not be rewritten */
int peqout_deleted(
    const char *
        file); /* a preset file was deleted: the output slots that name it play their last curve with the switch off; 0 when one could not be rewritten */
void peq_output_changed(
    void); /* patch/peq_ui.c: the open EQ page reloads the record and redraws if peqout_switches moved since it read it */
