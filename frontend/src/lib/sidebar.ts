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

/** Pinnable kinds; the server validates the same list (schemas/ui_preferences.py PinKind). */
export const RECORD_KINDS = ['engagement', 'finding', 'testcase', 'note', 'vault_item', 'asset', 'evidence', 'cleanup'] as const;
export type RecordKind = typeof RECORD_KINDS[number];
export type PinKind = 'nav' | RecordKind;

/** Kinds whose link goes through their engagement's page (no route of their own). */
const ENGAGEMENT_SCOPED: ReadonlySet<RecordKind> = new Set(['note', 'vault_item', 'evidence', 'cleanup']);

export interface PinnedItem {
    kind: PinKind;
    /** Record id, or the page path for a nav pin. */
    key: string;
    label: string;
    href: string;
    /** The record's engagement, the pin's second line (records inside an engagement only). */
    engagement_name?: string | null;
}

export interface RecentItem {
    kind: RecordKind;
    key: string;
    label: string;
    href: string;
    /** Epoch ms of the last visit. */
    at: number;
    engagement_name?: string;
}

/** Where a record lives; the engagement is needed for notes, vault items,
 *  evidence and cleanup artifacts (their links go through it) and names the
 *  pin's second line. */
export interface RecordContext {
    engagementId?: string | null;
    engagementName?: string | null;
}

// ── Sidebar sections ───────────────────────────────────────────────────────

/** Every sidebar section, in order, with its title: rename a section here.
 *  The ids are what users' collapsed state stores (the server accepts these
 *  only: schemas/ui_preferences.py SidebarSection), so never change an id —
 *  they predate the titles (work = Ops, knowledge = Intel, operations =
 *  Arsenal, admin = Command). */
export const SIDEBAR_SECTIONS = [
    { id: 'pinned', label: 'Pinned' },
    { id: 'work', label: 'Ops' },
    { id: 'knowledge', label: 'Intel' },
    { id: 'operations', label: 'Arsenal' },
    { id: 'admin', label: 'Command' },
    { id: 'plugins', label: 'Plugins' },
    { id: 'recent', label: 'Recent' },
] as const;
export type SidebarSectionId = typeof SIDEBAR_SECTIONS[number]['id'];
export const SECTION_TITLES = Object.fromEntries(SIDEBAR_SECTIONS.map(s => [s.id, s.label])) as Record<SidebarSectionId, string>;
/** The sections that group nav pages (the rest are Pinned, Plugins, Recent), in order. */
export const NAV_SECTIONS = SIDEBAR_SECTIONS.filter(s => ['work', 'knowledge', 'operations', 'admin'].includes(s.id));

export function isSectionId(id: string): id is SidebarSectionId {
    return SIDEBAR_SECTIONS.some(s => s.id === id);
}

/** Collapse or expand ``id``; kept in sidebar order, once each. */
export function toggleSection(collapsed: readonly string[], id: SidebarSectionId): SidebarSectionId[] {
    const next = new Set(collapsed.filter(isSectionId));
    if (next.has(id)) next.delete(id); else next.add(id);
    return SIDEBAR_SECTIONS.map(s => s.id).filter(s => next.has(s));
}

export const MAX_PINS = 20;
export const MAX_RECENTS = 8;
/** How many recents the sidebar shows. */
export const SHOWN_RECENTS = 5;
/** Matches the server's label and engagement_name cap (schemas/ui_preferences.py). */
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

/** The engagement line as the server takes it: none for nav / engagement
 *  pins or when unknown, else clipped to the cap. */
export function clipEngagementName(kind: string, name: string | null | undefined): string | undefined {
    if (kind === 'nav' || kind === 'engagement') return undefined;
    const t = (name || '').trim();
    if (!t) return undefined;
    return t.length > LABEL_MAX ? t.slice(0, LABEL_MAX - 1) + '…' : t;
}

