/* M1+ Music Equalizer state and preset helpers (docs/modules/peq.md).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 *
 * UI lives in patch/lvpeq.c (LVGL). This file keeps preset listing, curve/name formatting,
 * state commit/record/delete/rename helpers, output-switch notification, and the stock
 * All Playback Settings Equalizer row entry (peq_open).
 */
#include "offsets.inc"
#include "stock.h"
#include "common.h"
#include "home.h"
#include "i18n.h"
#include "peq.h"
#include "peqpage.h"
#include "peqout.h"
#include "lvpeq.h"

#define PQ_DNAME 11 /* struct dirent (32-bit, MIPS o32): d_name at 11 */
#define PQ_PATH (sizeof(PEQ_DIR) + PEQ_NAME + 1)

/* A preset file: a name ending in .txt (any case), not a dot file, short enough to keep. */
static int pq_is_preset(const char *s) {
    unsigned n = strlen(s);
    return s[0] != '.' && n > 4 && n < PEQ_NAME && !strcasecmp(s + n - 4, ".txt");
}

/* The presets of PEQ_DIR, sorted by name (at most max kept); *total counts all. None while the card is out. */
int peq_list(char (*names)[PEQ_NAME], int max, int *total) {
    void *d;
    char *ent;
    int n = 0, all = 0;
    if (!m1_card_mounted() || !(d = opendir(PEQ_DIR))) {
        if (total) *total = 0;
        return 0;
    }
    while ((ent = readdir(d)) != (char *)0) {
        const char *s = ent + PQ_DNAME;
        int i;
        if (!pq_is_preset(s)) continue;
        ++all;
        for (i = n; i > 0 && strcasecmp(names[i - 1], s) > 0; --i)
            if (i < max) memcpy(names[i], names[i - 1], PEQ_NAME);
        if (i < max) {
            memcpy(names[i], s, strlen(s) + 1);
            if (n < max) ++n;
        }
    }
    closedir(d);
    if (total) *total = all;
    return n;
}

/* A preset's name as shown: the file name without its .txt. */
void peq_shown(char *out, unsigned size, const char *file) {
    unsigned n = strlen(file);
    n = n > 4 ? n - 4 : n;
    if (n >= size) n = size - 1;
    memcpy(out, file, n);
    out[n] = 0;
}

/* A curve's name as a translation key: Flat, Pop, ... Jazz, Custom. */
const char *peq_curve_key(int curve) {
    static const char *const key[PEQ_CURVES] = {"Flat",  "Pop",   "Rock",      "Dance", "Blues",
                                                "Metal", "Vocal", "Classical", "Jazz",  "Custom"};
    return key[curve >= 0 && curve < PEQ_CURVES ? curve : PEQ_FLAT];
}

/* Settings > Playback > EQ's value: the preset name or the 10-Band curve key. */
int peq_playing_name(char *buf, unsigned size) {
    peq_state s;
    const char *k;
    if (!size) return 0;
    if (peq_state_load(&s) && s.mode == PEQ_FILE && s.name[0]) {
        peq_shown(buf, size, s.name);
        return 1;
    }
    k = peq_curve_key(s.curve);
    if (strlen(k) >= size) return 0;
    memcpy(buf, k, strlen(k) + 1);
    return 1;
}

/* Flip stock's Equalizer flag, save [PLAYSET] EQFLAG, and notify the player. */
static void pq_set_flag(int on) {
    *(volatile unsigned char *)EQ_FLAG = (unsigned char)on;
    write_int_config(on, "PLAYSET", "EQFLAG");
    set_equalizer_value(*(volatile int *)EQ_MODE);
}

/* Save the record and tell the player (turning stock's Equalizer on if it was off). */
int peq_commit(const peq_state *s) {
    int ok = peq_state_save(s) == 0;
    if (!ok) {
        pod_toast(TR("Not saved"));
    } else {
        if (*(volatile unsigned char *)EQ_FLAG)
            set_equalizer_value(*(volatile int *)EQ_MODE);
        else
            pq_set_flag(1);
    }
    return ok;
}

/* Save the record and, when stock's Equalizer is on, tell the player (never switching it on). */
int peq_record(const peq_state *s) {
    int ok = peq_state_save(s) == 0;
    if (!ok)
        pod_toast(TR("Not saved"));
    else if (*(volatile unsigned char *)EQ_FLAG)
        set_equalizer_value(*(volatile int *)EQ_MODE);
    return ok;
}

/* Rename Preset: the record's file name follows when it is the preset that plays. */
void peq_renamed(const char *from, const char *to) {
    peq_state s;
    if (strlen(to) >= PEQ_NAME) return;
    if (!peqout_renamed(from, to)) pod_toast(TR("Not saved"));
    if (!peq_state_load(&s) || s.mode != PEQ_FILE || strcmp(s.name, from)) return;
    memset(s.name, 0, sizeof s.name);
    memcpy(s.name, to, strlen(to) + 1);
    if (peq_state_save(&s) != 0) pod_toast(TR("Not saved"));
}

/* Select a preset file from PEQ_DIR: parse, save record, notify player. */
int peq_select(const char *file) {
    char path[PQ_PATH];
    peq_state s;
    peq_error err;
    if (strlen(file) >= PEQ_NAME) return 0;
    snprintf(path, sizeof path, "%s/%s", PEQ_DIR, file);
    peq_state_load(&s);
    memset(s.name, 0, sizeof s.name);
    if (!peq_import_file(path, &s.preset, &err)) {
        pod_toast(TR("Cannot read this preset"));
        return 0;
    }
    s.mode = PEQ_FILE;
    memcpy(s.name, file, strlen(file) + 1);
    return peq_commit(&s);
}

/* Delete Preset: unlink file, update other outputs' slots, fall back to 10-Band Off if playing. */
int peq_delete(const char *file) {
    char path[PQ_PATH];
    peq_state s;
    if (strlen(file) >= PEQ_NAME) return 0;
    snprintf(path, sizeof path, "%s/%s", PEQ_DIR, file);
    if (unlink(path) != 0) return 0;
    if (!peqout_deleted(file)) pod_toast(TR("Not saved"));
    if (peq_state_load(&s) && s.mode == PEQ_FILE && !strcmp(s.name, file)) {
        s.mode = PEQ_TENBAND_MODE;
        memset(s.name, 0, sizeof s.name);
        if (peq_state_save(&s) != 0) pod_toast(TR("Not saved"));
        pq_set_flag(0);
    }
    return 1;
}

void peq_output_changed(void) { lvpeq_output_changed(); }

/* Stock All Playback Settings Equalizer row (pod_eq_site stub): open LVGL Equalizer. */
int peq_open(void) { return lvpeq_open() == 0; }
