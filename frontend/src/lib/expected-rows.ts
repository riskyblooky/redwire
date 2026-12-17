/**
 * How many placeholder rows a loading list draws, so its skeleton takes the
 * space the loaded rows will and nothing below it moves when they land.
 *
 * - A list whose size is already cached (an engagement tab reads the tab
 *   badge counts, ``useEngagementCounts``) passes it as ``known``: the
 *   skeleton draws ``min(known - skip, cap)`` rows, none when it is 0. With a
 *   filter applied ``known`` is an upper bound, which is fine.
 * - A list with no count before its first load passes a ``key``: the rows it
 *   rendered last time (and its total, for the pager) are kept in a
 *   ``redwire_rows_<user id>_<key>`` pref and drawn next time, capped at
 *   ``cap``.
 * - Otherwise ``fallback`` rows.
 *
 * The hook is ``useExpectedRows`` (lib/hooks/use-expected-rows). Size each row
 * to the real one (``TableRowsSkeleton rowHeight`` /
 * ``headerHeight``, ``CardGridSkeleton cardHeight``). Rows whose height
 * depends on their data (wrapped titles, badge rows) can also pass
 * ``bodyRef``: the loaded body's average row height is remembered with the
 * count and returned as ``rowHeight`` for the next visit.
 */
import { readJsonPref } from '@/lib/prefs';

/** Pref prefix of the remembered counts (cleared on sign-out, lib/prefs). */
export const EXPECTED_ROWS_PREFIX = 'redwire_rows_';

export interface Remembered {
    rows: number;
    /** The list's total (X-Total-Count) then, for the pager under it. */
    total?: number;
    /** Average rendered row height in px (with ``bodyRef``). */
    rowHeight?: number;
}

export function count(n: unknown): number | null {
    return typeof n === 'number' && Number.isFinite(n) && n >= 0 ? Math.floor(n) : null;
}

/** A plausible row height in px, else null. */
export function height(n: unknown): number | null {
    return typeof n === 'number' && Number.isFinite(n) && n >= 16 && n <= 400 ? Math.round(n * 100) / 100 : null;
}

/** The pure rule (see the module doc). */
export function expectedRows({ known, remembered, skip = 0, cap, fallback, knownIsExact = true }: {
    /** Rows the list holds, when a count is already cached. */
    known?: number | null;
    /** Rows it rendered last time. */
    remembered?: number | null;
    /** Rows before the first one shown (pages mode, page > 1). */
    skip?: number;
    /** The most rows the first render shows (the page size). */
    cap?: number;
    fallback: number;
    /** False when the list shows fewer rows than ``known`` in a way only the
     *  last render knows (a collapsed tree): draw the smaller of the two. */
    knownIsExact?: boolean;
}): number {
    const max = count(cap) ?? Infinity;
    const k = count(known);
    const r = count(remembered);
    if (k !== null) {
        const left = Math.max(0, k - Math.max(0, skip));
        return Math.min(left, knownIsExact ? left : (r ?? left), max);
    }
    return Math.min(r ?? fallback, max);
}

/** The pref a list's remembered count lives in (per user, per list). */
export function rememberedKey(userId: string | null | undefined, key: string | null): string | null {
    return userId && key ? `${EXPECTED_ROWS_PREFIX}${userId}_${key}` : null;
}

export function readRemembered(prefKey: string | null): Remembered | null {
    if (!prefKey) return null;
    const raw = readJsonPref<unknown>(prefKey, null);
    if (!raw || typeof raw !== 'object') return null;
    const o = raw as Record<string, unknown>;
    const rows = count(o.rows);
    if (rows === null) return null;
    const out: Remembered = { rows };
    const total = count(o.total);
    if (total !== null) out.total = total;
    const rowHeight = height(o.rowHeight);
    if (rowHeight !== null) out.rowHeight = rowHeight;
    return out;
}