/** The pin for a record (label and engagement line clipped to the server's caps). */
export function recordPin(kind: RecordKind, id: string, label: string, ctx: RecordContext = {}): PinnedItem {
    const engagement_name = clipEngagementName(kind, ctx.engagementName);
    return {
        kind, key: id, label: clipLabel(label), href: recordHref(kind, id, ctx.engagementId),
        ...(engagement_name ? { engagement_name } : {}),
    };
}

/** Refresh a pinned record's label and engagement line (snapshots from when it
 *  was pinned); ``engagement_name`` undefined leaves that line alone. Returns
 *  null when nothing changed, so no write is needed. */
export function relabelPin(
    pins: PinnedItem[], item: { kind: string; key: string; label: string; engagement_name?: string | null },
): PinnedItem[] | null {
    const label = clipLabel(item.label);
    const hit = pins.find(p => sameItem(p, item));
    if (!hit) return null;
    const eng = item.engagement_name === undefined ? hit.engagement_name ?? undefined : clipEngagementName(hit.kind, item.engagement_name);
    if (hit.label === label && (hit.engagement_name ?? undefined) === eng) return null;
    return pins.map(p => {
        if (!sameItem(p, item)) return p;
        const { engagement_name: _old, ...rest } = p;
        return { ...rest, label, ...(eng ? { engagement_name: eng } : {}) };
    });
}

/** Move the pin at ``from`` to index ``to`` (clamped); the same array back
 *  when nothing moves, so the caller can skip the write. */
export function movePin(pins: PinnedItem[], from: number, to: number): PinnedItem[] {
    const dest = Math.max(0, Math.min(pins.length - 1, to));
    if (from < 0 || from >= pins.length || dest === from) return pins;
    const next = [...pins];
    const [item] = next.splice(from, 1);
    next.splice(dest, 0, item);
    return next;
}

/** Whether a pinned link points at the page being shown: the path matches and
 *  every query parameter the link sets (``?tab=notes&noteId=…``) is present.
 *  Nav pins also match their sub-pages. */
