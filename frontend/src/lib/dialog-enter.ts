import type { KeyboardEvent } from 'react';

// Input types where Enter means "submit" (not checkboxes, files, colour pickers).
const TEXT_INPUTS = new Set(['text', 'email', 'number', 'password', 'search', 'url', 'tel', 'date', 'datetime-local', 'time', 'month', 'week']);

/**
 * Enter in a dialog's text field runs the dialog's primary action: the
 * enabled `<Button type="submit">` inside it (the convention for a dialog's
 * main button). Dialogs that are real `<form>`s submit natively and are left
 * alone, as are textareas, rich-text editors, comboboxes / command lists
 * (their Enter picks an item) and IME composition. A destructive dialog has
 * no `type="submit"` button, so Enter never deletes.
 */
export function submitOnEnter(e: KeyboardEvent<HTMLElement>): void {
    if (e.key !== 'Enter' || e.shiftKey || e.altKey || e.ctrlKey || e.metaKey || e.defaultPrevented) return;
    if (e.nativeEvent.isComposing) return;
    const target = e.target as HTMLElement;
    if (!(target instanceof HTMLInputElement) || !TEXT_INPUTS.has(target.type) || target.form) return;
    if (target.getAttribute('role') === 'combobox' || target.closest('[cmdk-root],[role="listbox"]')) return;
    const buttons = e.currentTarget.querySelectorAll<HTMLButtonElement>('button[type="submit"]');
    const primary = buttons[buttons.length - 1];
    if (!primary || primary.disabled || primary.form) return;
    e.preventDefault();
    primary.click();
}
