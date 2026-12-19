import { describe, expect, it } from 'vitest';
import { isPinHotkey, isTypingTarget, pinHotkeyBlocked } from '@/lib/current-record';

const key = (over: Partial<KeyboardEvent>) =>
    ({ altKey: false, shiftKey: false, ctrlKey: false, metaKey: false, key: '', code: '', ...over }) as KeyboardEvent;

describe('pin hotkey', () => {
    it('is Alt+Shift+P only, by physical key', () => {
        expect(isPinHotkey(key({ altKey: true, shiftKey: true, key: 'P', code: 'KeyP' }))).toBe(true);
        // macOS Option+Shift+P types "∏".
        expect(isPinHotkey(key({ altKey: true, shiftKey: true, key: '∏', code: 'KeyP' }))).toBe(true);
        expect(isPinHotkey(key({ altKey: true, key: 'p', code: 'KeyP' }))).toBe(false);
        expect(isPinHotkey(key({ ctrlKey: true, shiftKey: true, key: 'P', code: 'KeyP' }))).toBe(false);
        expect(isPinHotkey(key({ altKey: true, shiftKey: true, ctrlKey: true, key: 'P', code: 'KeyP' }))).toBe(false);
        expect(isPinHotkey(key({ altKey: true, shiftKey: true, metaKey: true, key: 'P', code: 'KeyP' }))).toBe(false);
        expect(isPinHotkey(key({ altKey: true, shiftKey: true, key: 'O', code: 'KeyO' }))).toBe(false);
    });
});

describe('typing targets', () => {
    it('are inputs, textareas, selects and editors', () => {
        expect(isTypingTarget({ tagName: 'INPUT' })).toBe(true);
        expect(isTypingTarget({ tagName: 'textarea' })).toBe(true);
        expect(isTypingTarget({ tagName: 'SELECT' })).toBe(true);
        expect(isTypingTarget({ tagName: 'DIV', isContentEditable: true })).toBe(true);
        // A node inside a TipTap editor whose own flag isn't set.
        expect(isTypingTarget({ tagName: 'P', closest: () => ({}) })).toBe(true);
        expect(isTypingTarget({ tagName: 'BUTTON', closest: () => null })).toBe(false);
        expect(isTypingTarget(null)).toBe(false);
    });
});

describe('pin hotkey guard', () => {
    const anchor = { id: 'pin' };
    const dialog = (holds: unknown[]) => ({ contains: (n: never) => holds.includes(n) });
    const body = { tagName: 'BODY', closest: () => null };
    it('fires on the page with no dialog open', () => {
        expect(pinHotkeyBlocked(body, [], anchor)).toBe(false);
        expect(pinHotkeyBlocked(body, [], null)).toBe(false);
    });
    it('stays quiet while typing', () => {
        expect(pinHotkeyBlocked({ tagName: 'INPUT' }, [], anchor)).toBe(true);
    });
    it('fires in a dialog showing the record, not behind another one', () => {
        expect(pinHotkeyBlocked(body, [dialog([anchor])], anchor)).toBe(false);
        expect(pinHotkeyBlocked(body, [dialog([])], anchor)).toBe(true);
        // A confirm opened over the record's own sheet: the top one decides.
        expect(pinHotkeyBlocked(body, [dialog([anchor]), dialog([])], anchor)).toBe(true);
        expect(pinHotkeyBlocked(body, [dialog([])], null)).toBe(true);
    });
});
