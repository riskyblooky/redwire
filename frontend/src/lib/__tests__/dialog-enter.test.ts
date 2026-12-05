import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';
import { submitOnEnter } from '../dialog-enter';

// Node environment: stub the bits of the DOM the handler touches.
class FakeInput {
    type = 'text';
    form: unknown = null;
    role: string | null = null;
    inList = false;
    getAttribute(n: string) { return n === 'role' ? this.role : null; }
    closest() { return this.inList ? {} : null; }
}
const g = globalThis as Record<string, unknown>;
beforeAll(() => { g.HTMLInputElement = FakeInput; });
afterAll(() => { delete g.HTMLInputElement; });

function setup(opts: { target?: Partial<FakeInput> | object; buttons?: { disabled?: boolean; form?: unknown }[]; key?: string; shiftKey?: boolean; composing?: boolean } = {}) {
    const target = opts.target instanceof FakeInput || !opts.target ? Object.assign(new FakeInput(), opts.target ?? {}) : opts.target;
    const buttons = (opts.buttons ?? [{}]).map((b) => ({ disabled: false, form: null, ...b, click: vi.fn() }));
    const e = {
        key: opts.key ?? 'Enter', shiftKey: !!opts.shiftKey, altKey: false, ctrlKey: false, metaKey: false,
        defaultPrevented: false, nativeEvent: { isComposing: !!opts.composing }, target,
        currentTarget: { querySelectorAll: () => buttons },
        preventDefault: vi.fn(),
    };
    submitOnEnter(e as never);
    return { e, buttons };
}

describe('submitOnEnter', () => {
    it('clicks the last enabled submit button from a text field', () => {
        const { e, buttons } = setup({ buttons: [{}, {}] });
        expect(buttons[1].click).toHaveBeenCalledOnce();
        expect(buttons[0].click).not.toHaveBeenCalled();
        expect(e.preventDefault).toHaveBeenCalled();
    });
    it('does nothing for a disabled primary, other keys, Shift+Enter or IME composition', () => {
        expect(setup({ buttons: [{ disabled: true }] }).buttons[0].click).not.toHaveBeenCalled();
        expect(setup({ key: 'a' }).buttons[0].click).not.toHaveBeenCalled();
        expect(setup({ shiftKey: true }).buttons[0].click).not.toHaveBeenCalled();
        expect(setup({ composing: true }).buttons[0].click).not.toHaveBeenCalled();
    });
    it('leaves textareas, checkboxes, real forms and comboboxes alone', () => {
        expect(setup({ target: {} }).buttons[0].click).not.toHaveBeenCalled(); // not an <input>
        expect(setup({ target: { type: 'checkbox' } }).buttons[0].click).not.toHaveBeenCalled();
        expect(setup({ target: { form: {} } }).buttons[0].click).not.toHaveBeenCalled();
        expect(setup({ target: { role: 'combobox' } }).buttons[0].click).not.toHaveBeenCalled();
        expect(setup({ target: { inList: true } }).buttons[0].click).not.toHaveBeenCalled();
    });
    it('does nothing without a submit button (destructive dialogs)', () => {
        const { e } = setup({ buttons: [] });
        expect(e.preventDefault).not.toHaveBeenCalled();
    });
});
