import { describe, expect, it } from 'vitest';
import { backTarget, previousPage, recordLocation } from '../nav-history';

describe('recordLocation', () => {
    it('appends a new path and ignores a repeat', () => {
        expect(recordLocation(['/a'], '/b')).toEqual(['/a', '/b']);
        expect(recordLocation(['/a'], '/a')).toEqual(['/a']);
    });
    it('replaces the last entry when only the query changes', () => {
        expect(recordLocation(['/x', '/engagements/1?tab=findings'], '/engagements/1?tab=assets'))
            .toEqual(['/x', '/engagements/1?tab=assets']);
    });
});

describe('previousPage', () => {
    it('returns the page before the current one', () => {
        expect(previousPage(['/dashboard', '/findings/f1'], '/findings/f1')).toBe('/dashboard');
    });
    it("skips the record's own pages and forms", () => {
        const list = ['/engagements/e1?tab=findings', '/findings/new', '/findings/f1/edit', '/findings/f1'];
        expect(previousPage(list, '/findings/f1')).toBe('/engagements/e1?tab=findings');
    });
    it('does not skip a different record that shares a prefix', () => {
        expect(previousPage(['/findings/f10', '/findings/f1'], '/findings/f1')).toBe('/findings/f10');
    });
    it('is null with no earlier page', () => {
        expect(previousPage(['/findings/f1'], '/findings/f1')).toBeNull();
        expect(previousPage([], '/findings/f1')).toBeNull();
    });
});

describe('auth pages', () => {
    it('are not recorded', () => {
        for (const p of ['/login', '/login?next=%2Ffindings', '/register', '/forgot-password', '/reset-password?token=x', '/sso/callback']) {
            expect(recordLocation(['/dashboard'], p)).toEqual(['/dashboard']);
        }
    });
    it('are never a Back target (history written before this fix)', () => {
        expect(previousPage(['/dashboard', '/login?next=%2Ffindings%2Ff1', '/findings/f1'], '/findings/f1')).toBe('/dashboard');
        expect(previousPage(['/sso/callback', '/findings/f1'], '/findings/f1')).toBeNull();
    });
});

describe('backTarget: going back pops', () => {
    // Replays useGoBack + NavHistoryTracker: cut the history, then record the target on arrival.
    const goBack = (list: string[], recordPath: string) => {
        const b = backTarget(list, recordPath);
        return b ? { at: b.target, list: recordLocation(b.rest, b.target) } : null;
    };

    it('cuts the history at the target', () => {
        expect(backTarget(['/dashboard', '/findings/f1', '/findings/f2'], '/findings/f2'))
            .toEqual({ target: '/findings/f1', rest: ['/dashboard'] });
    });

    it('Back from B to A, then Back from A, does not return to B', () => {
        const list = ['/dashboard', '/findings/a', '/findings/b'];
        const first = goBack(list, '/findings/b')!;
        expect(first).toEqual({ at: '/findings/a', list: ['/dashboard', '/findings/a'] });
        const second = goBack(first.list, '/findings/a')!;
        expect(second.at).toBe('/dashboard');
    });

    it('a chain A → B → C walks back C → B → A', () => {
        let list = ['/findings/a', '/assets/b', '/testcases/c'];
        let r = goBack(list, '/testcases/c')!;
        expect(r.at).toBe('/assets/b');
        list = r.list;
        r = goBack(list, '/assets/b')!;
        expect(r.at).toBe('/findings/a');
        expect(goBack(r.list, '/findings/a')).toBeNull();
    });

    it("skips the record's own pages even when the last entry isn't the current page", () => {
        expect(previousPage(['/dashboard', '/findings/f1'], '/findings/f1')).toBe('/dashboard');
        expect(previousPage(['/dashboard', '/findings/f1', '/findings/f1/edit'], '/findings/f1')).toBe('/dashboard');
    });
});
