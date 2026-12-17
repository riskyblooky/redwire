/**
 * Per-browser UI preferences in localStorage (sort, view mode, collapsed
 * panes, column choices, recent searches). Every key starts `redwire_`;
 * reads and writes never throw (private windows, blocked storage, SSR).
 *
 * The session itself (`access_token`, `engagement-context`) is not a pref:
 * lib/api.ts owns it. `clearSession` also calls `clearUserPrefs()` to drop
 * what reveals one user's work to the next person on the browser.
 */

/** Old key -> new key, read once as a fallback and removed on the next write. */
const LEGACY: Record<string, string> = {
    redwire_vault_view_mode: 'vault-view-mode',
    redwire_sidebar_collapsed: 'sidebar-collapsed',
    redwire_comment_rail_collapsed: 'rw-comment-rail-collapsed',
    redwire_comment_rail_width: 'rw-comment-rail-width',
    redwire_editor_toolbar_more: 'rw-editor-toolbar-more',
    redwire_recent_searches: 'rw_recent_searches',
    redwire_right_pane_finding: 'finding-detail-right-pane',
    redwire_right_pane_testcase: 'testcase-detail-right-pane',
};

export function readPref(key: string): string | null {
    if (typeof window === 'undefined') return null;
    try {
        const value = localStorage.getItem(key);
        if (value !== null || !LEGACY[key]) return value;
        return localStorage.getItem(LEGACY[key]);
    } catch {
        return null;
    }
}

export function writePref(key: string, value: string): void {
    if (typeof window === 'undefined') return;
    try {
        localStorage.setItem(key, value);
        if (LEGACY[key]) localStorage.removeItem(LEGACY[key]);
    } catch { /* storage unavailable */ }
}

export function readJsonPref<T>(key: string, fallback: T): T {
    const raw = readPref(key);
    if (raw === null) return fallback;
    try { return JSON.parse(raw) as T; } catch { return fallback; }
}

export function writeJsonPref(key: string, value: unknown): void {
    writePref(key, JSON.stringify(value));
}

/** Prefs that carry one user's work (searches, expanded test-case trees,
 *  the sidebar's recently opened records, list sizes for skeletons). */
const USER_PREF_PREFIXES = ['redwire_recent_searches', 'redwire_tc_expanded', 'rw_recent_searches', 'redwire_recent_items', 'redwire_rows_'];

export function clearUserPrefs(): void {
    if (typeof window === 'undefined') return;
    try {
        for (const key of Object.keys(localStorage)) {
            if (USER_PREF_PREFIXES.some(p => key.startsWith(p))) localStorage.removeItem(key);
        }
    } catch { /* storage unavailable */ }
}
