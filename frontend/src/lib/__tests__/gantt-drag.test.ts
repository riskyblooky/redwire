import { describe, expect, it } from 'vitest';
import { applyDrag, applyDragWithin, dayNumber, dayToIso, daysFromPixels, rangeShift, sameRange, shiftIso } from '../gantt-drag';

describe('day helpers', () => {
    it('round-trips day numbers', () => {
        expect(dayToIso(dayNumber('2026-12-31T00:00:00'))).toBe('2026-12-31');
    });

    it('shifts across month, year and leap-day boundaries, keeping the time', () => {
        expect(shiftIso('2026-12-31T09:30:00', 1)).toBe('2027-01-01T09:30:00');
        expect(shiftIso('2028-02-28T00:00:00', 1)).toBe('2028-02-29T00:00:00');
        expect(shiftIso('2026-03-01T00:00:00', -1)).toBe('2026-02-28T00:00:00');
        expect(shiftIso('2026-03-29T00:00:00', 1)).toBe('2026-03-30T00:00:00'); // DST weekend in Europe
        expect(shiftIso('2026-12-01T00:00:00', 0)).toBe('2026-12-01T00:00:00');
    });
});

describe('daysFromPixels (snapping)', () => {
    it('snaps to the nearest whole day', () => {
        // 900px for 90 days = 10px/day
        expect(daysFromPixels(14, 900, 90)).toBe(1);
        expect(daysFromPixels(16, 900, 90)).toBe(2);
        expect(daysFromPixels(4, 900, 90)).toBe(0);
        expect(daysFromPixels(-26, 900, 90)).toBe(-3);
    });

    it('never returns -0 and is 0 for a zero-width track', () => {
        expect(Object.is(daysFromPixels(-2, 900, 90), 0)).toBe(true);
        expect(daysFromPixels(50, 0, 90)).toBe(0);
    });
});

describe('applyDrag', () => {
    const r = { start: '2026-12-10T00:00:00', end: '2026-12-20T00:00:00' };

    it('move shifts both ends together', () => {
        expect(applyDrag(r, 'move', 3)).toEqual({ start: '2026-12-13T00:00:00', end: '2026-12-23T00:00:00' });
        expect(applyDrag(r, 'move', -10)).toEqual({ start: '2026-11-30T00:00:00', end: '2026-12-10T00:00:00' });
    });

    it('move keeps an open end open', () => {
        expect(applyDrag({ start: r.start, end: null }, 'move', 2)).toEqual({ start: '2026-12-12T00:00:00', end: null });
    });

    it('resizing the start clamps at the end (end ≥ start)', () => {
        expect(applyDrag(r, 'start', 4)).toEqual({ start: '2026-12-14T00:00:00', end: r.end });
        expect(applyDrag(r, 'start', 30)).toEqual({ start: '2026-12-20T00:00:00', end: r.end });
        expect(applyDrag(r, 'start', -5)).toEqual({ start: '2026-12-05T00:00:00', end: r.end });
    });

    it('resizing the end clamps at the start (end ≥ start)', () => {
        expect(applyDrag(r, 'end', -4)).toEqual({ start: r.start, end: '2026-12-16T00:00:00' });
        expect(applyDrag(r, 'end', -30)).toEqual({ start: r.start, end: '2026-12-10T00:00:00' });
        expect(applyDrag(r, 'end', 5)).toEqual({ start: r.start, end: '2026-12-25T00:00:00' });
    });

    it('dragging the end of an open-ended engagement gives it an end date', () => {
        expect(applyDrag({ start: r.start, end: null }, 'end', 7)).toEqual({ start: r.start, end: '2026-12-17T00:00:00' });
        expect(applyDrag({ start: r.start, end: null }, 'end', -7)).toEqual({ start: r.start, end: r.start });
    });

    it('resizing the start of an open-ended engagement has nothing to clamp to', () => {
        expect(applyDrag({ start: r.start, end: null }, 'start', 40)).toEqual({ start: '2027-01-19T00:00:00', end: null });
    });
});

describe('rangeShift / sameRange', () => {
    const r = { start: '2026-12-10T00:00:00', end: '2026-12-20T00:00:00' };

    it('reports a whole-range move and null for a resize', () => {
        expect(rangeShift(r, applyDrag(r, 'move', -2))).toBe(-2);
        expect(rangeShift(r, applyDrag(r, 'end', 2))).toBeNull();
        expect(rangeShift({ start: r.start, end: null }, { start: '2026-12-11T00:00:00', end: null })).toBe(1);
        expect(rangeShift({ start: r.start, end: null }, { start: r.start, end: r.end })).toBeNull();
    });

    it('compares by day', () => {
        expect(sameRange(r, { ...r })).toBe(true);
        expect(sameRange(r, applyDrag(r, 'move', 1))).toBe(false);
        expect(sameRange({ start: r.start, end: null }, { start: r.start, end: null })).toBe(true);
        expect(sameRange({ start: r.start, end: null }, r)).toBe(false);
    });
});

describe('applyDragWithin (a phase inside its engagement)', () => {
    const eng = { start: '2026-05-01T00:00:00', end: '2026-05-31T00:00:00' };
    const phase = { start: '2026-05-10T00:00:00', end: '2026-05-15T00:00:00' };

    it('moves freely inside the bounds', () => {
        expect(applyDragWithin(phase, 'move', 5, eng)).toEqual({ start: '2026-05-15T00:00:00', end: '2026-05-20T00:00:00' });
    });

    it('stops a move at either bound, keeping the length', () => {
        expect(applyDragWithin(phase, 'move', -30, eng)).toEqual({ start: '2026-05-01T00:00:00', end: '2026-05-06T00:00:00' });
        expect(applyDragWithin(phase, 'move', 40, eng)).toEqual({ start: '2026-05-26T00:00:00', end: '2026-05-31T00:00:00' });
    });

    it('stops an edge at its bound (and still keeps end >= start)', () => {
        expect(applyDragWithin(phase, 'start', -20, eng).start).toBe('2026-05-01T00:00:00');
        expect(applyDragWithin(phase, 'end', 30, eng).end).toBe('2026-05-31T00:00:00');
        expect(applyDragWithin(phase, 'start', 20, eng)).toEqual({ start: '2026-05-15T00:00:00', end: '2026-05-15T00:00:00' });
    });

    it('an open-ended engagement only bounds the start', () => {
        const open = { start: '2026-05-01T00:00:00', end: null };
        expect(applyDragWithin(phase, 'move', 100, open).start).toBe('2026-08-18T00:00:00');
        expect(applyDragWithin(phase, 'move', -100, open).start).toBe('2026-05-01T00:00:00');
    });

    it('does not pull in a phase already outside; it just cannot go further out', () => {
        const out = { start: '2026-04-25T00:00:00', end: '2026-05-05T00:00:00' };
        expect(applyDragWithin(out, 'move', -3, eng)).toEqual(out);
        expect(applyDragWithin(out, 'move', 2, eng)).toEqual({ start: '2026-04-27T00:00:00', end: '2026-05-07T00:00:00' });
    });

    it('without bounds behaves like applyDrag', () => {
        expect(applyDragWithin(phase, 'move', -30, null)).toEqual(applyDrag(phase, 'move', -30));
    });
});
