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
 * Going back pops: the history is cut at the page returned to, so Back from
 * B to A doesn't leave B behind as A's own Back target (the two records
 * bounced between each other forever). Sign-in pages are never recorded or
 * returned to.
 *
 * Stored in sessionStorage (per tab); every access is wrapped so a blocked
 * store just means the fallback is used.
 */

import { useCallback, useEffect } from 'react';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { PUBLIC_ROUTES } from '@/lib/login-redirect';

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

/** Sign-in, registration, password reset and SSO pages: going "back" to one
 *  signs you out of the flow or loops through a redirect. */
const isAuthPage = (path: string) => PUBLIC_ROUTES.includes(path) || path === '/sso' || path.startsWith('/sso/');

/** Add `loc` to the history. A change of query on the same path (tab
 *  switches, filters) updates the last entry instead of adding one. Auth
 *  pages aren't recorded. */
export function recordLocation(list: string[], loc: string): string[] {
    if (isAuthPage(pathOf(loc))) return list;
    const last = list[list.length - 1];
    if (last === loc) return list;
    if (last !== undefined && pathOf(last) === pathOf(loc)) return [...list.slice(0, -1), loc];
    return [...list, loc];
}

/** Forms are never a Back target: returning to a create / edit form after
 *  saving it would reopen it. */
const isForm = (path: string) => /\/(new|edit)$/.test(path);

/** Where Back from `recordPath` goes: the most recent page that isn't under
 *  `recordPath` (the record's own pages, the current one among them), a
 *  form or an auth page, with the history cut just before it (the tracker
 *  records the target again on arrival). Null if there's none. */
export function backTarget(list: string[], recordPath: string): { target: string; rest: string[] } | null {
    for (let i = list.length - 1; i >= 0; i--) {
        const path = pathOf(list[i]);
        if (path === recordPath || path.startsWith(recordPath + '/')) continue;
        if (isForm(path) || isAuthPage(path)) continue;
        return { target: list[i], rest: list.slice(0, i) };
    }
    return null;
}

/** The page Back from `recordPath` returns to; null if none. */
export function previousPage(list: string[], recordPath: string): string | null {
    return backTarget(list, recordPath)?.target ?? null;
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
        const back = backTarget(read(), recordPath);
        if (!back) {
            router.push(fallback());
            return;
        }
        write(back.rest);
        router.push(back.target);
    }, [router, recordPath, fallback]);
}
