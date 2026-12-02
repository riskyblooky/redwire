import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { parseUTCDate, timeAgo } from '../utils';

describe('timeAgo', () => {
    beforeEach(() => { vi.useFakeTimers(); vi.setSystemTime(new Date('2026-12-01T12:00:00Z')); });
    afterEach(() => vi.useRealTimers());

    it('reads naive and Z timestamps as the same UTC instant', () => {
        expect(parseUTCDate('2026-12-01T11:00:00').getTime()).toBe(parseUTCDate('2026-12-01T11:00:00Z').getTime());
        expect(timeAgo('2026-12-01T11:00:00')).toBe('1h ago');
        expect(timeAgo('2026-12-01T11:00:00Z')).toBe('1h ago');
    });

    it('steps from minutes to days to a date', () => {
        expect(timeAgo('2026-12-01T11:59:40Z')).toBe('just now');
        expect(timeAgo('2026-12-01T11:55:00Z')).toBe('5m ago');
        expect(timeAgo('2026-11-28T12:00:00Z')).toBe('3d ago');
        expect(timeAgo('2026-11-28T12:00:00Z', 2)).toBe(new Date('2026-11-28T12:00:00Z').toLocaleDateString());
        expect(timeAgo(null)).toBe('');
    });
});
