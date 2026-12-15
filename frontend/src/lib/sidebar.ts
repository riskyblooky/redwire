/**
 * Sidebar pins and recents — pure helpers plus the per-browser recents store.
 *
 * Pins live server-side in the user's preferences (GET/PUT /users/me/preferences,
 * hooks in lib/hooks/use-ui-preferences.ts) so they follow the user across
 * browsers. Recents are per-browser localStorage, keyed by user id, because a
 * write on every page visit isn't worth a server round trip; clearSession
 * drops them (lib/prefs USER_PREF_PREFIXES).
 */
import { readJsonPref, writeJsonPref } from '@/lib/prefs';

export type PinKind = 'nav' | 'engagement' | 'finding' | 'testcase';
export type RecordKind = Exclude<PinKind, 'nav'>;

export interface PinnedItem {
    kind: PinKind;
    /** Record id, or the page path for a nav pin. */
    key: string;
    label: string;
    href: string;
}

export interface RecentItem {
    kind: RecordKind;
    key: string;
    label: string;
    href: string;
    /** Epoch ms of the last visit. */
    at: number;
}

export const MAX_PINS = 20;
export const MAX_RECENTS = 8;
/** How many recents the sidebar shows. */
export const SHOWN_RECENTS = 5;
/** Matches the server's label cap (schemas/ui_preferences.py). */
const LABEL_MAX = 255;

export const RECENTS_KEY_PREFIX = 'redwire_recent_items';
export const RECENTS_EVENT = 'redwire:recents';

const sameItem = (a: { kind: string; key: string }, b: { kind: string; key: string }) =>
    a.kind === b.kind && a.key === b.key;

export function clipLabel(label: string): string {
    const t = (label || '').trim() || 'Untitled';
    return t.length > LABEL_MAX ? t.slice(0, LABEL_MAX - 1) + '…' : t;
}

/** Move (or add) ``item`` to the front, newest first, capped at ``max``. */
export function addRecent(list: RecentItem[], item: RecentItem, max = MAX_RECENTS): RecentItem[] {
    return [item, ...list.filter(r => !sameItem(r, item))].slice(0, max);
}

export function isPinned(pins: PinnedItem[], item: { kind: string; key: string }): boolean {
    return pins.some(p => sameItem(p, item));
}

/** Pin ``item`` (appended) or unpin it if already pinned. A full list refuses
 *  the add and returns the same array, so the caller can say so. */
export function togglePin(pins: PinnedItem[], item: PinnedItem, max = MAX_PINS): PinnedItem[] {
    if (isPinned(pins, item)) return pins.filter(p => !sameItem(p, item));
    if (pins.length >= max) return pins;
    return [...pins, { ...item, label: clipLabel(item.label) }];
}

/** Refresh a pinned record's label (it's a snapshot from when it was pinned);
 *  returns null when nothing changed, so no write is needed. */
export function relabelPin(pins: PinnedItem[], item: { kind: string; key: string; label: string }): PinnedItem[] | null {
    const label = clipLabel(item.label);
    const hit = pins.find(p => sameItem(p, item));
    if (!hit || hit.label === label) return null;
    return pins.map(p => (sameItem(p, item) ? { ...p, label } : p));
}

/** Recents without the ones already pinned (they show in Pinned). */
export function visibleRecents(recents: RecentItem[], pins: PinnedItem[], n = SHOWN_RECENTS): RecentItem[] {
    return recents.filter(r => !isPinned(pins, r)).slice(0, n);
}

export interface NavSection<T> { id: string; label: string; items: T[] }

/** Group nav items into labelled sections in ``order``, dropping empty ones
 *  and the hrefs in ``exclude`` (shown under Pinned instead). Items whose
 *  section isn't listed go last under "More". */
export function groupNav<T extends { href: string; section: string }>(
    items: T[], order: { id: string; label: string }[], exclude: Set<string> = new Set(),
): NavSection<T>[] {
    const known = new Set(order.map(o => o.id));
    const sections = [...order, { id: '__more', label: 'More' }].map(o => ({
        ...o,
        items: items.filter(i => !exclude.has(i.href) && (o.id === '__more' ? !known.has(i.section) : i.section === o.id)),
    }));
    return sections.filter(s => s.items.length > 0);
}

/** Href for a record kind (detail page). */
export function recordHref(kind: RecordKind, id: string): string {
    const base = kind === 'engagement' ? '/engagements' : kind === 'finding' ? '/findings' : '/testcases';
    return `${base}/${encodeURIComponent(id)}`;
}

// ── Per-browser recents store ──────────────────────────────────────────────

const recentsKey = (userId: string) => `${RECENTS_KEY_PREFIX}_${userId}`;

function sanitize(raw: unknown): RecentItem[] {
    if (!Array.isArray(raw)) return [];
    return raw.filter((r): r is RecentItem =>
        !!r && typeof r === 'object'
        && ['engagement', 'finding', 'testcase'].includes((r as RecentItem).kind)
        && typeof (r as RecentItem).key === 'string' && typeof (r as RecentItem).label === 'string'
        && typeof (r as RecentItem).href === 'string' && (r as RecentItem).href.startsWith('/')
        && !(r as RecentItem).href.startsWith('//'),
    ).slice(0, MAX_RECENTS);
}

export function readRecents(userId: string | undefined): RecentItem[] {
    if (!userId) return [];
    return sanitize(readJsonPref<unknown>(recentsKey(userId), []));
}

/** Record a visit to a record's page and tell mounted sidebars. */
export function recordRecent(userId: string | undefined, kind: RecordKind, id: string, label: string): void {
    if (!userId || !id) return;
    const item: RecentItem = { kind, key: id, label: clipLabel(label), href: recordHref(kind, id), at: Date.now() };
    const current = readRecents(userId);
    if (current[0] && sameItem(current[0], item) && current[0].label === item.label) return;
    writeJsonPref(recentsKey(userId), addRecent(current, item));
    try { window.dispatchEvent(new CustomEvent(RECENTS_EVENT)); } catch { /* SSR / no window */ }
}

export function forgetRecent(userId: string | undefined, kind: RecordKind, id: string): void {
    if (!userId) return;
    writeJsonPref(recentsKey(userId), readRecents(userId).filter(r => !(r.kind === kind && r.key === id)));
    try { window.dispatchEvent(new CustomEvent(RECENTS_EVENT)); } catch { /* SSR / no window */ }
}
