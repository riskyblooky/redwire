import { describe, expect, it } from 'vitest';
import { bumpVersion, suggestReportIdentity } from '@/lib/report-identity';

describe('bumpVersion', () => {
    it('raises the last number and keeps the rest', () => {
        expect(bumpVersion('1.0')).toBe('1.1');
        expect(bumpVersion('v2')).toBe('v3');
        expect(bumpVersion('Draft 3')).toBe('Draft 4');
        expect(bumpVersion('1.09')).toBe('1.10');
        expect(bumpVersion('2.0-final')).toBe('2.1-final');
        expect(bumpVersion('final')).toBe('final');
    });
});

describe('suggestReportIdentity', () => {
    const r = (generated_at: string, reference: string | null, version: string | null, issued = false) =>
        ({ generated_at, reference, version, issued_at: issued ? generated_at : null });

    it('is blank with nothing to go on', () => {
        expect(suggestReportIdentity([], null)).toEqual({ reference: '', version: '' });
    });

    it('falls back to the engagement reference', () => {
        expect(suggestReportIdentity([], 'RT-1')).toEqual({ reference: 'RT-1', version: '' });
    });

    it('takes the newest report, bumping the version once it was issued', () => {
        const reports = [r('2026-01-01', 'OLD', '1.0', true), r('2026-02-01', 'RT-2', '1.1', true)];
        expect(suggestReportIdentity(reports, 'ENG')).toEqual({ reference: 'RT-2', version: '1.2' });
    });

    it('keeps an unissued draft version', () => {
        expect(suggestReportIdentity([r('2026-02-01', 'RT-2', '2.0')], null)).toEqual({ reference: 'RT-2', version: '2.0' });
    });

    it('skips reports without a reference or version', () => {
        const reports = [r('2026-01-01', 'RT-1', '1.0', true), r('2026-03-01', null, null)];
        expect(suggestReportIdentity(reports, null)).toEqual({ reference: 'RT-1', version: '1.1' });
    });
});
