import { describe, expect, it } from 'vitest';
import { formatDate, formatDateTime, formatDayMonth, formatTime } from '@/lib/dates';

describe('lib/dates', () => {
    it('reads a string as a UTC instant', () => {
        const d = new Date(Date.UTC(2026, 10, 28, 14, 5));
        expect(formatDateTime('2026-11-28T14:05:00')).toBe(formatDateTime(d));
        expect(formatDateTime('2026-11-28T14:05:00Z')).toBe(formatDateTime(d));
    });

    it('formats a Date as given (wall-clock values are not shifted)', () => {
        const local = new Date(2026, 10, 28, 9, 30);
        expect(formatDate(local)).toContain('2026');
        expect(formatDate(local)).toContain('28');
        expect(formatTime(local)).toMatch(/9:30|09:30/);
        expect(formatDayMonth(local)).not.toContain('2026');
    });

    it('drops seconds and gives empty for nothing or garbage', () => {
        expect(formatDateTime(new Date(2026, 0, 2, 3, 4, 59))).not.toContain('59');
        expect(formatDate(null)).toBe('');
        expect(formatDateTime(undefined)).toBe('');
        expect(formatTime('not a date')).toBe('');
    });
});
