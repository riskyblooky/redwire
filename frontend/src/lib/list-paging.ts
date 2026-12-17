/**
 * How a server-paged list pages, per the user's Profile preference
 * (``ui_preferences.list_paging``):
 *
 * - ``pages``: numbered pages, the page in the URL (``?page=3``).
 * - ``infinite``: rows appended as you scroll. The list asks for one growing
 *   window from the top (``skip=0``, ``limit`` = chunks loaded x page size), so a
 *   live refresh, a delete or a selection sees one consistent set of rows,
 *   with no duplicates or gaps when rows are added between chunks. The page
 *   isn't in the URL (filters and sort still are).
 *
 * The window stops at the list's endpoint's per-request cap (``maxRows``, from
 * lib/list-row-caps); past it the footer says so and the user narrows the
 * filters or switches to pages.
 *
 * Pure functions here; the React hook is ``useListPaging``.
 */
import { toSkipLimit } from './list-params';

export type PagingMode = 'pages' | 'infinite';
export const PAGING_MODES: readonly PagingMode[] = ['pages', 'infinite'];

/** The backend's default per-request cap, MAX_LIST_LIMIT (as lib/fetch-all's
 *  MAX_PAGE_SIZE). A list whose endpoint caps lower passes its own ``maxRows``. */
export const INFINITE_MAX_ROWS = 500;

export function parsePagingMode(raw: unknown): PagingMode {
    return raw === 'infinite' ? 'infinite' : 'pages';
}

/** The request window: the current page, or every chunk loaded so far. */
export function pagingWindow(
    mode: PagingMode, page: number, size: number, loaded: number, maxRows: number = INFINITE_MAX_ROWS,
): { skip: number; limit: number } {
    if (mode === 'pages') return toSkipLimit(page, size);
    const step = Math.max(1, size);
    return { skip: 0, limit: Math.min(maxRows, Math.max(1, loaded) * step) };
}

/** Where an infinite list stands for ``total`` matching rows, the current
 *  window ``limit`` and the list's cap ``maxRows``. */
export function infiniteProgress(total: number, limit: number, step: number, maxRows: number = INFINITE_MAX_ROWS): {
    /** Rows on screen. */
    shown: number;
    /** More rows can be loaded. */
    hasMore: boolean;
    /** Rows exist past the cap, so they can't be loaded here. */
    capped: boolean;
    /** How many the next chunk adds. */
    next: number;
} {
    const shown = Math.min(Math.max(0, total), limit);
    const capped = total > limit && limit >= maxRows;
    const hasMore = total > limit && !capped;
    const next = hasMore ? Math.min(step, total - limit, maxRows - limit) : 0;
    return { shown, hasMore, capped, next };
}
