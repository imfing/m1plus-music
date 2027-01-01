/* Autoplay (patch/autoplay.c): the last song of the queue brings similar songs, so the queue goes on. One state and one
 * source per kind of server (patch/tdauto.c, patch/sbauto.c). UI thread, but for ap_on_load. */
#pragma once

#define AP_ID 64 /* a server's song id, the NUL included */
#define AP_ADD 20 /* songs added at a time: the next lot comes from the last of them, so the music may move on */

typedef struct {
    unsigned char loaded, on;
    unsigned char stopped; /* the user ended the queue (Clear): nothing is added until another queue is loaded */
    char asked[AP_ID]; /* the last song whose similar songs were asked for */
    char done[AP_ID]; /* the last song that is dealt with: its songs are in the queue, or it has nothing */
} ap_state_t;

enum { AP_WAIT, AP_NONE, AP_ADDED }; /* more's answer; AP_WAIT: asked again at the next tick */

typedef struct {
    const char *file;
    char dflt; /* set_read's default, the character of a switch that was never set */
    const char *(*rec_id)(void *rec); /* a queue record's song id, "" when it is not this source's */
    int (*more)(ap_state_t *ap, const char *id, void *q, unsigned size); /* similar songs of id to the queue's end */
} ap_src_t;

int ap_get(ap_state_t *ap, const ap_src_t *src);
int ap_set(ap_state_t *ap, const ap_src_t *src, int on);
void ap_stop(ap_state_t *ap, int stop);
void ap_on_load(ap_state_t *ap);
int ap_queued(const ap_src_t *src, void *q, unsigned size, const char *id);
/* Rows at the queue's end: 1 when they are in it. The deque stays the caller's. */
int ap_append(void *rows);
/* Once a second while a song plays: 1 when songs were added to the queue's end. */
int ap_tick(ap_state_t *ap, const ap_src_t *src);
