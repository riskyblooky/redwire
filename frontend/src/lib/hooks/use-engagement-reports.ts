import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '../api';
import type { ListEnvelope } from '../fetch-page';
import type { ReportConfiguration } from './use-reports';
import { useLiveInvalidate } from './use-collaboration';

/** A report saved to (or uploaded on) an engagement: the record behind a
 *  report file in Evidence (backend models/engagement_report.py). */
export interface EngagementReport {
    id: string;
    engagement_id: string;
    /** The file: an engagement Evidence row. */
    evidence_id: string;
    source: 'GENERATED' | 'UPLOADED';
    /** pdf / html / markdown / docx / json_zip / json_layout_zip, or an outside file's extension. */
    format: string;
    layout_id: string | null;
    layout_name: string | null;
    theme_id: string | null;
    theme_name: string | null;
    docx_template_id: string | null;
    docx_template_name: string | null;
    /** The generate request it was made with (no engagement_id), for "regenerate". */
    settings: Omit<ReportConfiguration, 'engagement_id'> | null;
    label: string | null;
    produced_in: string | null;
    is_pinned: boolean;
    /** The engagement's current report: the pinned one, else the newest. */
    is_current: boolean;
    generated_by: string | null;
    generated_by_username?: string | null;
    generated_by_full_name?: string | null;
    generated_by_profile_photo?: string | null;
    generated_at: string;
    updated_at: string;
    filename: string;
    file_size: number;
    mime_type: string | null;
    /** Findings it printed (a generated report saved with its numbers). */
    finding_count?: number | null;
    /** Issued: sent to the client. Permanent; a generated report's finding
     *  numbers became fixed when it was issued. */
    issued_at?: string | null;
    issued_by?: string | null;
    issued_by_username?: string | null;
    issued_by_full_name?: string | null;
    issued_by_profile_photo?: string | null;
    /** Reference and version it printed / was issued as. */
    reference?: string | null;
    version?: string | null;
    /** SHA-256 (hex) of the file; null until known (older reports: worked out at issue). */
    file_sha256?: string | null;
    /** Generated as a draft (watermarked). */
    draft?: boolean;
    /** Issued as a draft (for review or comment) or the final document; null until issued. */
    issue_status?: IssueStatus | null;
    /** A final: the draft it followed, and the approvals that draft had (a snapshot). */
    approved_from_id?: string | null;
    approvals?: ReportApproval[];
    /** An issued draft: its reviews (latest verdict per reviewer). */
    reviews?: ReportReview[];
    /** An issued draft that is still the latest issued version: open for review. */
    review_open?: boolean;
}

export type IssueStatus = 'DRAFT' | 'FINAL';
export type ReportReviewVerdict = 'APPROVED' | 'CHANGES_REQUESTED';

export interface ReportReview {
    id: string;
    report_id: string;
    reviewer: string | null;
    reviewer_username?: string | null;
    reviewer_full_name?: string | null;
    reviewer_profile_photo?: string | null;
    status: ReportReviewVerdict;
    created_at: string;
    updated_at: string;
}

export interface ReportApproval {
    /** The approver's user id (null once deleted, or not mapped on import). */
    reviewer: string | null;
    name: string;
    at: string | null;
}

/** GET …/reports/review-state: the report review policy and whether a final can be issued now. */
export interface ReportReviewState {
    required: boolean;
    min_approvals: number;
    /** The latest issued version when it is a draft (what a final follows). */
    draft_id: string | null;
    approvals: number;
    changes_requested: number;
    final_allowed: boolean;
    final_blocked_reason: string | null;
    /** The caller can review this engagement's drafts (report_generate). */
    can_review: boolean;
    /** The caller can issue a final version (report_finalize). */
    can_finalize: boolean;
}

/** POST …/reports/{id}/issue: the issued report and what happened to the numbers. */
export interface EngagementReportIssued {
    report: EngagementReport;
    /** Numbers made permanent by this issue. */
    numbers_fixed: number;
    /** Of those, ones another issue had given out since: they got the next free number. */
    numbers_moved: number;
    /** Findings it printed that already had a permanent number. */
    numbers_kept: number;
}

const KEY = 'engagement-reports';

/** Every report of the engagement, current first (then newest first).
 *  Refreshes live when a report or an evidence file changes. */
export function useEngagementReports(engagementId: string, enabled = true) {
    const query = useQuery({
        queryKey: [KEY, engagementId],
        queryFn: async () => {
            const { data } = await api.get<ListEnvelope<EngagementReport>>(`/engagements/${engagementId}/reports`);
            return data.items;
        },
        enabled: !!engagementId && enabled,
        staleTime: 30_000,
    });
    useLiveInvalidate({ types: ['engagement_report', 'evidence'], keys: [[KEY, engagementId]], enabled: !!engagementId && enabled });
    return query;
}

/** The report review policy for this engagement's next issue (refreshes with the reports). */
export function useReportReviewState(engagementId: string, enabled = true) {
    return useQuery({
        queryKey: [KEY, engagementId, 'review-state'],
        queryFn: async () => (await api.get<ReportReviewState>(`/engagements/${engagementId}/reports/review-state`)).data,
        enabled: !!engagementId && enabled,
        staleTime: 30_000,
    });
}

