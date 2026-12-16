/**
 * Staffing conflicts on the Planning timeline: an assignee who is out of
 * office during an engagement, or who is on two engagements whose dates
 * overlap. Pure; the page feeds it the engagements it shows (with any drag
 * preview substituted, so conflicts recompute live) and the team's OOO.
 *
 * The page indexes them per person (buildStaffingIndex), draws every row from
 * the cheap summary (summarizeStaffingConflicts: a count and the conflicting
 * days) and lists the entries for one engagement at a time
 * (staffingConflictsFor: the inspector, a marker's tooltip).
 *
 * Rules:
 *  - Days are whole calendar days of the wall-clock dates. An engagement
 *    covers start..end inclusive; no end date = ongoing (open-ended), as the
 *    inspector shows it ("Ongoing") and as team availability counts it.
 *    An end before the start is read as a one-day engagement.
 *  - An OOO block covers the days from its start to its end; an end at
 *    exactly midnight doesn't count that day (a block to "Dec 4 00:00" ends
 *    on Dec 3).
 *  - COMPLETED engagements and undated ones are ignored. Everything else on
 *    the timeline counts, PROPOSED included (the Gantt shows them).
 *  - Only the overlapping days count, clipped to the engagement(s) and, when
 *    given, to the visible window; a conflict with no day left is dropped.
 *    Ending and starting on the same day is a one-day overlap.
 */
import { dayNumber, dayToIso } from './gantt-drag';
import { ENGAGEMENT_TERMINAL } from './engagement-status';

const MIDNIGHT = /^\d{4}-\d{2}-\d{2}T00:00(?::00(?:\.0+)?)?(?:Z|[+-]\d{2}:?\d{2})?$/;

export interface ConflictEngagement {
    id: string;
    name: string;
    status: string;
    start_date: string | null;
    end_date: string | null;
    assignees: { id: string; name: string }[];
}

export interface ConflictOoo {
    id: string;
    user_id: string;
    title: string;
    start_time: string;
    end_time: string;
}

interface ConflictBase {
    user_id: string;
    user_name: string;
    /** The engagement this entry is listed under. */
    engagement_id: string;
    /** First overlapping day, "yyyy-MM-dd". */
    start: string;
    /** Last overlapping day, "yyyy-MM-dd"; null = open-ended (both ongoing). */
    end: string | null;
    /** Overlapping days; null when open-ended. */
    days: number | null;
}

export interface OooConflict extends ConflictBase {
    kind: 'ooo';
    ooo_id: string;
    ooo_title: string;
}

export interface DoubleBookingConflict extends ConflictBase {
    kind: 'double';
    other_engagement_id: string;
    other_engagement_name: string;
}

export type StaffingConflict = OooConflict | DoubleBookingConflict;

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

export interface StaffingConflicts {
    /** Every conflict, listed under each engagement it touches (a double
     *  booking appears under both engagements). */
    byEngagement: Map<string, StaffingConflict[]>;
    /** Total entries (a double booking counts once per engagement). */
    count: number;
}

/** A day range in "yyyy-MM-dd"; end null = open-ended. */
export interface ConflictSpan { start: string; end: string | null }

/** What a Gantt row needs: how many conflict entries it has and on which
 *  days (the union of every entry's overlapping days, merged). */
export interface ConflictSummary {
    count: number;
    spans: ConflictSpan[];
}

interface IndexedEngagement { e: ConflictEngagement; span: Span }
interface IndexedUser {
    name: string;
    /** Their engagements, by start day. */
    items: IndexedEngagement[];
    ooo: { o: ConflictOoo; span: Span }[];
}

/**
 * The engagements and OOO regrouped per person, built once per data (or drag
 * preview) change; the summary and the per-engagement detail both read it.
 */
export interface StaffingIndex {
    users: Map<string, IndexedUser>;
    engagements: Map<string, IndexedEngagement>;
}

export function buildStaffingIndex(engagements: ConflictEngagement[], ooo: ConflictOoo[]): StaffingIndex {
    const users = new Map<string, IndexedUser>();
    const byId = new Map<string, IndexedEngagement>();
    for (const e of engagements) {
        if (IGNORED_STATUSES.has(e.status) || byId.has(e.id)) continue;
        const span = engagementSpan(e);
        if (!span) continue;
        const item = { e, span };
        byId.set(e.id, item);
        const seen = new Set<string>();
        for (const u of e.assignees) {
            if (seen.has(u.id)) continue;
            seen.add(u.id);
            let entry = users.get(u.id);
            if (!entry) { entry = { name: u.name, items: [], ooo: [] }; users.set(u.id, entry); }
            entry.items.push(item);
        }
    }
    for (const o of ooo) users.get(o.user_id)?.ooo.push({ o, span: oooSpan(o) });
    for (const u of users.values()) u.items.sort((a, b) => a.span[0] - b.span[0]);
    return { users, engagements: byId };
}

function windowSpan(window?: { start: string; end: string }): Span {
    return window ? [dayNumber(window.start), dayNumber(window.end)] : [-Infinity, Infinity];
}

/**
 * Per-engagement conflict counts and days, without building an entry per
 * conflict: a 25-person team on dozens of overlapping engagements is
 * ~10^5 entries, but a row only draws its conflicting days and a count.
 *
 * Per person, a sweep over their engagements sorted by start: the pair loop
 * stops at the first engagement starting after the current one ends, and
 * only counts. The days they're double-booked are the days covered twice,
 * i.e. each engagement's overlap with the furthest end reached before it;
 * an engagement's conflicting days for that person are its span intersected
 * with those (plus their OOO). Counts and days match computeStaffingConflicts.
 */
