/**
 * Pure helpers for the /help page: the table of contents, stamping the
 * backend's section anchors onto the rendered headings, the scroll-spy and
 * search-snippet highlighting.
 *
 * Anchors are computed once, by the backend (routers/help.py parse_sections),
 * and returned with the guide as `sections`; nothing here re-slugs a heading,
 * so the TOC, search hits and the header "?" deep links always agree.
 */

export interface HelpSection {
    level: number;
    title: string;
    anchor: string;
}

/** `/help?doc=user#findings` */
export function helpHref(doc: string, anchor?: string | null): string {
    return `/help?doc=${encodeURIComponent(doc)}${anchor ? `#${encodeURIComponent(anchor)}` : ''}`;
}

/** The TOC entries: the h2 / h3 sections (the h1 is the guide's title). */
export function tocEntries(sections: HelpSection[]): HelpSection[] {
    return sections.filter(s => s.level === 2 || s.level === 3);
}

/** Heading text reduced to letters and digits, for matching a rendered
 *  heading to its section whatever markup or icons the renderer added. */
export function normalizeHeading(text: string): string {
    return text.toLowerCase().replace(/[^a-z0-9]+/g, '');
}

/**
 * Pair each rendered heading (by its text, in document order) with a section
 * anchor. Walks both lists in order and matches on normalized text, so a
 * heading the backend didn't parse (or vice versa) is skipped rather than
 * shifting every anchor after it. Unmatched headings get null.
 */
export function matchHeadingAnchors(headingTexts: string[], sections: HelpSection[]): (string | null)[] {
    let next = 0;
    return headingTexts.map(text => {
        const key = normalizeHeading(text);
        for (let i = next; i < sections.length; i++) {
            if (normalizeHeading(sections[i].title) === key) {
                next = i + 1;
                return sections[i].anchor;
            }
        }
        return null;
    });
}

/**
 * The section being read: the last heading whose top has scrolled above
 * `offset` px from the viewport top, else the first one. `tops` are
 * viewport-relative (getBoundingClientRect().top), in document order.
 */
export function activeAnchor(tops: { anchor: string; top: number }[], offset = 120): string | null {
    if (!tops.length) return null;
    let current = tops[0].anchor;
    for (const t of tops) {
        if (t.top - offset <= 0) current = t.anchor;
        else break;
    }
    return current;
}

/** The query's words, lowercased and deduplicated (as the backend splits them). */
export function searchTerms(query: string): string[] {
    return Array.from(new Set(query.toLowerCase().split(/\s+/).filter(Boolean)));
}

/** Split `text` into runs, marking the case-insensitive matches of any term. */
export function highlightParts(text: string, query: string): { text: string; hit: boolean }[] {
    const terms = searchTerms(query).sort((a, b) => b.length - a.length);
    if (!terms.length || !text) return text ? [{ text, hit: false }] : [];
    const re = new RegExp(`(${terms.map(t => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')})`, 'gi');
    const parts: { text: string; hit: boolean }[] = [];
    let last = 0;
    for (const m of text.matchAll(re)) {
        const at = m.index ?? 0;
        if (at > last) parts.push({ text: text.slice(last, at), hit: false });
        parts.push({ text: m[0], hit: true });
        last = at + m[0].length;
    }
    if (last < text.length) parts.push({ text: text.slice(last), hit: false });
    return parts;
}