/** Approve an issued draft, or ask for changes (replaces the caller's earlier verdict). */
export function useSubmitReportReview(engagementId: string) {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async ({ reportId, status }: { reportId: string; status: ReportReviewVerdict }) =>
            (await api.post<ReportReview>(`/engagements/${engagementId}/reports/${reportId}/reviews`, { status })).data,
        onSuccess: () => { qc.invalidateQueries({ queryKey: [KEY, engagementId] }); },
    });
}

export function useWithdrawReportReview(engagementId: string) {
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async ({ reportId }: { reportId: string }) =>
            (await api.delete<void>(`/engagements/${engagementId}/reports/${reportId}/reviews/mine`)).data,
        onSuccess: () => { qc.invalidateQueries({ queryKey: [KEY, engagementId] }); },
    });
}

/** The engagement's current report, or null when it has none. */
export function currentReport(reports: EngagementReport[] | undefined): EngagementReport | null {
    return reports?.find(r => r.is_current) ?? null;
}

/** A report's display name: its label, else its file name. */
export function reportName(r: Pick<EngagementReport, 'label' | 'filename'>): string {
    return r.label || r.filename;
}

const FORMAT_LABELS: Record<string, string> = {
    pdf: 'PDF', html: 'HTML', markdown: 'Markdown', docx: 'Word', xlsx: 'Spreadsheet', json_zip: 'JSON ZIP',
    json_layout_zip: 'JSON+Layout ZIP', zip: 'ZIP', doc: 'Word', txt: 'Text',
};

export function reportFormatLabel(format: string): string {
    return FORMAT_LABELS[format] ?? format.toUpperCase();
}

function useInvalidate(engagementId: string) {
    const qc = useQueryClient();
    return () => {
        qc.invalidateQueries({ queryKey: [KEY, engagementId] });
        qc.invalidateQueries({ queryKey: ['evidence', 'engagement', engagementId] });
        qc.invalidateQueries({ queryKey: ['engagements', engagementId, 'counts'] });
    };
}

export function usePinEngagementReport(engagementId: string) {
    const invalidate = useInvalidate(engagementId);
    return useMutation({
        mutationFn: async ({ reportId, pinned }: { reportId: string; pinned: boolean }) => {
            const { data } = await api.post<EngagementReport>(
                `/engagements/${engagementId}/reports/${reportId}/${pinned ? 'pin' : 'unpin'}`);
            return data;
        },
        onSuccess: invalidate,
    });
}

export function useUpdateEngagementReport(engagementId: string) {
    const invalidate = useInvalidate(engagementId);
    return useMutation({
        mutationFn: async ({ reportId, ...body }: { reportId: string; label?: string | null; produced_in?: string | null }) => {
            const { data } = await api.put<EngagementReport>(`/engagements/${engagementId}/reports/${reportId}`, body);
            return data;
        },
        onSuccess: invalidate,
    });
}

/** Upload a report produced outside RedWire (stored as engagement evidence). */
export function useUploadEngagementReport(engagementId: string) {
    const invalidate = useInvalidate(engagementId);
    return useMutation({
        mutationFn: async ({ file, label, producedIn, pin }: { file: File; label?: string; producedIn?: string; pin?: boolean }) => {
            const form = new FormData();
            form.append('file', file);
            if (label) form.append('label', label);
            if (producedIn) form.append('produced_in', producedIn);
            form.append('pin', pin ? 'true' : 'false');
            const { data } = await api.post<EngagementReport>(`/engagements/${engagementId}/reports/upload`, form, {
                headers: { 'Content-Type': 'multipart/form-data' },
            });
            return data;
        },
        onSuccess: invalidate,
    });
}

/** Record an existing engagement Evidence file as a report. */
export function useMarkEvidenceAsReport(engagementId: string) {
    const invalidate = useInvalidate(engagementId);
    return useMutation({
        mutationFn: async (body: { evidence_id: string; label?: string; produced_in?: string; pin?: boolean }) => {
            const { data } = await api.post<EngagementReport>(`/engagements/${engagementId}/reports/mark`, body);
            return data;
        },
        onSuccess: invalidate,
    });
}

/** Issue a report (permanent): a generated report's finding numbers become
 *  fixed. Findings change too (their report_number), so they refresh. */
export function useIssueEngagementReport(engagementId: string) {
    const invalidate = useInvalidate(engagementId);
    const qc = useQueryClient();
    return useMutation({
        mutationFn: async ({ reportId, ...body }: {
            reportId: string; label?: string | null; pin: boolean;
            reference?: string | null; version?: string | null;
            /** What this version is (a watermarked file can only be a draft). */
            status?: IssueStatus;
        }) => {
            const { data } = await api.post<EngagementReportIssued>(`/engagements/${engagementId}/reports/${reportId}/issue`, body);
            return data;
        },
        onSuccess: () => {
            invalidate();
            qc.invalidateQueries({ queryKey: ['findings'] });
            qc.invalidateQueries({ queryKey: ['report-preflight', engagementId] });
        },
    });
}
