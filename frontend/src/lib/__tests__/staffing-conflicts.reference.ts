/**
 * The original pairwise staffing-conflict computation (before the sweep /
 * summary rewrite), kept verbatim as the oracle the new code is checked
 * against in staffing-conflicts.test.ts. Test-only.
 */
import { dayNumber, dayToIso } from '../gantt-drag';
import { ENGAGEMENT_TERMINAL } from '../engagement-status';
import type { ConflictEngagement, ConflictOoo, StaffingConflict, StaffingConflicts } from '../staffing-conflicts';

const MIDNIGHT = /^\d{4}-\d{2}-\d{2}T00:00(?::00(?:\.0+)?)?(?:Z|[+-]\d{2}:?\d{2})?$/;

/** Ignored for conflicts: finished work. */
const IGNORED_STATUSES: ReadonlySet<string> = new Set([ENGAGEMENT_TERMINAL]);

type Span = [number, number]; // inclusive day numbers; Infinity = open end

function engagementSpan(e: ConflictEngagement): Span | null {
    if (!e.start_date) return null;
    const s = dayNumber(e.start_date);
    if (!e.end_date) return [s, Infinity];
    return [s, Math.max(s, dayNumber(e.end_date))];
}

function oooSpan(o: ConflictOoo): Span {
    const s = dayNumber(o.start_time);
    let e = dayNumber(o.end_time);
    if (e > s && MIDNIGHT.test(o.end_time)) e -= 1;
    return [s, Math.max(s, e)];
}

function intersect(a: Span, b: Span): Span | null {
    const s = Math.max(a[0], b[0]);
    const e = Math.min(a[1], b[1]);
    return s <= e ? [s, e] : null;
}

function describe(span: Span) {
    const open = span[1] === Infinity;
    return {
        start: dayToIso(span[0]),
        end: open ? null : dayToIso(span[1]),
        days: open ? null : span[1] - span[0] + 1,
    };
}

export function referenceStaffingConflicts(
    engagements: ConflictEngagement[],
    ooo: ConflictOoo[],
    window?: { start: string; end: string },
): StaffingConflicts {
    const win: Span = window ? [dayNumber(window.start), dayNumber(window.end)] : [-Infinity, Infinity];
    const byEngagement = new Map<string, StaffingConflict[]>();
    const add = (c: StaffingConflict) => {
        const list = byEngagement.get(c.engagement_id);
        if (list) list.push(c); else byEngagement.set(c.engagement_id, [c]);
    };

    const oooByUser = new Map<string, { o: ConflictOoo; span: Span }[]>();
    for (const o of ooo) {
        const list = oooByUser.get(o.user_id) ?? [];
        list.push({ o, span: oooSpan(o) });
        oooByUser.set(o.user_id, list);
    }

    // user -> the engagements they're on (with spans)
    const byUser = new Map<string, { name: string; items: { e: ConflictEngagement; span: Span }[] }>();
    for (const e of engagements) {
        if (IGNORED_STATUSES.has(e.status)) continue;
        const span = engagementSpan(e);
        if (!span) continue;
        const seen = new Set<string>();
        for (const u of e.assignees) {
            if (seen.has(u.id)) continue;
            seen.add(u.id);
            const entry = byUser.get(u.id) ?? { name: u.name, items: [] };
            entry.items.push({ e, span });
            byUser.set(u.id, entry);
        }
    }

    for (const [userId, { name, items }] of byUser) {
        // Out of office during an engagement.
        for (const { e, span } of items) {
            for (const { o, span: os } of oooByUser.get(userId) ?? []) {
                const hit = intersect(span, os);
                const clipped = hit && intersect(hit, win);
                if (!clipped) continue;
                add({
                    kind: 'ooo', user_id: userId, user_name: name, engagement_id: e.id,
                    ooo_id: o.id, ooo_title: o.title, ...describe(clipped),
                });
            }
        }
        // Double-booked: every pair of their engagements that overlaps.
        for (let i = 0; i < items.length; i++) {
            for (let j = i + 1; j < items.length; j++) {
                const a = items[i], b = items[j];
                if (a.e.id === b.e.id) continue;
                const hit = intersect(a.span, b.span);
                const clipped = hit && intersect(hit, win);
                if (!clipped) continue;
                const d = describe(clipped);
                add({ kind: 'double', user_id: userId, user_name: name, engagement_id: a.e.id,
                    other_engagement_id: b.e.id, other_engagement_name: b.e.name, ...d });
                add({ kind: 'double', user_id: userId, user_name: name, engagement_id: b.e.id,
                    other_engagement_id: a.e.id, other_engagement_name: a.e.name, ...d });
            }
        }
    }

    let count = 0;
    for (const list of byEngagement.values()) count += list.length;
    return { byEngagement, count };
}
