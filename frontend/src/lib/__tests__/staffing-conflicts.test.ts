import { describe, expect, it } from 'vitest';
import {
    buildStaffingIndex, computeStaffingConflicts, staffingConflictsFor, summarizeStaffingConflicts,
    type ConflictEngagement, type ConflictOoo, type StaffingConflict,
} from '../staffing-conflicts';
import { dayNumber, dayToIso } from '../gantt-drag';
import { referenceStaffingConflicts } from './staffing-conflicts.reference';

const alice = { id: 'u1', name: 'Alice' };
const bob = { id: 'u2', name: 'Bob' };

function eng(id: string, start: string | null, end: string | null, assignees = [alice], status = 'IN_PROGRESS'): ConflictEngagement {
    return {
        id, name: id.toUpperCase(), status,
        start_date: start && `${start}T00:00:00`,
        end_date: end && `${end}T00:00:00`,
        assignees,
    };
}

function ooo(id: string, start: string, end: string, user_id = 'u1'): ConflictOoo {
    return { id, user_id, title: `OOO ${id}`, start_time: start, end_time: end };
}

describe('double bookings', () => {
    it('flags overlapping engagements under both, with the overlapping days only', () => {
        const { byEngagement, count } = computeStaffingConflicts(
            [eng('a', '2026-12-01', '2026-12-10'), eng('b', '2026-12-08', '2026-12-20')], [],
        );
        expect(count).toBe(2);
        expect(byEngagement.get('a')).toEqual([expect.objectContaining({
            kind: 'double', user_id: 'u1', other_engagement_id: 'b', start: '2026-12-08', end: '2026-12-10', days: 3,
        })]);
        expect(byEngagement.get('b')?.[0]).toMatchObject({ other_engagement_id: 'a', days: 3 });
    });

    it('treats ending and starting on the same day as a one-day overlap (end dates are inclusive)', () => {
        const { byEngagement } = computeStaffingConflicts(
            [eng('a', '2026-12-01', '2026-12-05'), eng('b', '2026-12-05', '2026-12-09')], [],
        );
        expect(byEngagement.get('a')?.[0]).toMatchObject({ start: '2026-12-05', end: '2026-12-05', days: 1 });
    });

    it('does not flag back-to-back engagements', () => {
        const { count } = computeStaffingConflicts(
            [eng('a', '2026-12-01', '2026-12-05'), eng('b', '2026-12-06', '2026-12-09')], [],
        );
        expect(count).toBe(0);
    });

    it('only counts shared assignees', () => {
        const { byEngagement, count } = computeStaffingConflicts(
            [eng('a', '2026-12-01', '2026-12-10', [alice, bob]), eng('b', '2026-12-01', '2026-12-10', [bob])], [],
        );
        expect(count).toBe(2);
        expect(byEngagement.get('a')?.map(c => c.user_id)).toEqual(['u2']);
    });

    it('ignores COMPLETED engagements but counts PROPOSED ones', () => {
        expect(computeStaffingConflicts(
            [eng('a', '2026-12-01', '2026-12-10'), eng('b', '2026-12-01', '2026-12-10', [alice], 'COMPLETED')], [],
        ).count).toBe(0);
        expect(computeStaffingConflicts(
            [eng('a', '2026-12-01', '2026-12-10'), eng('b', '2026-12-01', '2026-12-10', [alice], 'PROPOSED')], [],
        ).count).toBe(2);
    });

    it('ignores undated engagements', () => {
        expect(computeStaffingConflicts([eng('a', null, null), eng('b', '2026-12-01', '2026-12-10')], []).count).toBe(0);
    });

    it('treats an engagement with no end date as ongoing', () => {
        const { byEngagement } = computeStaffingConflicts(
            [eng('open', '2026-12-01', null), eng('later', '2027-03-01', '2027-03-05')], [],
        );
        expect(byEngagement.get('open')?.[0]).toMatchObject({ start: '2027-03-01', end: '2027-03-05', days: 5 });
    });

    it('two open-ended engagements overlap open-endedly from the later start', () => {
        const { byEngagement } = computeStaffingConflicts(
            [eng('a', '2026-12-01', null), eng('b', '2026-12-10', null)], [],
        );
        expect(byEngagement.get('a')?.[0]).toMatchObject({ start: '2026-12-10', end: null, days: null });
    });

    it('an open-ended engagement starting after the other ends is no conflict', () => {
        expect(computeStaffingConflicts(
            [eng('a', '2026-12-01', '2026-12-05'), eng('b', '2026-12-06', null)], [],
        ).count).toBe(0);
    });

    it('clips to the window and drops conflicts outside it', () => {
        const engs = [eng('a', '2026-11-01', '2026-12-31'), eng('b', '2026-11-15', '2026-12-31')];
        const { byEngagement } = computeStaffingConflicts(engs, [], { start: '2026-12-01', end: '2026-12-10' });
        expect(byEngagement.get('a')?.[0]).toMatchObject({ start: '2026-12-01', end: '2026-12-10', days: 10 });
        expect(computeStaffingConflicts(engs, [], { start: '2027-01-01', end: '2027-01-31' }).count).toBe(0);
        // An open overlap is closed by the window.
        const open = computeStaffingConflicts([eng('a', '2026-12-01', null), eng('b', '2026-12-01', null)], [],
            { start: '2026-12-01', end: '2026-12-31' });
        expect(open.byEngagement.get('a')?.[0]).toMatchObject({ end: '2026-12-31', days: 31 });
    });

    it('reads an end before the start as a one-day engagement', () => {
        const { byEngagement } = computeStaffingConflicts(
            [eng('a', '2026-12-05', '2026-12-01'), eng('b', '2026-12-01', '2026-12-10')], [],
        );
        expect(byEngagement.get('a')?.[0]).toMatchObject({ start: '2026-12-05', end: '2026-12-05', days: 1 });
    });
});

