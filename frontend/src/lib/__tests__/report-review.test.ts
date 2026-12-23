import { describe, expect, it } from 'vitest';
import { issueBlockedReason, issueStatusChoice, reviewBlockedReason, reviewTally } from '@/lib/report-review';
import type { ReportReview, ReportReviewState } from '@/lib/hooks/use-engagement-reports';

const rv = (reviewer: string, status: ReportReview['status']): ReportReview =>
    ({ id: reviewer, report_id: 'r', reviewer, status, created_at: '', updated_at: '' });

describe('issueStatusChoice', () => {
    it('a watermarked file is a draft, a generated final copy is final', () => {
        expect(issueStatusChoice({ draft: true, source: 'GENERATED', format: 'pdf' }, false))
            .toMatchObject({ allowed: ['DRAFT'], initial: 'DRAFT' });
        expect(issueStatusChoice({ draft: false, source: 'GENERATED', format: 'docx' }, true))
            .toMatchObject({ allowed: ['FINAL'], initial: 'FINAL' });
    });
    it('anything else can be either: Draft first when review is required', () => {
        expect(issueStatusChoice({ draft: false, source: 'UPLOADED', format: 'pdf' }, true))
            .toEqual({ allowed: ['DRAFT', 'FINAL'], initial: 'DRAFT', lockedReason: null });
        expect(issueStatusChoice({ draft: false, source: 'GENERATED', format: 'markdown' }, false).initial).toBe('FINAL');
    });
});

describe('issueBlockedReason', () => {
    const state = (final_allowed: boolean): ReportReviewState => ({
        required: true, min_approvals: 2, draft_id: null, approvals: 0, changes_requested: 0,
        final_allowed, final_blocked_reason: final_allowed ? null : 'Needs 2 approvals.', can_review: true, can_finalize: true,
    });
    it('only a final can be blocked', () => {
        expect(issueBlockedReason('DRAFT', state(false))).toBeNull();
        expect(issueBlockedReason('FINAL', state(true))).toBeNull();
        expect(issueBlockedReason('FINAL', state(false))).toBe('Needs 2 approvals.');
        expect(issueBlockedReason('FINAL', undefined)).toBeNull();
    });
});

describe('reviewTally', () => {
    const r = { generated_by: 'a', issued_by: 'b', reviews: [rv('a', 'APPROVED'), rv('c', 'APPROVED'), rv('d', 'CHANGES_REQUESTED')] };
    it('leaves out the authors and counts what is needed', () => {
        expect(reviewTally(r, 2, true)).toEqual({ approvals: 1, changesRequested: 1, needed: 1, ready: false });
        expect(reviewTally({ ...r, reviews: [rv('c', 'APPROVED'), rv('e', 'APPROVED')] }, 2, true).ready).toBe(true);
    });
    it('optional review needs nothing, but changes requested still show', () => {
        expect(reviewTally(r, 2, false)).toMatchObject({ needed: 0, ready: false });
        expect(reviewTally({ ...r, reviews: [] }, 2, false).ready).toBe(true);
    });
});

describe('reviewBlockedReason', () => {
    const open = { generated_by: 'a', issued_by: 'b', review_open: true, issue_status: 'DRAFT' as const };
    it('the two-person rule, permission and closed drafts', () => {
        expect(reviewBlockedReason(open, 'c', true)).toBeNull();
        expect(reviewBlockedReason(open, 'a', true)).toMatch(/someone else/);
        expect(reviewBlockedReason(open, 'b', true)).toMatch(/someone else/);
        expect(reviewBlockedReason(open, 'c', false)).toMatch(/report_generate/);
        expect(reviewBlockedReason({ ...open, review_open: false }, 'c', true)).toMatch(/closed/);
        expect(reviewBlockedReason({ ...open, issue_status: 'FINAL' }, 'c', true)).toMatch(/issued draft/);
    });
});
