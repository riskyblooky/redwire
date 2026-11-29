import { useEffect, useState } from 'react';

import { PAGE_SIZES } from './list-params';

/** One page of an already-loaded list. `page` is clamped into range, so a
 *  page emptied by a delete or a narrower filter shows the last one left. */
export function clientPage<T>(rows: T[], page: number, pageSize: number): { rows: T[]; page: number } {
    const pages = Math.max(1, Math.ceil(rows.length / pageSize));
    const current = Math.min(Math.max(1, page), pages);
    return { rows: rows.slice((current - 1) * pageSize, current * pageSize), page: current };
}

/**
 * Pages a list the browser already holds, for the short admin lists whose
 * stats and filters need every row (users, API tokens, registration codes,
 * automation rules). Returns the visible rows and the props for
 * `<ListPagination>`. Back to page 1 whenever `resetKey` changes (pass the
 * search and filters).
 */
export function useClientPage<T>(rows: T[], resetKey?: unknown) {
    const [page, setPage] = useState(1);
    const [pageSize, setPageSize] = useState<number>(PAGE_SIZES[0]);
    const key = JSON.stringify(resetKey ?? null);
    useEffect(() => setPage(1), [key]);
    const view = clientPage(rows, page, pageSize);
    return {
        rows: view.rows,
        pager: {
            page: view.page,
            pageSize,
            total: rows.length,
            onPageChange: setPage,
            onPageSizeChange: (size: number) => { setPageSize(size); setPage(1); },
        },
    };
}
