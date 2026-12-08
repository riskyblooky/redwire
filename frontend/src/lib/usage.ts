'use client';

/**
 * Anonymous usage analytics: counts page views and tagged clicks by feature
 * name (see usage-features.ts) and sends the totals once a minute.
 *
 * A module-level singleton, not component state: DashboardLayout remounts on
 * every navigation. Sends only `{k, t, n}` (name, VIEW|CLICK, count). Does
 * nothing unless an admin has switched analytics on (GET /usage/config, read
 * at page load and every few minutes after).
 */
import { useEffect } from 'react';
import { usePathname, useSearchParams } from 'next/navigation';
import api from './api';
import { isActionKey, pageKey } from './usage-features';

type Kind = 'VIEW' | 'CLICK';

const FLUSH_MS = 60_000;
const CONFIG_MS = 5 * 60_000;
const queue = new Map<string, number>(); // `${kind}|${name}` → count
let enabled: boolean | null = null;      // null until /usage/config answers
let started = false;
let active = false;                      // a user is signed in
let lastPage: string | null = null;      // here, not in a ref: the layout remounts per navigation

function add(key: string, kind: Kind) {
    if (enabled === false || !active) return;
    const q = `${kind}|${key}`;
    queue.set(q, (queue.get(q) || 0) + 1);
}

function flush() {
    if (!queue.size || enabled !== true || !active) {
        if (enabled === false || !active) queue.clear();
        return;
    }
    const events = Array.from(queue, ([q, n]) => {
        const [t, k] = q.split('|');
        return { k, t, n: Math.min(n, 1000) };
    }).slice(0, 100);
    queue.clear();
    // skipAuthRefresh: an expired session here must never sign the user out.
    // keepalive (fetch adapter): the browser finishes the request even when
    // the page is closing or reloading, so the last minute isn't lost.
    api.post('/usage/events', { events }, {
        skipAuthRefresh: true, adapter: 'fetch', fetchOptions: { keepalive: true },
    }).catch(() => { /* a lost batch is fine */ });
}

function onClick(e: MouseEvent) {
    const el = (e.target as Element | null)?.closest?.('[data-track]');
    const key = el?.getAttribute('data-track');
    if (key && isActionKey(key)) add(key, 'CLICK');
}

function readConfig() {
    if (!active) return;
    api.get('/usage/config', { skipAuthRefresh: true })
        .then(r => { enabled = !!r.data?.enabled; })
        .catch(() => { if (enabled === null) enabled = false; })
        .finally(() => { if (!enabled) queue.clear(); });
}

/** Apply a setting change made in this browser (Admin → Usage) right away. */
export function setUsageEnabled(on: boolean) {
    enabled = on;
    if (!on) queue.clear();
    else if (lastPage) add(lastPage, 'VIEW'); // the page the switch was flipped on
}

function start() {
    if (started || typeof window === 'undefined') return;
    started = true;
    readConfig();
    window.setInterval(readConfig, CONFIG_MS);
    document.addEventListener('click', onClick, true);
    window.setInterval(flush, FLUSH_MS);
    document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden') flush(); });
    window.addEventListener('pagehide', flush);
}

/**
 * Mounted once from DashboardLayout. Starts the tracker while signed in and
 * counts a VIEW each time the page name changes (not on re-renders).
 */
export function useUsageTracking(signedIn: boolean) {
    const pathname = usePathname();
    const searchParams = useSearchParams();
    const tab = searchParams?.get('tab') ?? null;

    useEffect(() => {
        active = signedIn;
        if (signedIn) start();
        else queue.clear();
    }, [signedIn]);

    useEffect(() => {
        if (!signedIn) return;
        const key = pageKey(pathname, tab);
        if (key && key !== lastPage) add(key, 'VIEW');
        lastPage = key;
    }, [signedIn, pathname, tab]);
}
