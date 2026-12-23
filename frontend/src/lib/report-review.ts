/**
 * Report review on the Reporting tab: which status (Draft / Final) a report
 * can be issued as, and an issued draft's review tally. Mirrors the backend
 * rules (routers/engagement_reports.py issue, utils/report_review.py).
 */
import type { EngagementReport, IssueStatus, ReportReview, ReportReviewState } from '@/lib/hooks/use-engagement-reports';

/** Formats the generator's draft option watermarks (backend DRAFT_FORMATS). */
const DRAFT_FORMATS = ['pdf', 'html', 'docx'];

export interface IssueStatusChoice {
    /** The statuses this file can be issued as. */
    allowed: IssueStatus[];
    /** The dialog's starting choice. */
    initial: IssueStatus;
    /** Why only one status is offered (the file says what it is). */
    lockedReason: string | null;
}

/** A watermarked file can only be a draft; a generated final copy (in a
 *  format that prints the watermark) only final. Anything else can be
 *  either: Draft first when review is required or the caller can't issue a
 *  final (`draftFirst`), else Final. */
export function issueStatusChoice(r: Pick<EngagementReport, 'draft' | 'source' | 'format'>, draftFirst: boolean): IssueStatusChoice {
    if (r.draft) {
        return { allowed: ['DRAFT'], initial: 'DRAFT', lockedReason: 'This file was generated as a draft (watermarked), so it can only be issued as a draft. Generate it with Draft turned off for the final version.' };
    }
    if (r.source === 'GENERATED' && DRAFT_FORMATS.includes(r.format)) {
        return { allowed: ['FINAL'], initial: 'FINAL', lockedReason: 'This file was generated as a final copy (no draft watermark), so it can only be issued as final. Generate it with Draft turned on to issue a draft.' };
    }
    return { allowed: ['DRAFT', 'FINAL'], initial: draftFirst ? 'DRAFT' : 'FINAL', lockedReason: null };
}

/** Why the chosen status can't be issued now (null: it can). */
export function issueBlockedReason(status: IssueStatus, state: ReportReviewState | undefined): string | null {
    if (status !== 'FINAL' || !state || state.final_allowed) return null;
    return state.final_blocked_reason ?? 'Report review is required before a final version can be issued.';
}

export interface ReviewTally {
    approvals: number;
    changesRequested: number;
    /** Approvals still needed (0 when met or when review is optional). */
    needed: number;
    /** Required approvals met and nobody asking for changes. */
    ready: boolean;
}

/** An issued draft's tally, leaving out any verdict from whoever generated or issued it. */
export function reviewTally(
    r: Pick<EngagementReport, 'generated_by' | 'issued_by'> & { reviews?: ReportReview[] },
    minApprovals: number,
    required: boolean,
): ReviewTally {
    const authors = new Set([r.generated_by, r.issued_by].filter(Boolean));
    const counted = (r.reviews ?? []).filter(rv => !authors.has(rv.reviewer));
    const approvals = counted.filter(rv => rv.status === 'APPROVED').length;
    const changesRequested = counted.filter(rv => rv.status === 'CHANGES_REQUESTED').length;
    const needed = required ? Math.max(0, minApprovals - approvals) : 0;
    return { approvals, changesRequested, needed, ready: needed === 0 && changesRequested === 0 };
}

/** Why the current user can't review this draft (null: they can). */
export function reviewBlockedReason(
    r: Pick<EngagementReport, 'generated_by' | 'issued_by' | 'review_open' | 'issue_status'>,
    userId: string | undefined,
    canReview: boolean,
): string | null {
    if (r.issue_status !== 'DRAFT') return 'Only an issued draft can be reviewed.';
    if (!r.review_open) return 'A newer version has been issued since this draft: its reviews are closed.';
    if (!canReview) return 'Reviewing needs the report_generate and evidence_view permissions on this engagement.';
    if (userId && (r.generated_by === userId || r.issued_by === userId)) return 'You generated or issued this draft, so someone else must review it.';
    return null;
}
