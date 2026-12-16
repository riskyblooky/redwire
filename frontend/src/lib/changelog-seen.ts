/**
 * "What's New" bookkeeping for the sidebar dot and the /changelog page.
 *
 * The user's `changelog_seen_version` (UI preferences, server-side) is the
 * newest release they had when they last opened /changelog. It is separate
 * from the one-time What's New popup (User.last_seen_version), which marks a
 * release seen the moment it's dismissed: the dot stays until the notes page
 * itself has been opened.
 */

/** "2.3.0" -> [2, 3, 0]; a non-numeric part counts as 0 (as backend/version.py). */
function parts(v: string): number[] {
    return (v || '0').split('.').map((p) => {
        const n = Number.parseInt(p, 10);
        return Number.isFinite(n) ? n : 0;
    });
}

/** Negative when a < b, 0 when equal (missing parts are 0), positive when a > b. */
export function compareVersions(a: string, b: string): number {
    const x = parts(a), y = parts(b);
    for (let i = 0; i < Math.max(x.length, y.length); i++) {
        const d = (x[i] ?? 0) - (y[i] ?? 0);
        if (d !== 0) return d;
    }
    return 0;
}

/** The newest of the running version and the changelog's entries. */
export function latestVersion(current: string | undefined, entries: { version: string }[] = []): string | null {
    let best: string | null = current || null;
    for (const e of entries) {
        if (!best || compareVersions(e.version, best) > 0) best = e.version;
    }
    return best;
}

/** True when `latest` is a release this user hasn't opened the notes for.
 *  Never having opened /changelog counts as unseen. */
export function hasUnseenRelease(latest: string | null | undefined, seen: string | null | undefined): boolean {
    if (!latest) return false;
    return !seen || compareVersions(latest, seen) > 0;
}

/** How many of the (newest-first) entries are newer than `seen`. Zero when
 *  there's no baseline: a first visit has no "since your last visit". */
export function countNewSince(entries: { version: string }[], seen: string | null | undefined): number {
    if (!seen) return 0;
    let n = 0;
    for (const e of entries) {
        if (compareVersions(e.version, seen) > 0) n++;
        else break;
    }
    return n;
}

/** Releases shown expanded on /changelog: at least this many, and every new one. */
export const EXPANDED_RELEASES = 3;