describe('out of office', () => {
    it('counts only the OOO days inside the engagement (partial overlap at the start)', () => {
        const { byEngagement, count } = computeStaffingConflicts(
            [eng('a', '2026-12-10', '2026-12-20')],
            [ooo('o1', '2026-12-07T09:00:00', '2026-12-12T17:00:00')],
        );
        expect(count).toBe(1);
        expect(byEngagement.get('a')?.[0]).toMatchObject({
            kind: 'ooo', ooo_id: 'o1', ooo_title: 'OOO o1', start: '2026-12-10', end: '2026-12-12', days: 3,
        });
    });

    it('partial overlap at the end', () => {
        const { byEngagement } = computeStaffingConflicts(
            [eng('a', '2026-12-10', '2026-12-20')],
            [ooo('o1', '2026-12-19T00:00:00', '2026-12-28T00:00:00')],
        );
        expect(byEngagement.get('a')?.[0]).toMatchObject({ start: '2026-12-19', end: '2026-12-20', days: 2 });
    });

    it('a block ending at midnight does not include that day', () => {
        expect(computeStaffingConflicts(
            [eng('a', '2026-12-10', '2026-12-20')],
            [ooo('o1', '2026-12-08T00:00:00', '2026-12-10T00:00:00')],
        ).count).toBe(0);
        const { byEngagement } = computeStaffingConflicts(
            [eng('a', '2026-12-10', '2026-12-20')],
            [ooo('o1', '2026-12-08T00:00:00', '2026-12-11T00:00:00')],
        );
        expect(byEngagement.get('a')?.[0]).toMatchObject({ start: '2026-12-10', end: '2026-12-10', days: 1 });
    });

    it('a same-day OOO on the engagement end day counts that day', () => {
        const { byEngagement } = computeStaffingConflicts(
            [eng('a', '2026-12-10', '2026-12-20')],
            [ooo('o1', '2026-12-20T13:00:00', '2026-12-20T17:00:00')],
        );
        expect(byEngagement.get('a')?.[0]).toMatchObject({ start: '2026-12-20', end: '2026-12-20', days: 1 });
    });

    it('OOO the day after the engagement ends is no conflict', () => {
        expect(computeStaffingConflicts(
            [eng('a', '2026-12-10', '2026-12-20')],
            [ooo('o1', '2026-12-21T00:00:00', '2026-12-23T00:00:00')],
        ).count).toBe(0);
    });

    it('only the assignee\'s own OOO counts', () => {
        expect(computeStaffingConflicts(
            [eng('a', '2026-12-10', '2026-12-20')],
            [ooo('o1', '2026-12-12T00:00:00', '2026-12-14T00:00:00', 'u2')],
        ).count).toBe(0);
    });

    it('OOO during an open-ended engagement', () => {
        const { byEngagement } = computeStaffingConflicts(
            [eng('a', '2026-12-01', null)],
            [ooo('o1', '2027-02-01T00:00:00', '2027-02-06T00:00:00')],
        );
        expect(byEngagement.get('a')?.[0]).toMatchObject({ start: '2027-02-01', end: '2027-02-05', days: 5 });
    });

    it('ignores OOO on a COMPLETED engagement', () => {
        expect(computeStaffingConflicts(
            [eng('a', '2026-12-10', '2026-12-20', [alice], 'COMPLETED')],
            [ooo('o1', '2026-12-12T00:00:00', '2026-12-14T00:00:00')],
        ).count).toBe(0);
    });
});

// ── The summary / per-engagement path against the original pairwise code ──

const key = (c: StaffingConflict) => JSON.stringify(c);
const sortedKeys = (list: StaffingConflict[] | undefined) => (list ?? []).map(key).sort();

