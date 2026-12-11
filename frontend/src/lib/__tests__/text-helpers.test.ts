import { describe, expect, it } from 'vitest';
import { formatBytes, pluralize } from '../utils';

describe('formatBytes', () => {
    it('keeps whole bytes under 1 KB', () => {
        expect(formatBytes(0)).toBe('0 B');
        expect(formatBytes(1)).toBe('1 B');
        expect(formatBytes(1023)).toBe('1023 B');
    });

    it('steps through KB / MB / GB / TB with one decimal', () => {
        expect(formatBytes(1024)).toBe('1.0 KB');
        expect(formatBytes(1536)).toBe('1.5 KB');
        expect(formatBytes(5 * 1024 * 1024)).toBe('5.0 MB');
        expect(formatBytes(1024 ** 3)).toBe('1.0 GB');
        expect(formatBytes(2.5 * 1024 ** 4)).toBe('2.5 TB');
    });

    it('caps at TB instead of running off the unit list', () => {
        expect(formatBytes(2048 * 1024 ** 4)).toBe('2048.0 TB');
    });

    it('shows a dash when the size is unknown or invalid', () => {
        expect(formatBytes(null)).toBe('—');
        expect(formatBytes(undefined)).toBe('—');
        expect(formatBytes(-1)).toBe('—');
        expect(formatBytes(Number.NaN)).toBe('—');
    });
});

describe('pluralize', () => {
    it('uses the singular only for exactly one', () => {
        expect(pluralize(1, 'finding')).toBe('finding');
        expect(pluralize(0, 'finding')).toBe('findings');
        expect(pluralize(2, 'finding')).toBe('findings');
    });

    it('takes an irregular plural', () => {
        expect(pluralize(1, 'entry', 'entries')).toBe('entry');
        expect(pluralize(3, 'entry', 'entries')).toBe('entries');
    });
});