export function isPinActive(pin: Pick<PinnedItem, 'kind' | 'href'>, pathname: string | null, search: URLSearchParams | null): boolean {
    if (!pathname) return false;
    const [path, query] = pin.href.split('?', 2);
    if (pin.kind === 'nav') return pathname === path || pathname.startsWith(path + '/');
    if (pathname !== path) return false;
    if (!query) return true;
    if (!search) return false;
    for (const [k, v] of new URLSearchParams(query)) if (search.get(k) !== v) return false;
    return true;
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

/** Href for a record (its detail page, or its view on the engagement page).
 *  Notes, vault items, evidence and cleanup artifacts need ``engagementId``. */
export function recordHref(kind: RecordKind, id: string, engagementId?: string | null): string {
    const i = encodeURIComponent(id);
    const e = encodeURIComponent(engagementId || '');
    switch (kind) {
        case 'engagement': return `/engagements/${i}`;
        case 'finding': return `/findings/${i}`;
        case 'testcase': return `/testcases/${i}`;
        case 'asset': return `/assets/${i}`;
        case 'note': return `/engagements/${e}?tab=notes&noteId=${i}`;
        case 'vault_item': return `/engagements/${e}?tab=vault&vaultItemId=${i}`;
        case 'evidence': return `/engagements/${e}/evidence/${i}`;
        case 'cleanup': return `/engagements/${e}?tab=cleanup&cleanupId=${i}`;
    }
}

/** Whether a record can be linked: engagement-scoped kinds need their engagement. */
export function canLinkRecord(kind: RecordKind, id: string | undefined, engagementId?: string | null): boolean {
    return !!id && (!ENGAGEMENT_SCOPED.has(kind) || !!engagementId);
}

/** The pin for a nav page (``key`` is its path). */
export function navPin(href: string, title: string): PinnedItem {
    return { kind: 'nav', key: href, label: clipLabel(title), href };
}

/** The nav page ``pathname`` is on (itself or a sub-page; the longest match),
 *  among the pages the user can see. */
export function navPageFor<T extends { href: string }>(pathname: string | null, pages: readonly T[]): T | null {
    if (!pathname) return null;
    let best: T | null = null;
    for (const p of pages) {
        if ((pathname === p.href || pathname.startsWith(p.href + '/')) && (!best || p.href.length > best.href.length)) best = p;
    }
    return best;
}

/** Global-search result kinds (lib/search-categories.ts) that are pinnable records. */
const SEARCH_CATEGORY_KINDS: Record<string, RecordKind> = {
    engagements: 'engagement', findings: 'finding', testcases: 'testcase', assets: 'asset',
    notes: 'note', vault: 'vault_item', evidence: 'evidence', cleanup: 'cleanup',
};

/** The pin for a global-search hit, or null when its kind isn't pinnable. Hits
 *  carry no engagement id: engagement-scoped kinds read it off the hit's link
 *  (``/engagements/<id>…``). */
export function searchHitPin(hit: { category: string; id: string; title: string; url: string; engagement_name?: string | null }): PinnedItem | null {
    const kind = SEARCH_CATEGORY_KINDS[hit.category];
    if (!kind) return null;
    const m = /^\/engagements\/([^/?#]+)/.exec(hit.url || '');
    let engagementId: string | null = null;
    try { engagementId = m ? decodeURIComponent(m[1]) : null; } catch { engagementId = null; }
    if (!canLinkRecord(kind, hit.id, engagementId)) return null;
    return recordPin(kind, hit.id, hit.title, { engagementId, engagementName: hit.engagement_name });
}

// ── Per-browser recents store ──────────────────────────────────────────────

const recentsKey = (userId: string) => `${RECENTS_KEY_PREFIX}_${userId}`;

function sanitize(raw: unknown): RecentItem[] {
    if (!Array.isArray(raw)) return [];
    return raw.filter((r): r is RecentItem =>
        !!r && typeof r === 'object'
        && (RECORD_KINDS as readonly string[]).includes((r as RecentItem).kind)
        && typeof (r as RecentItem).key === 'string' && typeof (r as RecentItem).label === 'string'
        && typeof (r as RecentItem).href === 'string' && (r as RecentItem).href.startsWith('/')
        && !(r as RecentItem).href.startsWith('//')
        && ((r as RecentItem).engagement_name === undefined || typeof (r as RecentItem).engagement_name === 'string'),
    ).slice(0, MAX_RECENTS);
}

export function readRecents(userId: string | undefined): RecentItem[] {
    if (!userId) return [];
    return sanitize(readJsonPref<unknown>(recentsKey(userId), []));
}

/** Record a visit to a record's page and tell mounted sidebars. */
export function recordRecent(
    userId: string | undefined, kind: RecordKind, id: string, label: string, ctx: RecordContext = {},
): void {
    if (!userId || !canLinkRecord(kind, id, ctx.engagementId)) return;
    const engagement_name = clipEngagementName(kind, ctx.engagementName);
    const item: RecentItem = {
        kind, key: id, label: clipLabel(label), href: recordHref(kind, id, ctx.engagementId), at: Date.now(),
        ...(engagement_name ? { engagement_name } : {}),
    };
    const current = readRecents(userId);
    if (current[0] && sameItem(current[0], item) && current[0].label === item.label
        && current[0].engagement_name === item.engagement_name) return;
    writeJsonPref(recentsKey(userId), addRecent(current, item));
    try { window.dispatchEvent(new CustomEvent(RECENTS_EVENT)); } catch { /* SSR / no window */ }
}

export function forgetRecent(userId: string | undefined, kind: RecordKind, id: string): void {
    if (!userId) return;
    writeJsonPref(recentsKey(userId), readRecents(userId).filter(r => !(r.kind === kind && r.key === id)));
    try { window.dispatchEvent(new CustomEvent(RECENTS_EVENT)); } catch { /* SSR / no window */ }
}
