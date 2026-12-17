import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { EXPECTED_ROWS_PREFIX, expectedRows, readRemembered, rememberedKey } from '../expected-rows';
import { clearUserPrefs } from '../prefs';

describe('expectedRows', () => {
    it('draws the known count, capped at the page size', () => {
        expect(expectedRows({ known: 9, cap: 50, fallback: 8 })).toBe(9);
        expect(expectedRows({ known: 130, cap: 50, fallback: 8 })).toBe(50);
    });

    it('draws nothing when the known count is 0', () => {
        expect(expectedRows({ known: 0, cap: 50, fallback: 8 })).toBe(0);
        expect(expectedRows({ known: 0, remembered: 12, cap: 50, fallback: 8 })).toBe(0);
    });

    it('counts from the page start (pages mode, page > 1)', () => {
        expect(expectedRows({ known: 60, skip: 50, cap: 50, fallback: 8 })).toBe(10);
        expect(expectedRows({ known: 40, skip: 50, cap: 50, fallback: 8 })).toBe(0);
    });

    it('a known count wins over a remembered one unless the list hides rows only the last render knows', () => {
        expect(expectedRows({ known: 9, remembered: 3, cap: 50, fallback: 8 })).toBe(9);
        expect(expectedRows({ known: 9, remembered: 3, cap: 500, fallback: 8, knownIsExact: false })).toBe(3);
        expect(expectedRows({ known: 2, remembered: 3, cap: 500, fallback: 8, knownIsExact: false })).toBe(2);
        expect(expectedRows({ known: 9, cap: 500, fallback: 8, knownIsExact: false })).toBe(9);
    });

    it('without a count: the remembered rows, else the fallback, capped', () => {
        expect(expectedRows({ remembered: 17, cap: 50, fallback: 8 })).toBe(17);
        expect(expectedRows({ remembered: 0, cap: 50, fallback: 8 })).toBe(0);
        expect(expectedRows({ remembered: 120, cap: 25, fallback: 8 })).toBe(25);
        expect(expectedRows({ cap: 50, fallback: 8 })).toBe(8);
        expect(expectedRows({ known: null, remembered: null, fallback: 10 })).toBe(10);
    });

    it('ignores nonsense inputs', () => {
        expect(expectedRows({ known: -3, cap: 50, fallback: 8 })).toBe(8);
        expect(expectedRows({ known: NaN, remembered: 4.7, fallback: 8 })).toBe(4);
    });
});

describe('remembered counts', () => {
    let store: Record<string, string>;
    beforeEach(() => {
        store = {};
        vi.stubGlobal('localStorage', {
            getItem: (k: string) => (k in store ? store[k] : null),
            setItem: (k: string, v: string) => { store[k] = v; },
            removeItem: (k: string) => { delete store[k]; },
        });
        vi.stubGlobal('window', {});
    });
    afterEach(() => vi.unstubAllGlobals());

    it('keys per user and per list, and only with both', () => {
        expect(rememberedKey('u1', 'findings')).toBe(`${EXPECTED_ROWS_PREFIX}u1_findings`);
        expect(rememberedKey(undefined, 'findings')).toBeNull();
        expect(rememberedKey('u1', null)).toBeNull();
    });

    it('reads back rows, total and row height; drops malformed values', () => {
        const k = rememberedKey('u1', 'findings')!;
        store[k] = JSON.stringify({ rows: 12, total: 340, rowHeight: 73.5 });
        expect(readRemembered(k)).toEqual({ rows: 12, total: 340, rowHeight: 73.5 });
        store[k] = JSON.stringify({ rows: 12, total: 'x', rowHeight: 9000 });
        expect(readRemembered(k)).toEqual({ rows: 12 });
        store[k] = JSON.stringify({ rows: -1 });
        expect(readRemembered(k)).toBeNull();
        store[k] = '{not json';
        expect(readRemembered(k)).toBeNull();
        expect(readRemembered(null)).toBeNull();
        expect(readRemembered(rememberedKey('u2', 'findings'))).toBeNull();
    });

    it('never throws when storage is blocked', () => {
        vi.stubGlobal('localStorage', { getItem: () => { throw new Error('blocked'); } });
        expect(readRemembered(rememberedKey('u1', 'findings'))).toBeNull();
    });

    it('is cleared on sign-out with the other per-user prefs', () => {
        const keyed: Record<string, string> = { [`${EXPECTED_ROWS_PREFIX}u1_findings`]: '{"rows":3}', redwire_sort_findings_field: 'title' };
        const removed: string[] = [];
        vi.stubGlobal('localStorage', Object.assign(Object.create({
            removeItem: (k: string) => { removed.push(k); },
        }), keyed));
        clearUserPrefs();
        expect(removed).toEqual([`${EXPECTED_ROWS_PREFIX}u1_findings`]);
    });
});
