/**
 * Esc-to-exit for views that take over the screen (the attack graph's
 * fullscreen mode, and overlays drawn inside it). Each active view pushes a
 * handler; one window keydown listener calls only the most recently pushed
 * one, so Esc closes the innermost view first and a second Esc the next.
 *
 * Esc is left alone when something above the view handles it first:
 * - a Radix layer (dialog, alert dialog, menu, popover, select, tooltip)
 *   closes itself on its capture-phase document listener and calls
 *   `preventDefault()`, which this bubble-phase listener sees;
 * - focus is in a text field (its own Esc may cancel an inline edit, and
 *   it doesn't preventDefault);
 * - a modal layer is still open (checked by `layerOpen`, for one that
 *   handles Esc some other way or not at all).
 *
 * Browser fullscreen (the Fullscreen API) isn't used by these views; the
 * browser exits that on Esc itself.
 */

export interface EscKeyEvent {
    key: string;
    defaultPrevented: boolean;
    isComposing?: boolean;
    target: unknown;
    preventDefault: () => void;
}

const stack: Array<{ onExit: () => void }> = [];

/** Push a handler; the returned function removes it. */
export function pushEscHandler(onExit: () => void): () => void {
    const entry = { onExit };
    stack.push(entry);
    return () => {
        const i = stack.lastIndexOf(entry);
        if (i > -1) stack.splice(i, 1);
    };
}

/** Number of active handlers (tests). */
export function escHandlerCount(): number {
    return stack.length;
}

interface ElementLike {
    tagName?: string;
    isContentEditable?: boolean;
    getAttribute?: (name: string) => string | null;
}

/** A field that types text: Esc there belongs to the field. */
export function isTextEntryTarget(target: unknown): boolean {
    const el = target as ElementLike | null;
    if (!el || typeof el !== 'object') return false;
    if (el.isContentEditable) return true;
    const tag = (el.tagName || '').toUpperCase();
    if (tag === 'TEXTAREA' || tag === 'SELECT') return true;
    if (tag !== 'INPUT') return false;
    const type = (el.getAttribute?.('type') || 'text').toLowerCase();
    return !['button', 'checkbox', 'radio', 'range', 'color', 'file', 'submit', 'reset', 'image'].includes(type);
}

/** Selector for an open layer that sits above a fullscreen view. */
export const OPEN_LAYER_SELECTOR = [
    '[role="dialog"][data-state="open"]',
    '[role="alertdialog"][data-state="open"]',
    '[role="menu"][data-state="open"]',
    '[role="listbox"][data-state="open"]',
    '[data-radix-popper-content-wrapper]',
].join(', ');

/**
 * Run the innermost handler for an Esc keydown, unless something above it
 * handles Esc. Returns whether it ran (and then marks the event handled).
 */
export function handleEscKeydown(e: EscKeyEvent, layerOpen: () => boolean = () => false): boolean {
    if (e.key !== 'Escape' || e.defaultPrevented || e.isComposing) return false;
    const top = stack[stack.length - 1];
    if (!top) return false;
    if (isTextEntryTarget(e.target)) return false;
    if (layerOpen()) return false;
    e.preventDefault();
    top.onExit();
    return true;
}
