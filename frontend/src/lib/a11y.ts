import type { KeyboardEvent, MouseEvent } from 'react';

/**
 * Props that make a clickable row / card / div usable from the keyboard:
 * focusable, announced as a button, Enter or Space activates it. Keys
 * pressed on a control inside it (an action button, a link) are left to
 * that control.
 *
 *   <TableRow {...activate(() => open(row))} className="cursor-pointer">
 */
export function activate(onActivate: (e: MouseEvent | KeyboardEvent) => void) {
    return {
        role: 'button' as const,
        tabIndex: 0,
        onClick: onActivate,
        onKeyDown: (e: KeyboardEvent) => {
            if (e.target !== e.currentTarget) return;
            if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                onActivate(e);
            }
        },
    };
}

/**
 * `activate()` for an on/off tile (a tag picker entry): announced as a
 * checkbox with its state, Space or Enter toggles it.
 *
 *   <div {...checkable(selected.includes(id), () => toggle(id))}>
 */
export function checkable(checked: boolean, onToggle: (e: MouseEvent | KeyboardEvent) => void) {
    return { ...activate(onToggle), role: 'checkbox' as const, 'aria-checked': checked };
}
