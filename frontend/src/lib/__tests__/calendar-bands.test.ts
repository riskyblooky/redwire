import { describe, expect, it } from 'vitest';
import { addDays } from 'date-fns';
import { isAllDayItem, layoutBands } from '../calendar-bands';
import type { FeedItem } from '../hooks/use-calendar';

const monday = new Date(2026, 11, 7); // Mon 7 Dec 2026
const week = Array.from({ length: 5 }, (_, i) => addDays(monday, i));

function ev(id: string, start: string, end: string, extra: Partial<FeedItem> = {}): FeedItem {
    return {
        id, title: id, description: null, start, end, type: 'event', color: 'blue', is_all_day: true, ...extra,
    };
}

describe('layoutBands', () => {
    it('spans the days an all-day event covers', () => {
        const [[band]] = layoutBands(week, [ev('a', '2026-12-08T00:00:00', '2026-12-10T23:59:59')]);
        expect(band).toMatchObject({ col: 1, span: 3, continuesBefore: false, continuesAfter: false });
    });

    it('clips to the row and flags the cut ends', () => {
        const [[band]] = layoutBands(week, [ev('a', '2026-12-03T00:00:00', '2026-12-14T23:59:59')]);
        expect(band).toMatchObject({ col: 0, span: 5, continuesBefore: true, continuesAfter: true });
    });

    it('puts overlapping bands in separate lanes and reuses free lanes', () => {
        const lanes = layoutBands(week, [
            ev('long', '2026-12-07T00:00:00', '2026-12-09T23:59:59'),
            ev('overlap', '2026-12-09T00:00:00', '2026-12-10T23:59:59'),
            ev('later', '2026-12-10T00:00:00', '2026-12-11T23:59:59'),
        ]);
        expect(lanes.map(l => l.map(b => b.item.id))).toEqual([['long', 'later'], ['overlap']]);
    });

    it('ignores timed events, engagements and events outside the row', () => {
        expect(layoutBands(week, [
            ev('timed', '2026-12-08T09:00:00', '2026-12-08T10:00:00', { is_all_day: false }),
            ev('eng', '2026-12-08T00:00:00', '2026-12-09T00:00:00', { type: 'engagement' }),
            ev('before', '2026-11-01T00:00:00', '2026-11-02T23:59:59'),
        ])).toEqual([]);
        expect(isAllDayItem(ev('ooo', '2026-12-08T00:00:00', '2026-12-08T23:59:59', { type: 'ooo' }))).toBe(true);
    });
});
