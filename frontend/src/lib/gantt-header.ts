/**
 * Header math shared by the Gantt views on /planning and /calendar: where
 * the month labels, week ticks and today line sit on the track, as
 * percentages of the window viewStart..viewEnd. Pure (date-fns only).
 */
import {
    addMonths, differenceInDays, eachWeekOfInterval, endOfMonth, format,
    max as dateMax, min as dateMin, startOfMonth,
} from 'date-fns';

export interface GanttMonthLabel {
    label: string;
    /** First day of the month (for centering / highlighting). */
    month: Date;
    left: number;
    width: number;
}

export interface GanttWeekTick {
    date: Date;
    pct: number;
    /** False in the last sliver of the track, where the label would run past the edge. */
    showLabel: boolean;
}

/** Whole days between the window edges (at least 1), the track's scale. */
export function ganttTotalDays(viewStart: Date, viewEnd: Date): number {
    return Math.max(differenceInDays(viewEnd, viewStart), 1);
}

export function ganttMonthLabels(viewStart: Date, viewEnd: Date): GanttMonthLabel[] {
    const totalDays = ganttTotalDays(viewStart, viewEnd);
    const labels: GanttMonthLabel[] = [];
    let cursor = viewStart;
    while (cursor < viewEnd) {
        const mStart = dateMax([startOfMonth(cursor), viewStart]);
        const mEnd = dateMin([endOfMonth(cursor), viewEnd]);
        const leftDays = differenceInDays(mStart, viewStart);
        const widthDays = differenceInDays(mEnd, mStart) + 1;
        const left = (leftDays / totalDays) * 100;
        labels.push({
            label: format(cursor, 'MMMM yyyy'),
            month: startOfMonth(cursor),
            left,
            // Clamped: totalDays counts whole days between the edges, so the
            // last month's inclusive day count overshoots by one.
            width: Math.min((widthDays / totalDays) * 100, 100 - left),
        });
        cursor = addMonths(startOfMonth(cursor), 1);
    }
    return labels;
}

/** Monday week ticks inside the window. */
export function ganttWeekTicks(viewStart: Date, viewEnd: Date): GanttWeekTick[] {
    const totalDays = ganttTotalDays(viewStart, viewEnd);
    return eachWeekOfInterval({ start: viewStart, end: viewEnd }, { weekStartsOn: 1 })
        .map(date => ({ date, pct: (differenceInDays(date, viewStart) / totalDays) * 100 }))
        .filter(w => w.pct >= 0 && w.pct <= 100)
        .map(w => ({ ...w, showLabel: w.pct <= 96 }));
}

/** Today's position on the track, or null when today is outside the window. */
export function ganttTodayPct(viewStart: Date, viewEnd: Date, today: Date = new Date()): number | null {
    if (today < viewStart || today > viewEnd) return null;
    return (differenceInDays(today, viewStart) / ganttTotalDays(viewStart, viewEnd)) * 100;
}
