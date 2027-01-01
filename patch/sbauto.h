/* Subsonic Autoplay (patch/sbauto.c; docs/modules/subsonic.md "Autoplay"), as TIDAL's (patch/tdapi.h). tick: once a
 * second while a Subsonic song plays; 1 when songs were added to the queue's end. stop: the user ended the queue there
 * (1), or took that back (0); on_load: another queue is loaded. */
#pragma once

int sb_autoplay_get(void);
int sb_autoplay_set(int on);
void sb_autoplay_stop(int stop);
void sb_autoplay_on_load(void);
int sb_autoplay_tick(void);
