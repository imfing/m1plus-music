/* Shared Liquid Glass confirmation dialog (patch/lvconfirm.c, payload hook 57 on dialog_confirminfo_dialog_init).
 */
#pragma once

/* One-shot button labels and destructive-accent hint for the next dialog/confirminfo_dialog open.
 * Either label may be NULL to keep the default translated "No" / "Yes". Consumed on open. */
void lvconfirm_labels(const char *left, const char *right, int destructive);

/* A question before something is deleted: Cancel and the red `yes`, both texts translated by the caller. 1 for yes.
 * Modal: timers run meanwhile, so a page's rows may be other ones when it returns. */
int lvconfirm_ask(const char *text, const char *yes);
