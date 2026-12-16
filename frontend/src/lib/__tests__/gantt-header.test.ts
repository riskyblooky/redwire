import { describe, expect, it } from 'vitest';
import { ganttMonthLabels, ganttTodayPct, ganttWeekTicks } from '../gantt-header';

const d = (s: string) => new Date(`${s}T00:00:00`);

describe('gantt header math', () => {
    const start = d('2026-11-01'), end = new Date(2027, 0, 31, 23, 59, 59);
    it('labels each month and clamps the last to the track', () => {
        const m = ganttMonthLabels(start, end);
        expect(m.map(x => x.label)).toEqual(['November 2026', 'December 2026', 'January 2027']);
        expect(m[0].left).toBe(0);
        const last = m[m.length - 1];
        expect(last.left + last.width).toBeLessThanOrEqual(100 + 1e-9);
        expect(m[1].month.getDate()).toBe(1);
    });
    it('a custom range starting mid-month labels the partial month from 0', () => {
        const m = ganttMonthLabels(d('2026-11-20'), d('2026-12-10'));
        expect(m.map(x => x.label)).toEqual(['November 2026', 'December 2026']);
        expect(m[0].left).toBe(0);
        expect(m[1].left + m[1].width).toBeLessThanOrEqual(100 + 1e-9);
    });
    it('week ticks stay on the track and hide labels in the last sliver', () => {
        const w = ganttWeekTicks(start, end);
        expect(w.every(x => x.pct >= 0 && x.pct <= 100)).toBe(true);
        expect(w.filter(x => x.pct > 96).every(x => !x.showLabel)).toBe(true);
        expect(w.filter(x => x.pct <= 96).every(x => x.showLabel)).toBe(true);
    });
    it('today is null outside the window', () => {
        expect(ganttTodayPct(start, end, d('2027-03-01'))).toBeNull();
        expect(ganttTodayPct(start, end, start)).toBe(0);
    });
});
