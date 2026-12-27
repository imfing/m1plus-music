#pragma once
/* patch/textgamma.c: the text coverage gamma of the default font (docs/modules/fonts.md "Coverage gamma"). */
int tg_get_glyph(unsigned char *f, unsigned ch, unsigned size, unsigned char *out);
int tg_stb_slot(const unsigned char *f);
int tg_on(const unsigned char *f); /* the gamma is on this font object */
void tg_apply(void *fm, unsigned char *f);
void tg_soften(int on); /* the Pod's softer gamma while it is in front */
void tg_flush(void); /* empty AWTK and LVGL glyph caches after a Light/Dark gamma change */
