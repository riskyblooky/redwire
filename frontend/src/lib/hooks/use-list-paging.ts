'use client';

import { useCallback, useEffect, useState } from 'react';
import { pagingWindow, parsePagingMode, type PagingMode } from '@/lib/list-paging';
import { useUiPreferences } from './use-ui-preferences';

/** The user's paging preference (Profile → Lists): pages until it loads. */
export function usePagingMode(): PagingMode {
    const { data } = useUiPreferences();
    return parsePagingMode(data?.list_paging);
}

interface ListPagingOptions {
    /** 1-based page (the URL's, for useListParams lists). */
    page: number;
    /** Rows per page; in infinite mode, rows per chunk. */
    size: number;
    setPage: (page: number) => void;
    setSize?: (size: number) => void;
    /** Anything whose change starts the list over at the top (search,
     *  filters, sort): pass the list's URL state or a tuple of them. */
    resetKey: unknown;
    /** Force a mode (a list that only pages). Default: the user's preference. */
    mode?: PagingMode;
    /** The most rows one request may ask for: the endpoint's ``limit`` cap,
     *  ``LIST_ROW_CAPS.<list>.max`` (lib/list-row-caps). */
    maxRows: number;
}

/**
 * One server-paged list's paging, in the user's chosen mode (lib/list-paging).
 *
 * Pass ``request`` (``{skip, limit}``) to the list's query and spread
 * ``pager`` into ``<ListPagination>``: in pages mode it's the usual bar, in
 * infinite mode a footer that loads the next chunk when it scrolls into view
 * (with a Load more button). The list's query should keep the previous data
 * while the next window loads (``placeholderData: prev``) so rows don't
 * blink out.
 */
export function useListPaging({ page, size, setPage, setSize, resetKey, mode: forced, maxRows }: ListPagingOptions) {
    const preferred = usePagingMode();
    const mode = forced ?? preferred;
    const infinite = mode === 'infinite';
    const [loaded, setLoaded] = useState(1);

    // A new search / filter / sort (or a mode switch) starts at the top.
    const key = JSON.stringify(resetKey ?? null);
    useEffect(() => { setLoaded(1); }, [key, mode]);

    // Infinite lists don't keep a page in the URL.
    useEffect(() => {
        if (infinite && page !== 1) setPage(1);
    }, [infinite, page]); // eslint-disable-line react-hooks/exhaustive-deps

    const request = pagingWindow(mode, page, size, loaded, maxRows);
    const loadMore = useCallback(() => setLoaded((n) => n + 1), []);

    return {
        mode,
        infinite,
        request,
        /** Spread into ``<ListPagination>`` (add ``total`` and ``isFetching``). */
        pager: {
            page: infinite ? 1 : page,
            pageSize: size,
            onPageChange: setPage,
            onPageSizeChange: setSize,
            infinite: infinite ? { limit: request.limit, maxRows, onLoadMore: loadMore } : undefined,
        },
    };
}