export function summarizeStaffingConflicts(
    index: StaffingIndex,
    window?: { start: string; end: string },
): Map<string, ConflictSummary> {
    const win = windowSpan(window);
    const counts = new Map<string, number>();
    const raw = new Map<string, Span[]>();
    const bump = (id: string, n = 1) => counts.set(id, (counts.get(id) ?? 0) + n);
    const mark = (id: string, s: Span) => {
        const list = raw.get(id);
        if (list) list.push(s); else raw.set(id, [s]);
    };

    for (const u of index.users.values()) {
        // Engagements wholly outside the window can't have a conflict in it.
        const items = u.items.filter(it => intersect(it.span, win));
        if (items.length === 0) continue;

        for (const it of items) {
            for (const { span: os } of u.ooo) {
                const hit = intersect(it.span, os);
                const clipped = hit && intersect(hit, win);
                if (!clipped) continue;
                bump(it.e.id);
                mark(it.e.id, clipped);
            }
        }

        // Pairs (counts only), pruned by the start order.
        for (let i = 0; i < items.length; i++) {
            const a = items[i];
            for (let j = i + 1; j < items.length && items[j].span[0] <= a.span[1]; j++) {
                const b = items[j];
                const hit = intersect(a.span, b.span);
                if (!hit || !intersect(hit, win)) continue;
                bump(a.e.id);
                bump(b.e.id);
            }
        }

        // Days covered by two or more of their engagements (merged, clipped).
        const doubled: Span[] = [];
        let reach = -Infinity;
        for (const it of items) {
            const seg = intersect(it.span, [it.span[0], reach]);
            const clipped = seg && intersect(seg, win);
            if (clipped) {
                const last = doubled[doubled.length - 1];
                if (last && clipped[0] <= last[1] + 1) last[1] = Math.max(last[1], clipped[1]);
                else doubled.push([clipped[0], clipped[1]]);
            }
            reach = Math.max(reach, it.span[1]);
        }
        if (doubled.length === 0) continue;
        for (const it of items) {
            for (const seg of doubled) {
                if (seg[0] > it.span[1]) break;
                const hit = intersect(it.span, seg);
                if (hit) mark(it.e.id, hit);
            }
        }
    }

    const out = new Map<string, ConflictSummary>();
    for (const [id, count] of counts) {
        out.set(id, { count, spans: mergeSpans(raw.get(id) ?? []).map(describeSpan) });
    }
    return out;
}

function mergeSpans(spans: Span[]): Span[] {
    const sorted = [...spans].sort((a, b) => a[0] - b[0]);
    const merged: Span[] = [];
    for (const s of sorted) {
        const last = merged[merged.length - 1];
        if (last && s[0] <= last[1] + 1) last[1] = Math.max(last[1], s[1]);
        else merged.push([s[0], s[1]]);
    }
    return merged;
}

function describeSpan(span: Span): ConflictSpan {
    return { start: dayToIso(span[0]), end: span[1] === Infinity ? null : dayToIso(span[1]) };
}

/**
 * One engagement's conflict entries (the inspector list and the row marker's
 * tooltip), grouped by its assignees in team order: OOO first, then the
 * other engagements by start. The same entries computeStaffingConflicts
 * lists under that engagement.
 */
export function staffingConflictsFor(
    index: StaffingIndex,
    engagementId: string,
    window?: { start: string; end: string },
): StaffingConflict[] {
    const self = index.engagements.get(engagementId);
    if (!self) return [];
    const win = windowSpan(window);
    const out: StaffingConflict[] = [];
    const seen = new Set<string>();
    for (const { id: userId } of self.e.assignees) {
        if (seen.has(userId)) continue;
        seen.add(userId);
        const u = index.users.get(userId);
        if (!u) continue;
        for (const { o, span: os } of u.ooo) {
            const hit = intersect(self.span, os);
            const clipped = hit && intersect(hit, win);
            if (!clipped) continue;
            out.push({
                kind: 'ooo', user_id: userId, user_name: u.name, engagement_id: engagementId,
                ooo_id: o.id, ooo_title: o.title, ...describe(clipped),
            });
        }
        for (const other of u.items) {
            if (other.span[0] > self.span[1]) break;
            if (other.e.id === engagementId) continue;
            const hit = intersect(self.span, other.span);
            const clipped = hit && intersect(hit, win);
            if (!clipped) continue;
            out.push({
                kind: 'double', user_id: userId, user_name: u.name, engagement_id: engagementId,
                other_engagement_id: other.e.id, other_engagement_name: other.e.name, ...describe(clipped),
            });
        }
    }
    return out;
}

/**
 * Every conflict entry, per engagement. Builds an entry per conflict, so on
 * big teams prefer summarizeStaffingConflicts + staffingConflictsFor.
 */
export function computeStaffingConflicts(
    engagements: ConflictEngagement[],
    ooo: ConflictOoo[],
    window?: { start: string; end: string },
): StaffingConflicts {
    const index = buildStaffingIndex(engagements, ooo);
    const byEngagement = new Map<string, StaffingConflict[]>();
    let count = 0;
    for (const id of index.engagements.keys()) {
        const list = staffingConflictsFor(index, id, window);
        if (list.length === 0) continue;
        byEngagement.set(id, list);
        count += list.length;
    }
    return { byEngagement, count };
}

/** Conflicts grouped by person, in first-seen order. */
export function groupConflictsByUser(conflicts: StaffingConflict[]): { userId: string; name: string; items: StaffingConflict[] }[] {
    const byUser = new Map<string, { userId: string; name: string; items: StaffingConflict[] }>();
    for (const c of conflicts) {
        const entry = byUser.get(c.user_id) ?? { userId: c.user_id, name: c.user_name, items: [] };
        entry.items.push(c);
        byUser.set(c.user_id, entry);
    }
    return [...byUser.values()];
}
