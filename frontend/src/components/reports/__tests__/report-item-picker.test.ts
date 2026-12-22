import { describe, expect, it } from 'vitest';
import { setMany, toggleRange, visibleItems, type ReportPickItem } from '../report-item-picker';

const items: ReportPickItem[] = [
    { id: 'a', title: 'SQL injection', category: 'Web', severity: 'HIGH', status: 'OPEN' },
    { id: 'b', title: 'Weak TLS', category: 'Network', severity: 'LOW', status: 'FIXED' },
    { id: 'c', title: 'admin panel exposed', category: 'Web', severity: 'CRITICAL', status: 'OPEN' },
    { id: 'd', title: 'Banner leak', category: 'Network', severity: 'INFO', status: 'OPEN' },
];
const all = () => true;
const ids = (xs: ReportPickItem[]) => xs.map(i => i.id);

describe('visibleItems', () => {
    it('searches title and category, case-insensitively', () => {
        expect(ids(visibleItems(items, 'tls', {}, 'default', all))).toEqual(['b']);
        expect(ids(visibleItems(items, ' web ', {}, 'default', all))).toEqual(['a', 'c']);
    });
    it('ORs values within a facet and ANDs across facets', () => {
        expect(ids(visibleItems(items, '', { severity: ['HIGH', 'LOW'] }, 'default', all))).toEqual(['a', 'b']);
        expect(ids(visibleItems(items, '', { severity: ['HIGH', 'LOW'], status: ['OPEN'] }, 'default', all))).toEqual(['a']);
    });
    it('filters by included / left out', () => {
        const on = (id: string) => id === 'b';
        expect(ids(visibleItems(items, '', { included: ['no'] }, 'default', on))).toEqual(['a', 'c', 'd']);
    });
    it('sorts by severity and by title (natural, case-insensitive), keeping ties stable', () => {
        expect(ids(visibleItems(items, '', {}, 'severity', all))).toEqual(['c', 'a', 'b', 'd']);
        expect(ids(visibleItems(items, '', {}, 'title', all))).toEqual(['c', 'd', 'a', 'b']);
        expect(ids(visibleItems(items, '', {}, 'status', all))).toEqual(['b', 'a', 'c', 'd']);
    });
});

describe('selection', () => {
    it('a plain click toggles one row; null means all', () => {
        expect([...toggleRange(items, items, null, 'b', null, false)!]).toEqual(['a', 'c', 'd']);
        expect(toggleRange(items, items, new Set(['a', 'c', 'd']), 'b', null, false)).toBeNull();
    });
    it('Shift-click sets the shown range to the clicked row\'s new state', () => {
        const next = toggleRange(items, items, null, 'c', 'a', true);
        expect([...next!]).toEqual(['d']);
        // the range follows the shown (sorted/filtered) order
        const shown = visibleItems(items, '', {}, 'severity', all); // c a b d
        expect([...toggleRange(items, shown, new Set(), 'b', 'c', true)!].sort()).toEqual(['a', 'b', 'c']);
    });
    it('include / leave out the shown rows', () => {
        expect([...setMany(items, null, ['a', 'c'], false)!]).toEqual(['b', 'd']);
        expect(setMany(items, new Set(['b', 'd']), ['a', 'c'], true)).toBeNull();
    });
});