/** Small deterministic PRNG so failures reproduce. */
function rng(seed: number) {
    return () => {
        seed = (seed * 1664525 + 1013904223) % 4294967296;
        return seed / 4294967296;
    };
}

function randomCase(seed: number) {
    const r = rng(seed);
    const pick = <T,>(xs: T[]) => xs[Math.floor(r() * xs.length)];
    const day = (n: number) => dayToIso(dayNumber('2026-11-01') + n);
    const people = Array.from({ length: 2 + Math.floor(r() * 8) }, (_, i) => ({ id: `u${i}`, name: `User ${i}` }));
    const engagements: ConflictEngagement[] = Array.from({ length: 1 + Math.floor(r() * 25) }, (_, i) => {
        const s = Math.floor(r() * 90) - 10;
        const len = Math.floor(r() * 40) - 3; // occasionally end before start
        const team = people.filter(() => r() < 0.45);
        if (r() < 0.1 && team.length) team.push(team[0]); // duplicate assignee
        return {
            id: `e${i}`, name: `E${i}`,
            status: pick(['IN_PROGRESS', 'PLANNING', 'PROPOSED', 'COMPLETED', 'REPORTING']),
            start_date: r() < 0.05 ? null : `${day(s)}T00:00:00`,
            end_date: r() < 0.15 ? null : `${day(s + len)}T00:00:00`,
            assignees: team,
        };
    });
    const oooBlocks: ConflictOoo[] = Array.from({ length: Math.floor(r() * 10) }, (_, i) => {
        const s = Math.floor(r() * 90);
        return {
            id: `o${i}`, user_id: pick(people).id, title: `OOO ${i}`,
            start_time: `${day(s)}T${pick(['00:00:00', '09:00:00'])}`,
            end_time: `${day(s + Math.floor(r() * 6))}T${pick(['00:00:00', '17:00:00'])}`,
        };
    });
    const ws = Math.floor(r() * 60);
    const window = r() < 0.3 ? undefined : { start: day(ws), end: day(ws + 10 + Math.floor(r() * 60)) };
    return { engagements, oooBlocks, window };
}

/** The old entries' days merged, as the summary reports them. */
function mergedDays(list: StaffingConflict[]) {
    const spans = list.map(c => [dayNumber(c.start), c.end ? dayNumber(c.end) : Infinity] as [number, number])
        .sort((a, b) => a[0] - b[0]);
    const out: [number, number][] = [];
    for (const s of spans) {
        const last = out[out.length - 1];
        if (last && s[0] <= last[1] + 1) last[1] = Math.max(last[1], s[1]);
        else out.push([...s]);
    }
    return out.map(([s, e]) => ({ start: dayToIso(s), end: e === Infinity ? null : dayToIso(e) }));
}

describe('matches the original pairwise computation', () => {
    it.each(Array.from({ length: 300 }, (_, i) => i + 1))('random case %i', seed => {
        const { engagements, oooBlocks, window } = randomCase(seed);
        const old = referenceStaffingConflicts(engagements, oooBlocks, window);
        const index = buildStaffingIndex(engagements, oooBlocks);
        const summary = summarizeStaffingConflicts(index, window);
        const full = computeStaffingConflicts(engagements, oooBlocks, window);

        expect(full.count).toBe(old.count);
        expect([...summary.keys()].sort()).toEqual([...old.byEngagement.keys()].sort());
        for (const e of engagements) {
            const was = old.byEngagement.get(e.id);
            expect(sortedKeys(staffingConflictsFor(index, e.id, window))).toEqual(sortedKeys(was));
            expect(sortedKeys(full.byEngagement.get(e.id))).toEqual(sortedKeys(was));
            expect(summary.get(e.id)?.count ?? 0).toBe(was?.length ?? 0);
            expect(summary.get(e.id)?.spans ?? []).toEqual(mergedDays(was ?? []));
        }
    });

    it('stays fast on a 25-person team across 100 overlapping engagements', () => {
        const team = Array.from({ length: 25 }, (_, i) => ({ id: `u${i}`, name: `U${i}` }));
        const engagements: ConflictEngagement[] = Array.from({ length: 100 }, (_, i) => ({
            id: `e${i}`, name: `E${i}`, status: 'IN_PROGRESS',
            start_date: `${dayToIso(dayNumber('2026-04-01') + (i % 60))}T00:00:00`,
            end_date: `${dayToIso(dayNumber('2026-04-01') + (i % 60) + 30)}T00:00:00`,
            assignees: team,
        }));
        const t0 = performance.now();
        const summary = summarizeStaffingConflicts(buildStaffingIndex(engagements, []), { start: '2026-04-01', end: '2026-06-30' });
        const elapsed = performance.now() - t0;
        expect(summary.size).toBe(100);
        expect(elapsed).toBeLessThan(250); // the old code built ~2.4e5 entries here
    });
});
