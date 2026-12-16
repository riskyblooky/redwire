/**
 * Day math for rescheduling engagements on the Planning Gantt (drag, the
 * keyboard nudge and the Reschedule dialog). Pure and zone-free: engagement
 * dates are wall-clock strings ("2026-12-03T00:00:00"), so days are counted
 * from the date part and the time part is carried through untouched.
 */

const DAY_MS = 86_400_000;
const ISO_DATE = /^(\d{4})-(\d{2})-(\d{2})/;

/** The date part of a wall-clock string as a day number (days since the epoch). */
export function dayNumber(iso: string): number {
    const m = ISO_DATE.exec(iso);
    if (!m) throw new Error(`Not an ISO date: ${iso}`);
    return Math.round(Date.UTC(+m[1], +m[2] - 1, +m[3]) / DAY_MS);
}

/** A day number back to "yyyy-MM-dd". */
export function dayToIso(day: number): string {
    return new Date(day * DAY_MS).toISOString().slice(0, 10);
}

/** Shift a wall-clock string by whole days, keeping its time (and anything after it). */
export function shiftIso(iso: string, days: number): string {
    if (!days) return iso;
    return dayToIso(dayNumber(iso) + days) + iso.slice(10);
}

/** Pixels dragged → whole days, snapped to the nearest day. */
export function daysFromPixels(dxPx: number, trackWidthPx: number, totalDays: number): number {
    if (!(trackWidthPx > 0) || !(totalDays > 0)) return 0;
    const d = Math.round((dxPx * totalDays) / trackWidthPx);
    return d === 0 ? 0 : d; // no -0
}

export type DragMode = 'move' | 'start' | 'end';

export interface DateRange {
    start: string;
    /** null = open-ended (no end date). */
    end: string | null;
}

/**
 * Apply a day delta to a range. `move` shifts both ends (an open end stays
 * open); `start` / `end` resize one edge and clamp so end ≥ start. Dragging
 * the end of an open-ended engagement gives it an end date.
 */
export function applyDrag(range: DateRange, mode: DragMode, delta: number): DateRange {
    const { start, end } = range;
    if (mode === 'move') {
        return { start: shiftIso(start, delta), end: end ? shiftIso(end, delta) : null };
    }
    if (mode === 'start') {
        if (!end) return { start: shiftIso(start, delta), end: null };
        const maxDelta = dayNumber(end) - dayNumber(start);
        return { start: shiftIso(start, Math.min(delta, maxDelta)), end };
    }
    // mode === 'end'
    const base = end ?? start;
    const minDelta = dayNumber(start) - dayNumber(base);
    return { start, end: shiftIso(base, Math.max(delta, minDelta)) };
}

/**
 * applyDrag kept inside `bounds` (a phase inside its engagement): a move
 * stops at the bounds keeping its length, an edge stops at the bound; an
 * open bound end doesn't limit. A range already sticking out isn't pulled
 * in, it just can't go further out. Ranges here have an end (phases do).
 */
export function applyDragWithin(range: DateRange, mode: DragMode, delta: number, bounds: DateRange | null): DateRange {
    if (!bounds || !range.end) return applyDrag(range, mode, delta);
    const s = dayNumber(range.start), e = dayNumber(range.end);
    const lo = Math.min(dayNumber(bounds.start), s);
    const hi = bounds.end ? Math.max(dayNumber(bounds.end), e) : Infinity;
    let d = delta;
    if (mode === 'move' || mode === 'start') d = Math.max(d, lo - s);
    if (mode === 'move' || mode === 'end') d = Math.min(d, hi - e);
    return applyDrag(range, mode, d === 0 ? 0 : d);
}

/**
 * Whole-day shift between two ranges when both ends moved together (a move),
 * else null (a resize). An open end that stayed open counts as moving with
 * the start.
 */
export function rangeShift(from: DateRange, to: DateRange): number | null {
    const ds = dayNumber(to.start) - dayNumber(from.start);
    if (!from.end && !to.end) return ds;
    if (!from.end || !to.end) return null;
    return dayNumber(to.end) - dayNumber(from.end) === ds ? ds : null;
}

/** Whether two ranges cover the same days. */
export function sameRange(a: DateRange, b: DateRange): boolean {
    return dayNumber(a.start) === dayNumber(b.start)
        && (a.end === null ? b.end === null : b.end !== null && dayNumber(a.end) === dayNumber(b.end));
}
