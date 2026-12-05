/**
 * One way to show a date or time. Locale-driven (Intl, the browser's
 * locale), so 12h vs 24h follows the viewer's system setting instead of a
 * format string per page.
 *
 *   formatDate      Nov 28, 2026
 *   formatDateTime  Nov 28, 2026, 12:18 AM
 *   formatTime      12:18 AM
 *   formatDayMonth  Nov 28            (compact: columns, chips)
 *
 * A string is a backend instant (created_at, ...) and parsed as UTC. Pass a
 * Date for anything else: wall-clock values (engagement / phase dates,
 * calendar times) go through parseDateOnly first, or they shift by the
 * viewer's UTC offset. Empty input gives ''.
 */

import { parseUTCDate } from '@/lib/utils';

type DateInput = string | Date | null | undefined;

function toDate(value: DateInput): Date | null {
    if (!value) return null;
    const d = value instanceof Date ? value : parseUTCDate(value);
    return isNaN(d.getTime()) ? null : d;
}

const DATE = new Intl.DateTimeFormat(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
const DATE_TIME = new Intl.DateTimeFormat(undefined, {
    year: 'numeric', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit',
});
const TIME = new Intl.DateTimeFormat(undefined, { hour: 'numeric', minute: '2-digit' });
const DAY_MONTH = new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric' });

export function formatDate(value: DateInput): string {
    const d = toDate(value);
    return d ? DATE.format(d) : '';
}

export function formatDateTime(value: DateInput): string {
    const d = toDate(value);
    return d ? DATE_TIME.format(d) : '';
}

export function formatTime(value: DateInput): string {
    const d = toDate(value);
    return d ? TIME.format(d) : '';
}

export function formatDayMonth(value: DateInput): string {
    const d = toDate(value);
    return d ? DAY_MONTH.format(d) : '';
}
