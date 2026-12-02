import type { KeyboardEvent } from 'react';

const NON_TEXT = new Set(['checkbox', 'radio', 'file', 'button', 'submit', 'reset', 'range', 'color']);

/**
 * onKeyDown for a dialog (or any container) whose fields aren't in a <form>:
 * Enter in a single-line text input runs `submit`, as it would in a form.
 * Pass `disabled` = the primary button's disabled state, so Enter can't do
 * what the button won't. Left alone: textareas and editors, checkboxes,
 * comboboxes and command palettes (their Enter picks an option), IME
 * composition, modified Enter, and anything a child already handled.
 */
export function submitOnEnter(submit: () => unknown, disabled = false) {
    return (e: KeyboardEvent) => {
        if (e.key !== 'Enter' || e.defaultPrevented || e.nativeEvent.isComposing) return;
        if (e.shiftKey || e.altKey || e.ctrlKey || e.metaKey) return;
        const t = e.target;
        if (!(t instanceof HTMLInputElement) || NON_TEXT.has(t.type)) return;
        if (t.closest('[cmdk-root], [role="combobox"], [role="listbox"]') || t.getAttribute('role') === 'combobox') return;
        e.preventDefault();
        if (!disabled) void submit();
    };
}
