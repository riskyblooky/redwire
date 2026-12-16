'use client';

/**
 * In-app page history for detail pages' Back buttons.
 *
 * A detail page reached from a pin, a recent item, search or a link
 * elsewhere has no `?engagementId=` to return to, so Back used to land on
 * the root list (/findings). `NavHistoryTracker` (mounted once in
 * Providers) records the pages visited in this tab; `useGoBack` returns to
 * the last one that isn't the record itself (its view / edit pages) or a
 * create / edit form, and falls back to a page the caller chooses (the
 * record's engagement tab) when there is none, e.g. in a fresh tab.
 *
 * Stored in sessionStorage (per tab); every access is wrapped so a blocked
 * store just means the fallback is used.
 */

import { useCallback, useEffect } from 'react';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';

const KEY = 'redwire_nav_history';
const MAX = 30;

function read(): string[] {
    try {
        const raw = sessionStorage.getItem(KEY);
        const list: unknown = raw ? JSON.parse(raw) : [];
        return Array.isArray(list) ? list.filter((x): x is string => typeof x === 'string') : [];
    } catch {
        return [];
    }
}

function write(list: string[]) {
    try { sessionStorage.setItem(KEY, JSON.stringify(list.slice(-MAX))); } catch { /* storage blocked */ }
}

const pathOf = (loc: string) => loc.split('?')[0].split('#')[0];

/** Add `loc` to the history. A change of query on the same path (tab
 *  switches, filters) updates the last entry instead of adding one. */
export function recordLocation(list: string[], loc: string): string[] {
    const last = list[list.length - 1];
    if (last === loc) return list;
    if (last !== undefined && pathOf(last) === pathOf(loc)) return [...list.slice(0, -1), loc];
    return [...list, loc];
}

/** Forms are never a Back target: returning to a create / edit form after
 *  saving it would reopen it. */
const isForm = (path: string) => /\/(new|edit)$/.test(path);

/** The most recent page before the current one that isn't under
 *  `recordPath` (the record's own pages) or a form; null if none. */
export function previousPage(list: string[], recordPath: string): string | null {
    for (let i = list.length - 2; i >= 0; i--) {
        const path = pathOf(list[i]);
        if (path === recordPath || path.startsWith(recordPath + '/')) continue;
        if (isForm(path)) continue;
        return list[i];
    }
    return null;
}

export function NavHistoryTracker() {
    const pathname = usePathname();
    const search = useSearchParams()?.toString() ?? '';
    useEffect(() => {
        if (!pathname) return;
        write(recordLocation(read(), search ? `${pathname}?${search}` : pathname));
    }, [pathname, search]);
    return null;
}

/**
 * Back for a record's detail page: the last page visited before it, else
 * `fallback()` (read at click time, so it can use data loaded since).
 */
export function useGoBack(recordPath: string, fallback: () => string): () => void {
    const router = useRouter();
    return useCallback(() => {
        router.push(previousPage(read(), recordPath) ?? fallback());
    }, [router, recordPath, fallback]);
}
