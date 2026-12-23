/* NetEase login QR encoder (patch/necode.c; docs/modules/netease.md). */
#pragma once

#define NEQR_SIDE 37 /* QR Model 2, version 5 */
#define NEQR_BYTES 172 /* (37 * 37 + 7) / 8 */
#define NEQR_MAX 106 /* bytes of byte-mode data in 5-L */

/* Encodes text as a fixed version 5-L byte-mode QR symbol with the least-penalty mask (0..7). bits receives NEQR_BYTES bytes, row by row, MSB-first;
 * returns NEQR_SIDE, or 0 when text or bits is NULL or text is longer than NEQR_MAX bytes. */
int neqr_make(const char *text, unsigned char *bits);
