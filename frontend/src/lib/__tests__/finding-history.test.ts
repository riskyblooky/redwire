import { describe, expect, it } from 'vitest';
import { groupReviewItems, monthYear, outcomeTone, previousLabel, RELATION_LABEL, reviewSummary } from '@/lib/finding-history';
import type { PreviousFindingRef } from '@/lib/hooks/use-finding-links';
import type { ReviewItem } from '@/lib/hooks/use-previous-findings-review';

const ref = (over: Partial<PreviousFindingRef> = {}): PreviousFindingRef => ({
    visible: true, finding_id: 'f', title: 'SQL injection', report_number: 'F04', severity: 'HIGH', status: 'OPEN',
    status_label: 'Draft', engagement_id: 'e1', engagement_name: 'Q2', engagement_start: '2026-06-01T00:00:00',
    snapshot_only: false, ...over,
});

const item = (over: Partial<ReviewItem> = {}, r: Partial<PreviousFindingRef> = {}): ReviewItem => ({
    previous: ref(r), state: 'unreviewed', links: [], verification: null, ...over,
});

describe('previousLabel', () => {
    it('names the older finding only when visible', () => {
        expect(previousLabel(ref())).toBe('F04 · SQL injection');
        expect(previousLabel(ref({ report_number: null }))).toBe('SQL injection');
        expect(previousLabel(ref({ visible: false, title: null }))).toMatch(/can't open/);
    });
});

describe('groupReviewItems', () => {
    it('groups by engagement in server order and counts the unreviewed', () => {
        const groups = groupReviewItems([
            item({}, { engagement_id: 'e2', engagement_name: 'Q3' }),
            item({ state: 'linked' }, { engagement_id: 'e2', engagement_name: 'Q3' }),
            item({}, { engagement_id: 'e1', engagement_name: 'Q2' }),
        ]);
        expect(groups.map((g) => [g.name, g.items.length, g.unreviewed])).toEqual([['Q3', 2, 1], ['Q2', 1, 1]]);
    });
});

describe('reviewSummary and tones', () => {
    it('reads what was recorded', () => {
        expect(reviewSummary(item())).toBe('Not reviewed');
        expect(reviewSummary(item({ state: 'linked', links: [
            { link_id: 'l', finding_id: 'n', title: 'New one', relation: 'REFOUND', relation_label: 'Re-found' },
            { link_id: 'm', finding_id: 'o', title: 'Other', relation: 'RELATED', relation_label: 'Related' },
        ] }))).toBe('Re-found → New one');
        expect(RELATION_LABEL.PARTIALLY_FIXED).toBe('Partially fixed');
        expect(outcomeTone('FIXED')).toContain('emerald');
        expect(outcomeTone('NOT_TESTED')).toContain('slate');
    });
});

describe('monthYear', () => {
    it('reads the wall-clock month without shifting it', () => {
        expect(monthYear('2026-06-01T00:00:00')).toBe('June 2026');
        expect(monthYear('2026-12-31')).toBe('December 2026');
        expect(monthYear(null)).toBe('');
        expect(monthYear('garbage')).toBe('');
    });
});
