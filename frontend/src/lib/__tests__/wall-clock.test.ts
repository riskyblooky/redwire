import { describe, expect, it } from 'vitest';
import { parseDateOnly, parseUTCDate } from '@/lib/utils';

// Run under any TZ: the calendar day of a wall-clock value must not move.
describe('wall-clock vs instant parsing', () => {
    it('keeps a wall-clock engagement date on its day', () => {
        const d = parseDateOnly('2026-12-05T00:00:00');
        expect([d.getFullYear(), d.getMonth(), d.getDate(), d.getHours()]).toEqual([2026, 11, 5, 0]);
        expect(parseDateOnly('2026-12-05').getDate()).toBe(5);
    });

    it('reads instants as UTC with or without Z', () => {
        expect(parseUTCDate('2026-12-05T10:00:00Z').toISOString()).toBe('2026-12-05T10:00:00.000Z');
        expect(parseUTCDate('2026-12-05T10:00:00').toISOString()).toBe('2026-12-05T10:00:00.000Z');
    });
});
