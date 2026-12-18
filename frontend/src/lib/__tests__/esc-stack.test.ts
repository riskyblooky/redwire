import { afterEach, describe, expect, it, vi } from 'vitest';
import { escHandlerCount, handleEscKeydown, isTextEntryTarget, pushEscHandler, type EscKeyEvent } from '@/lib/esc-stack';

const removers: Array<() => void> = [];
function push(fn: () => void) {
    const remove = pushEscHandler(fn);
    removers.push(remove);
    return remove;
}
afterEach(() => { removers.splice(0).forEach(r => r()); });

function key(k = 'Escape', over: Partial<EscKeyEvent> = {}): EscKeyEvent {
    const e: EscKeyEvent = {
        key: k, defaultPrevented: false, target: { tagName: 'DIV' },
        preventDefault: () => { e.defaultPrevented = true; },
        ...over,
    };
    return e;
}

describe('esc stack', () => {
    it('calls only the innermost handler, then the next', () => {
        const outer = vi.fn();
        const inner = vi.fn();
        push(outer);
        const removeInner = push(inner);
        const e = key();
        expect(handleEscKeydown(e)).toBe(true);
        expect(inner).toHaveBeenCalledOnce();
        expect(outer).not.toHaveBeenCalled();
        expect(e.defaultPrevented).toBe(true);
        removeInner();
        handleEscKeydown(key());
        expect(outer).toHaveBeenCalledOnce();
    });

    it('ignores other keys and events a layer above already handled', () => {
        const exit = vi.fn();
        push(exit);
        expect(handleEscKeydown(key('Enter'))).toBe(false);
        expect(handleEscKeydown(key('Escape', { defaultPrevented: true }))).toBe(false); // Radix dialog / menu / select closed
        expect(handleEscKeydown(key('Escape', { isComposing: true }))).toBe(false);
        expect(exit).not.toHaveBeenCalled();
    });

    it('leaves Esc to text fields and to open layers', () => {
        const exit = vi.fn();
        push(exit);
        expect(handleEscKeydown(key('Escape', { target: { tagName: 'INPUT', getAttribute: () => 'text' } }))).toBe(false);
        expect(handleEscKeydown(key('Escape', { target: { tagName: 'TEXTAREA' } }))).toBe(false);
        expect(handleEscKeydown(key('Escape', { target: { tagName: 'DIV', isContentEditable: true } }))).toBe(false);
        expect(handleEscKeydown(key(), () => true)).toBe(false);
        expect(exit).not.toHaveBeenCalled();
        expect(handleEscKeydown(key('Escape', { target: { tagName: 'INPUT', getAttribute: () => 'checkbox' } }))).toBe(true);
        expect(exit).toHaveBeenCalledOnce();
    });

    it('does nothing with no active view, and removal is idempotent', () => {
        expect(escHandlerCount()).toBe(0);
        expect(handleEscKeydown(key())).toBe(false);
        const remove = push(() => {});
        remove();
        remove();
        expect(escHandlerCount()).toBe(0);
    });

    it('classifies text-entry targets', () => {
        expect(isTextEntryTarget(null)).toBe(false);
        expect(isTextEntryTarget({ tagName: 'BUTTON' })).toBe(false);
        expect(isTextEntryTarget({ tagName: 'INPUT', getAttribute: () => null })).toBe(true);
        expect(isTextEntryTarget({ tagName: 'SELECT' })).toBe(true);
    });
});
