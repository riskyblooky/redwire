import { beforeAll, describe, expect, it, vi } from 'vitest';
import type { KeyboardEvent } from 'react';
import { submitOnEnter } from '../submit-on-enter';

// Node environment: a minimal stand-in for the DOM input the helper inspects.
class FakeInput {
    constructor(public type = 'text', private inside: string | null = null, private role: string | null = null) {}
    closest(sel: string) { return this.inside && sel.includes(this.inside) ? {} : null; }
    getAttribute(name: string) { return name === 'role' ? this.role : null; }
}
class FakeTextarea {}

beforeAll(() => {
    (globalThis as unknown as { HTMLInputElement: unknown }).HTMLInputElement = FakeInput;
});

function press(target: unknown, over: Partial<KeyboardEvent> & { isComposing?: boolean } = {}) {
    const preventDefault = vi.fn();
    const e = {
        key: 'Enter', defaultPrevented: false, shiftKey: false, altKey: false, ctrlKey: false, metaKey: false,
        nativeEvent: { isComposing: over.isComposing ?? false }, target, preventDefault, ...over,
    } as unknown as KeyboardEvent;
    return { e, preventDefault };
}

describe('submitOnEnter', () => {
    it('submits on Enter in a text input', () => {
        const submit = vi.fn();
        const { e, preventDefault } = press(new FakeInput('text'));
        submitOnEnter(submit)(e);
        expect(submit).toHaveBeenCalledOnce();
        expect(preventDefault).toHaveBeenCalled();
    });

    it('swallows Enter but does not submit while disabled', () => {
        const submit = vi.fn();
        const { e, preventDefault } = press(new FakeInput('email'));
        submitOnEnter(submit, true)(e);
        expect(submit).not.toHaveBeenCalled();
        expect(preventDefault).toHaveBeenCalled();
    });

    it.each([
        ['another key', press(new FakeInput()), { key: 'a' }],
        ['a textarea', press(new FakeTextarea()), {}],
        ['a checkbox', press(new FakeInput('checkbox')), {}],
        ['a file input', press(new FakeInput('file')), {}],
        ['a command palette input', press(new FakeInput('text', '[cmdk-root]')), {}],
        ['a combobox input', press(new FakeInput('text', null, 'combobox')), {}],
    ])('ignores %s', (_name, { e }, over) => {
        const submit = vi.fn();
        submitOnEnter(submit)({ ...e, ...over } as KeyboardEvent);
        expect(submit).not.toHaveBeenCalled();
    });

    it.each([
        ['a handled event', { defaultPrevented: true }],
        ['IME composition', { isComposing: true }],
        ['Shift+Enter', { shiftKey: true }],
        ['Ctrl+Enter', { ctrlKey: true }],
    ])('ignores %s', (_name, over) => {
        const submit = vi.fn();
        const { e, preventDefault } = press(new FakeInput(), over as never);
        submitOnEnter(submit)(e);
        expect(submit).not.toHaveBeenCalled();
        expect(preventDefault).not.toHaveBeenCalled();
    });
});
