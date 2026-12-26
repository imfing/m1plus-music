/* Shared Liquid Glass confirmation dialog (patch/lvconfirm.c, payload hook 57 on dialog_confirminfo_dialog_init).
 *
 * Copyright (c) 2026 Xin. MIT licence (see LICENSE).
 */
#pragma once

/* One-shot button labels and destructive-accent hint for the next dialog/confirminfo_dialog open.
 * Either label may be NULL to keep the default translated "No" / "Yes". Consumed on open. */
void lvconfirm_labels(const char *left, const char *right, int destructive);
