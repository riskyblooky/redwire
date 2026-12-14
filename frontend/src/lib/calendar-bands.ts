/**
 * calendar-bands.ts — lay out all-day events as horizontal bands across a
 * row of day columns (a Month week row, or the Work Week's five days).
 *
 * Each band covers the columns its event touches in that row; overlapping
 * bands go to separate lanes (first-fit, longest first so long spans stay
 * on top). `continuesBefore` / `continuesAfter` say the event runs past the
 * row's edge, so the tile can square that end off.
 */

import { differenceInCalendarDays, parseISO, startOfDay } from 'date-fns';
import type { FeedItem } from '@/lib/hooks/use-calendar';

export interface Band {
    item: FeedItem;
    /** 0-based first column in the row. */
    col: number;
    /** Columns covered (>= 1). */
    span: number;
    continuesBefore: boolean;
    continuesAfter: boolean;
}

/** An all-day shared event or OOO block (engagements keep their own tiles). */
export function isAllDayItem(item: FeedItem): boolean {
    return item.type !== 'engagement' && !!item.is_all_day && !!item.start && !!item.end;
}

/**
 * Lanes of bands for `days` (consecutive calendar days, one per column).
 * Items that don't touch the row are dropped.
 */
export function layoutBands(days: Date[], items: FeedItem[]): Band[][] {
    if (days.length === 0) return [];
    const rowStart = startOfDay(days[0]);
    const last = days.length - 1;

    const bands: Band[] = [];
    for (const item of items) {
        if (!isAllDayItem(item)) continue;
        const from = differenceInCalendarDays(parseISO(item.start), rowStart);
        const to = differenceInCalendarDays(parseISO(item.end), rowStart);
        if (to < 0 || from > last) continue;
        const col = Math.max(from, 0);
        const end = Math.min(Math.max(to, from), last);
        bands.push({
            item,
            col,
            span: end - col + 1,
            continuesBefore: from < 0,
            continuesAfter: to > last,
        });
    }

    bands.sort((a, b) => a.col - b.col || b.span - a.span || a.item.title.localeCompare(b.item.title));
    const lanes: Band[][] = [];
    for (const band of bands) {
        const lane = lanes.find(l => l.every(o => o.col + o.span <= band.col || band.col + band.span <= o.col));
        if (lane) lane.push(band);
        else lanes.push([band]);
    }
    return lanes;
}
