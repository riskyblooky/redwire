import { describe, expect, it } from 'vitest';
import { previousPage, recordLocation } from '../nav-history';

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
