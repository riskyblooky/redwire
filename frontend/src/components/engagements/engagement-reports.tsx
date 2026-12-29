'use client';

/**
 * The engagement's reports: the "Current report" card and "Previous reports"
 * list on the Reporting tab, the dialogs they open (preview, label, upload),
 * and the compact current-report chip on the engagement page's title line.
 *
 * A report is an Evidence file plus its record (lib/hooks/use-engagement-reports).
 * HTML reports are only ever shown in a sandboxed iframe (allow-scripts, no
 * allow-same-origin), as the generator's own preview does.
 */

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { hasLockedDownCsp } from '@/lib/report-html-trust';
import { toast } from 'sonner';
import {
    AlertTriangle, Archive, BadgeCheck, CheckCircle2, ChevronDown, Copy, Download, Eye, FileBarChart, FileSpreadsheet, FileText, FileType2,
    FolderOpen, MessageSquareWarning, Pencil, Pin, PinOff, RefreshCw, Send, Trash2, Upload, X,
} from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import {
    Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Switch } from '@/components/ui/switch';
import { Skeleton } from '@/components/ui/skeleton';
import { Spinner } from '@/components/ui/spinner';
import { QueryError } from '@/components/ui/query-error';
import { RowActionsMenu } from '@/components/ui/row-actions-menu';
import { UserAvatar } from '@/components/ui/user-avatar';
import { UserName } from '@/components/ui/user-name';
import { FileDropzone, SelectedFileCard } from '@/components/ui/file-dropzone';
import { getErrorMessage } from '@/components/ui/confirm-dialog';
import { submitOnEnter } from '@/lib/submit-on-enter';
import { useUploadLimits } from '@/lib/hooks/use-upload-limits';
import { useEngagementViewGate, useGlobalPermission } from '@/lib/hooks/use-permissions';
import {
    currentReport, reportFormatLabel, reportName, useEngagementReports, useIssueEngagementReport,
    usePinEngagementReport, useReportReviewState, useSubmitReportReview, useUpdateEngagementReport,
    useUploadEngagementReport, useWithdrawReportReview, type EngagementReport, type IssueStatus,
    type ReportReviewState, type ReportReviewVerdict,
} from '@/lib/hooks/use-engagement-reports';
import { issueBlockedReason, issueStatusChoice, reviewBlockedReason, reviewTally } from '@/lib/report-review';
import { useAuthStore } from '@/stores/auth-store';
import { getEvidenceDownloadUrl } from '@/lib/evidence-download';
import { downloadBlob } from '@/lib/download';
import { formatDate, formatDateTime } from '@/lib/dates';
import { copyText } from '@/lib/clipboard';
import { cn, formatBytes, pluralize, timeAgo } from '@/lib/utils';

/** The Reporting tab's anchor for the current-report card (the header chip links here). */
export const CURRENT_REPORT_ANCHOR = 'current-report';

const FORMAT_BADGE: Record<string, string> = {
    pdf: 'border-red-500/30 text-red-400',
    markdown: 'border-blue-500/30 text-blue-400',
    html: 'border-emerald-500/30 text-emerald-400',
    docx: 'border-sky-500/30 text-sky-400',
    doc: 'border-sky-500/30 text-sky-400',
    xlsx: 'border-lime-500/30 text-lime-400',
};

function FormatBadge({ format }: { format: string }) {
    return (
        <Badge variant="outline" className={cn('text-[10px] h-5 px-1.5', FORMAT_BADGE[format] ?? 'border-amber-500/30 text-amber-400')}>
            {reportFormatLabel(format)}
        </Badge>
    );
}

function PinnedBadge() {
    return (
        <Badge variant="outline" className="text-[10px] h-5 px-1.5 gap-1 border-primary/40 text-primary">
            <Pin className="h-3 w-3" /> Pinned
        </Badge>
    );
}

function issuedTitle(r: EngagementReport): string {
    const who = r.issued_by_full_name || r.issued_by_username;
    const what = r.issue_status === 'DRAFT' ? 'Issued as a draft' : r.issue_status === 'FINAL' ? 'Issued as final' : 'Issued';
    return `${what}${who ? ` by ${who}` : ''}${r.issued_at ? ` on ${formatDateTime(r.issued_at)}` : ''}`;
}

/** Issued: the report went out (permanent), as a draft or the final document. */
function IssuedBadge({ r }: { r: EngagementReport }) {
    const draft = r.issue_status === 'DRAFT';
    return (
        <Badge variant="outline" title={issuedTitle(r)}
            className={cn('text-[10px] h-5 px-1.5 gap-1', draft ? 'border-amber-500/40 text-amber-400' : 'border-emerald-500/40 text-emerald-400')}>
            <BadgeCheck className="h-3 w-3" /> {draft ? 'Issued draft' : r.issue_status === 'FINAL' ? 'Issued final' : 'Issued'}
        </Badge>
    );
}

function reviewerName(rv: { reviewer_full_name?: string | null; reviewer_username?: string | null }): string {
    return rv.reviewer_full_name || rv.reviewer_username || 'Deleted user';
}

/** "1/2 approvals" on an issued draft (or "1 approval" when review is optional). */
function ReviewTallyBadge({ r, state }: { r: EngagementReport; state?: ReportReviewState }) {
    if (r.issue_status !== 'DRAFT') return null;
    const required = !!state?.required;
    const t = reviewTally(r, state?.min_approvals ?? 1, required);
    const who = (r.reviews ?? []).map(rv => `${reviewerName(rv)}: ${rv.status === 'APPROVED' ? 'approved' : 'changes requested'}`).join('\n');
    return (
        <Badge variant="outline" title={who || 'No reviews yet'}
            className={cn('text-[10px] h-5 px-1.5 gap-1 tabular-nums',
                t.changesRequested > 0 ? 'border-orange-500/40 text-orange-400'
                    : t.ready && t.approvals > 0 ? 'border-emerald-500/40 text-emerald-400'
                        : 'border-slate-700 text-slate-400')}>
            {t.changesRequested > 0 ? <MessageSquareWarning className="h-3 w-3" /> : <CheckCircle2 className="h-3 w-3" />}
            {required ? `${t.approvals}/${state!.min_approvals} ${pluralize(state!.min_approvals, 'approval')}` : `${t.approvals} ${pluralize(t.approvals, 'approval')}`}
            {t.changesRequested > 0 && <> · {t.changesRequested} changes</>}
        </Badge>
    );
}

/** An issued draft's reviews: the tally, who said what, and Approve / Request
 *  changes for those who may review it (report_generate, not its author,
 *  the latest issued version). Looks like the finding peer review panel. */
function DraftReviewPanel({ r, engagementId, state }: { r: EngagementReport; engagementId: string; state?: ReportReviewState }) {
    const userId = useAuthStore(st => st.user?.id);
    const submit = useSubmitReportReview(engagementId);
    const withdraw = useWithdrawReportReview(engagementId);
    const [pending, setPending] = useState<ReportReviewVerdict | null>(null);
    if (r.issue_status !== 'DRAFT') return null;
    const required = !!state?.required;
    const t = reviewTally(r, state?.min_approvals ?? 1, required);
    const blocked = reviewBlockedReason(r, userId, !!state?.can_review);
    const mine = (r.reviews ?? []).find(rv => rv.reviewer === userId);
    const doSubmit = async (status: ReportReviewVerdict) => {
        setPending(status);
        try {
            await submit.mutateAsync({ reportId: r.id, status });
            toast.success(status === 'APPROVED' ? 'Draft approved' : 'Changes requested');
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to submit the review'));
        } finally {
            setPending(null);
        }
    };
    const doWithdraw = async () => {
        try {
            await withdraw.mutateAsync({ reportId: r.id });
            toast.success('Review withdrawn');
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to withdraw the review'));
        }
    };
    return (
        <div className="rounded-lg border border-slate-800 bg-slate-950/40 p-3 space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
                <h4 className="text-[10px] font-black text-slate-500 uppercase tracking-widest">Draft review</h4>
                {required ? (
                    <span className={cn('text-[10px] font-bold tabular-nums px-1.5 py-0.5 rounded border',
                        t.ready ? 'text-emerald-400 border-emerald-500/30 bg-emerald-500/10' : 'text-amber-400 border-amber-500/30 bg-amber-500/10')}>
                        {t.approvals}/{state!.min_approvals} {pluralize(state!.min_approvals, 'approval')}
                    </span>
                ) : (
                    <span className="text-[10px] font-semibold text-slate-500">optional</span>
                )}
            </div>
            {!r.review_open ? (
                <p className="text-[11px] text-slate-500">A newer version has been issued since: these reviews are the record.</p>
            ) : required && t.ready ? (
                <p className="text-[11px] text-emerald-400/80">Approved: a final version can be issued from this draft.</p>
            ) : required ? (
                <p className="text-[11px] text-amber-400/80">
                    {t.changesRequested > 0
                        ? `${t.changesRequested} ${pluralize(t.changesRequested, 'reviewer')} asked for changes: issue a new draft, or ask them to approve.`
                        : `Needs ${t.needed} more ${pluralize(t.needed, 'approval')} before a final version can be issued.`}
                </p>
            ) : t.changesRequested > 0 ? (
                <p className="text-[11px] text-orange-400/80">{t.changesRequested} {pluralize(t.changesRequested, 'reviewer')} asked for changes.</p>
            ) : null}
            {(r.reviews ?? []).length > 0 ? (
                <ul className="space-y-1">
                    {(r.reviews ?? []).map(rv => (
                        <li key={rv.id} className="flex items-center justify-between gap-2 text-[11px]">
                            <span className="flex items-center gap-1.5 min-w-0 text-slate-300">
                                <UserAvatar user={{ id: rv.reviewer ?? '', username: rv.reviewer_username || 'Deleted user', profile_photo: rv.reviewer_profile_photo ?? undefined }} className="h-4 w-4" />
                                <span className="truncate">{reviewerName(rv)}</span>
                            </span>
                            <span className="flex items-center gap-1.5 shrink-0">
                                {rv.status === 'APPROVED'
                                    ? <span className="flex items-center gap-1 text-emerald-400"><CheckCircle2 className="h-3 w-3" /> Approved</span>
                                    : <span className="flex items-center gap-1 text-orange-400"><MessageSquareWarning className="h-3 w-3" /> Changes requested</span>}
                                <span className="text-slate-500 tabular-nums" title={formatDateTime(rv.updated_at)}>{timeAgo(rv.updated_at)}</span>
                            </span>
                        </li>
                    ))}
                </ul>
            ) : r.review_open ? (
                <p className="text-[11px] text-slate-500">No reviews yet.</p>
            ) : null}
            {r.review_open && (blocked ? (
                <p className="text-[11px] text-slate-500 italic">{blocked}</p>
            ) : (
                <div className="flex flex-wrap items-center gap-2 pt-1">
                    <Button size="sm" onClick={() => void doSubmit('APPROVED')} disabled={submit.isPending || mine?.status === 'APPROVED'}
                        className="h-8 gap-1.5 bg-emerald-600 hover:bg-emerald-500 text-white text-xs">
                        {pending === 'APPROVED' ? <Spinner size="sm" /> : <CheckCircle2 className="h-3.5 w-3.5" />} Approve
                    </Button>
                    <Button size="sm" variant="outline" onClick={() => void doSubmit('CHANGES_REQUESTED')}
                        disabled={submit.isPending || mine?.status === 'CHANGES_REQUESTED'}
                        className="h-8 gap-1.5 border-orange-500/30 text-orange-400 hover:bg-orange-500/10 text-xs">
                        {pending === 'CHANGES_REQUESTED' ? <Spinner size="sm" /> : <MessageSquareWarning className="h-3.5 w-3.5" />} Request changes
                    </Button>
                    {mine && (
                        <button type="button" onClick={() => void doWithdraw()} disabled={withdraw.isPending}
                            className="text-[11px] text-slate-500 hover:text-red-400 flex items-center gap-1 ml-auto">
                            <Trash2 className="h-3 w-3" /> Withdraw my review
                        </button>
                    )}
                </div>
            ))}
        </div>
    );
}

/** A final's approvals, recorded from the draft it followed. */
function ApprovedFrom({ r }: { r: EngagementReport }) {
    if (r.issue_status !== 'FINAL' || !r.approved_from_id) return null;
    const names = (r.approvals ?? []).map(a => a.name).filter(Boolean);
    return (
        <span className="text-xs text-slate-400" title="Recorded from the draft this final followed">
            {names.length ? <>Approved by <span className="text-slate-300">{names.join(', ')}</span></> : 'Followed a draft with no approvals'}
        </span>
    );
}

/** Generated as a draft (watermarked): not the version to send. */
function DraftBadge() {
    return (
        <Badge variant="outline" className="text-[10px] h-5 px-1.5 border-amber-500/40 text-amber-400" title="Generated as a draft (watermarked)">
            Draft
        </Badge>
    );
}

/** "RT-2026-014 · v1.0": the reference and version it printed / was issued as. */
export function reportIdentity(r: Pick<EngagementReport, 'reference' | 'version'>): string {
    const v = r.version?.trim();
    return [r.reference?.trim(), v ? (/^\d/.test(v) ? `v${v}` : v) : ''].filter(Boolean).join(' · ');
}

/** "SHA-256 1a2b3c4d…" with a button that copies the whole hash. */
export function FileHash({ hash, className }: { hash?: string | null; className?: string }) {
    if (!hash) return null;
    const copy = async () => {
        if (await copyText(hash)) toast.success('SHA-256 copied');
        else toast.error('Couldn’t copy the hash');
    };
    return (
        <span className={cn('inline-flex items-center gap-1 text-xs text-slate-500 min-w-0', className)} title={`SHA-256 ${hash}`}>
            SHA-256 <span className="font-mono text-slate-400 truncate">{hash.slice(0, 16)}…</span>
            <button type="button" onClick={(e) => { e.stopPropagation(); void copy(); }}
                className="p-0.5 rounded text-slate-500 hover:text-white hover:bg-accent shrink-0" aria-label="Copy the SHA-256 hash">
                <Copy className="h-3 w-3" />
            </button>
        </span>
    );
}

/** What the preview can show: PDF (browser viewer), HTML (sandboxed), Markdown (text). */
function previewKind(r: EngagementReport): 'pdf' | 'html' | 'markdown' | null {
    const mime = (r.mime_type || '').toLowerCase();
    if (r.format === 'pdf' || mime === 'application/pdf') return 'pdf';
    if (r.format === 'html' || mime === 'text/html') return 'html';
    if (r.format === 'markdown' || mime === 'text/markdown') return 'markdown';
    return null;
}

/** The report file's bytes (through a single-use download token). */
async function fetchReportBlob(r: EngagementReport): Promise<Blob> {
    const url = await getEvidenceDownloadUrl(r.evidence_id);
    const res = await fetch(url);
    if (!res.ok) throw new Error(res.status === 404 ? 'The report file is missing from storage' : 'Download failed');
    const kind = previewKind(r);
    const type = kind === 'pdf' ? 'application/pdf' : kind === 'html' ? 'text/html' : kind === 'markdown' ? 'text/markdown' : (r.mime_type || 'application/octet-stream');
    return new Blob([await res.arrayBuffer()], { type });
}

async function downloadReport(r: EngagementReport) {
    try {
        downloadBlob(await fetchReportBlob(r), r.filename);
    } catch (err) {
        toast.error(getErrorMessage(err, 'Failed to download the report'));
    }
}

interface ReportActions {
    canEdit: boolean;
    engagementId: string;
    reviewState?: ReportReviewState;
    onPreview: (r: EngagementReport) => void;
    onEditLabel: (r: EngagementReport) => void;
    onPin: (r: EngagementReport, pinned: boolean) => void;
    onIssue: (r: EngagementReport) => void;
    onRegenerate?: (r: EngagementReport) => void;
    evidenceHref: (r: EngagementReport) => string;
}

function canRegenerate(r: EngagementReport) {
    return r.source === 'GENERATED' && !!r.settings?.layout_id;
}

/** "layout · theme · Word template" with links where the viewer can open them. */
function MadeWith({ r, onSelectLayout }: { r: EngagementReport; onSelectLayout?: (layoutId: string) => void }) {
    const canManageThemes = useGlobalPermission('manage_report_themes');
    const canManageWord = useGlobalPermission('manage_report_layout_templates');
    const parts: { key: string; label: string; value: string; node: React.ReactNode }[] = [];
    if (r.layout_name) {
        parts.push({
            key: 'layout', label: 'Layout', value: r.layout_name,
            node: r.layout_id && onSelectLayout
                ? <button type="button" className="text-slate-300 hover:text-white hover:underline" title="Open this layout in the builder"
                    onClick={() => onSelectLayout(r.layout_id!)}>{r.layout_name}</button>
                : <span className="text-slate-300">{r.layout_name}{!r.layout_id && <span className="text-slate-500"> (deleted)</span>}</span>,
        });
    }
    if (r.theme_name) {
        parts.push({
            key: 'theme', label: 'Theme', value: r.theme_name,
            node: r.theme_id && canManageThemes
                ? <Link href={`/templates/report-themes/${r.theme_id}/edit`} className="text-slate-300 hover:text-white hover:underline">{r.theme_name}</Link>
                : <span className="text-slate-300">{r.theme_name}{!r.theme_id && <span className="text-slate-500"> (deleted)</span>}</span>,
        });
    }
    if (r.docx_template_name) {
        parts.push({
            key: 'word', label: 'Word template', value: r.docx_template_name,
            node: r.docx_template_id && canManageWord
                ? <Link href="/templates?tab=word-templates" className="text-slate-300 hover:text-white hover:underline">{r.docx_template_name}</Link>
                : <span className="text-slate-300">{r.docx_template_name}</span>,
        });
    }
    if (r.produced_in) {
        parts.push({ key: 'from', label: 'Produced in', value: r.produced_in, node: <span className="text-slate-300">{r.produced_in}</span> });
    }
    if (parts.length === 0) return null;
    return (
        <dl className="flex flex-wrap gap-x-5 gap-y-1 text-xs">
            {parts.map(p => (
                <div key={p.key} className="flex items-center gap-1.5 min-w-0">
                    <dt className="text-slate-500">{p.label}</dt>
                    <dd className="truncate max-w-[16rem]" title={p.value}>{p.node}</dd>
                </div>
            ))}
        </dl>
    );
}

function ByLine({ r }: { r: EngagementReport }) {
    return (
        <span className="flex items-center gap-1.5 text-xs text-slate-400 min-w-0">
            <UserAvatar user={{ id: r.generated_by ?? '', username: r.generated_by_username || 'Unknown', profile_photo: r.generated_by_profile_photo ?? undefined }}
                className="h-5 w-5" />
            <span className="truncate">
                {r.source === 'UPLOADED' ? 'Uploaded by ' : 'Generated by '}
                <UserName name={r.generated_by_full_name} username={r.generated_by_username} className="text-slate-300" />
                {' · '}
                <time dateTime={r.generated_at} title={formatDateTime(r.generated_at)}>{formatDateTime(r.generated_at)}</time>
            </span>
        </span>
    );
}

function CurrentReportCard({ r, actions, onSelectLayout, onUpload }: {
    r: EngagementReport; actions: ReportActions; onSelectLayout?: (id: string) => void; onUpload?: () => void;
}) {
    return (
        <Card id={CURRENT_REPORT_ANCHOR} className="scroll-mt-24 border-slate-800 bg-slate-900/40 backdrop-blur-md border-l-4 border-l-primary/60">
            <CardContent className="p-5 space-y-3">
                <div className="flex flex-wrap items-start gap-3">
                    <div className="p-2 rounded-lg bg-primary/10 border border-primary/20 shrink-0">
                        <FileBarChart className="h-5 w-5 text-primary" />
                    </div>
                    <div className="flex-1 min-w-0 space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                            <span className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Current report</span>
                            <FormatBadge format={r.format} />
                            {r.is_pinned && <PinnedBadge />}
                            {r.issued_at && <IssuedBadge r={r} />}
                            {r.draft && !r.issued_at && <DraftBadge />}
                            <ReviewTallyBadge r={r} state={actions.reviewState} />
                            {r.source === 'UPLOADED' && <Badge variant="outline" className="text-[10px] h-5 px-1.5 border-slate-700 text-slate-400">Uploaded</Badge>}
                        </div>
                        <p className="text-lg font-semibold text-white truncate" title={reportName(r)}>{reportName(r)}</p>
                        {r.label && <p className="text-xs text-slate-500 truncate" title={r.filename}>{r.filename}</p>}
                    </div>
                    {onUpload && (
                        <Button size="sm" variant="outline" className="border-slate-700 text-slate-300 hover:bg-slate-800 gap-1.5 shrink-0" onClick={onUpload}>
                            <Upload className="h-3.5 w-3.5" /> Upload report
                        </Button>
                    )}
                </div>
                <div className="flex flex-wrap items-center gap-x-5 gap-y-1">
                    <ByLine r={r} />
                    <span className="text-xs text-slate-500">{formatBytes(r.file_size)}</span>
                    {reportIdentity(r) && <span className="text-xs text-slate-300" title="Reference and version">{reportIdentity(r)}</span>}
                    {r.issued_at && <span className={cn('text-xs', r.issue_status === 'DRAFT' ? 'text-amber-400/80' : 'text-emerald-400/80')}>{issuedTitle(r)}</span>}
                    <ApprovedFrom r={r} />
                    <FileHash hash={r.file_sha256} />
                </div>
                <MadeWith r={r} onSelectLayout={onSelectLayout} />
                <DraftReviewPanel r={r} engagementId={actions.engagementId} state={actions.reviewState} />
                <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-slate-800/50">
                    <Button size="sm" className="bg-primary hover:bg-primary/90 text-white gap-1.5" onClick={() => actions.onPreview(r)}>
                        <Eye className="h-3.5 w-3.5" /> Preview
                    </Button>
                    <Button size="sm" variant="outline" className="border-slate-700 text-slate-300 hover:bg-slate-800 gap-1.5" onClick={() => void downloadReport(r)}>
                        <Download className="h-3.5 w-3.5" /> Download
                    </Button>
                    {actions.canEdit && !r.issued_at && (
                        <Button size="sm" variant="outline" className="border-emerald-500/40 text-emerald-400 hover:bg-emerald-500/10 gap-1.5"
                            onClick={() => actions.onIssue(r)}
                            title={r.source === 'GENERATED' ? 'Record that this report went to the client; its finding numbers become permanent' : 'Record that this report went to the client'}>
                            <Send className="h-3.5 w-3.5" /> Issue
                        </Button>
                    )}
                    {actions.canEdit && (
                        <Button size="sm" variant="outline" className="border-slate-700 text-slate-300 hover:bg-slate-800 gap-1.5"
                            onClick={() => actions.onPin(r, !r.is_pinned)}
                            title={r.is_pinned ? 'Unpin: the newest report becomes current' : 'Keep this report current when newer ones are saved'}>
                            {r.is_pinned ? <><PinOff className="h-3.5 w-3.5" /> Unpin</> : <><Pin className="h-3.5 w-3.5" /> Pin</>}
                        </Button>
                    )}
                    {actions.canEdit && (
                        <Button size="sm" variant="ghost" className="text-slate-400 hover:text-white gap-1.5" onClick={() => actions.onEditLabel(r)}>
                            <Pencil className="h-3.5 w-3.5" /> {r.label ? 'Edit label' : 'Add label'}
                        </Button>
                    )}
                    {actions.onRegenerate && canRegenerate(r) && (
                        <Button size="sm" variant="ghost" className="text-slate-400 hover:text-white gap-1.5" onClick={() => actions.onRegenerate?.(r)}
                            title="Fill the generator below with this report's format, layout, theme, template and selections">
                            <RefreshCw className="h-3.5 w-3.5" /> Regenerate with same settings
                        </Button>
                    )}
                    <Button size="sm" variant="ghost" className="text-slate-400 hover:text-white gap-1.5" asChild>
                        <Link href={actions.evidenceHref(r)}><FolderOpen className="h-3.5 w-3.5" /> Open in Evidence</Link>
                    </Button>
                </div>
            </CardContent>
        </Card>
    );
}

function PreviousReports({ reports, actions }: { reports: EngagementReport[]; actions: ReportActions }) {
    const router = useRouter();
    const [open, setOpen] = useState(false);
    if (reports.length === 0) return null;
    return (
        <div className="rounded-lg border border-slate-800 bg-slate-900/30">
            <button type="button" onClick={() => setOpen(o => !o)} aria-expanded={open}
                className="flex w-full items-center gap-2 px-4 py-2.5 text-left text-sm text-slate-300 hover:bg-slate-800/30">
                <ChevronDown className={cn('h-4 w-4 text-slate-500 transition-transform', !open && '-rotate-90')} />
                Previous reports
                <Badge variant="secondary" className="text-[10px] h-5 px-1.5">{reports.length}</Badge>
            </button>
            {open && (
                <ul className="divide-y divide-slate-800/60 border-t border-slate-800">
                    {reports.map(r => (
                        <li key={r.id} className="flex items-center gap-3 px-4 py-2.5">
                            <FileText className="h-4 w-4 text-slate-500 shrink-0" />
                            <div className="flex-1 min-w-0">
                                <div className="flex items-center gap-2 min-w-0">
                                    <button type="button" className="truncate text-sm font-medium text-slate-200 hover:text-white hover:underline text-left"
                                        title={reportName(r)} onClick={() => actions.onPreview(r)}>{reportName(r)}</button>
                                    <FormatBadge format={r.format} />
                                    {r.is_pinned && <PinnedBadge />}
                                    {r.issued_at && <IssuedBadge r={r} />}
                                    {r.draft && !r.issued_at && <DraftBadge />}
                                    <ReviewTallyBadge r={r} state={actions.reviewState} />
                                </div>
                                <p className="text-[11px] text-slate-500 truncate">
                                    {reportIdentity(r) && <span className="text-slate-400">{reportIdentity(r)} · </span>}
                                    {r.source === 'UPLOADED' ? 'Uploaded' : 'Generated'} by{' '}
                                    <UserName name={r.generated_by_full_name} username={r.generated_by_username} /> · {formatDateTime(r.generated_at)} · {formatBytes(r.file_size)}
                                    {r.layout_name && <> · {r.layout_name}</>}
                                    {r.produced_in && <> · from {r.produced_in}</>}
                                </p>
                                <FileHash hash={r.file_sha256} className="text-[11px]" />
                                {r.issue_status === 'FINAL' && r.approved_from_id && <div><ApprovedFrom r={r} /></div>}
                                {r.issue_status === 'DRAFT' && r.review_open && (
                                    <div className="mt-2 max-w-xl"><DraftReviewPanel r={r} engagementId={actions.engagementId} state={actions.reviewState} /></div>
                                )}
                            </div>
                            <RowActionsMenu label="Report actions" actions={[
                                { label: 'Preview', icon: Eye, onSelect: () => actions.onPreview(r) },
                                { label: 'Download', icon: Download, onSelect: () => void downloadReport(r) },
                                { label: 'Issue…', icon: Send, onSelect: () => actions.onIssue(r), hidden: !actions.canEdit || !!r.issued_at },
                                { label: r.is_pinned ? 'Unpin' : 'Pin as current', icon: r.is_pinned ? PinOff : Pin,
                                  onSelect: () => actions.onPin(r, !r.is_pinned), hidden: !actions.canEdit },
                                { label: r.label ? 'Edit label' : 'Add label', icon: Pencil, onSelect: () => actions.onEditLabel(r), hidden: !actions.canEdit },
                                { label: 'Regenerate with same settings', icon: RefreshCw, onSelect: () => actions.onRegenerate?.(r),
                                  hidden: !actions.onRegenerate || !canRegenerate(r) },
                                { label: 'Open in Evidence', icon: FolderOpen, onSelect: () => router.push(actions.evidenceHref(r)) },
                            ]} />
                        </li>
                    ))}
                </ul>
            )}
        </div>
    );
}

/** The Reporting tab's report panel: current card, previous list, upload. */
export function EngagementReportsPanel({ engagementId, canEdit, onRegenerate, onSelectLayout }: {
    engagementId: string;
    /** report_generate: pin / label / upload. */
    canEdit: boolean;
    onRegenerate?: (r: EngagementReport) => void;
    onSelectLayout?: (layoutId: string) => void;
}) {
    // Reports are evidence files: listed to those who can see the evidence.
    const canView = useEngagementViewGate(engagementId, 'evidence_view');
    const { data: reports, isLoading, isError, error, refetch } = useEngagementReports(engagementId, canView);
    const pin = usePinEngagementReport(engagementId);
    const { data: reviewState } = useReportReviewState(engagementId, canView);
    const [previewing, setPreviewing] = useState<EngagementReport | null>(null);
    const [labelling, setLabelling] = useState<EngagementReport | null>(null);
    const [issuing, setIssuing] = useState<EngagementReport | null>(null);
    const [uploadOpen, setUploadOpen] = useState(false);
    // Opened from the engagement header's report chip (…#current-report):
    // the card exists only once the reports load, so scroll then.
    const loaded = !!reports;
    useEffect(() => {
        if (!loaded || typeof window === 'undefined' || window.location.hash !== `#${CURRENT_REPORT_ANCHOR}`) return;
        document.getElementById(CURRENT_REPORT_ANCHOR)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }, [loaded]);

    const actions: ReportActions = {
        canEdit,
        engagementId,
        reviewState,
        onPreview: setPreviewing,
        onEditLabel: setLabelling,
        onPin: async (r, pinned) => {
            try {
                await pin.mutateAsync({ reportId: r.id, pinned });
                toast.success(pinned ? `Pinned “${reportName(r)}” as the current report` : 'Unpinned: the newest report is current');
            } catch (err) {
                toast.error(getErrorMessage(err, pinned ? 'Failed to pin the report' : 'Failed to unpin the report'));
            }
        },
        onIssue: setIssuing,
        onRegenerate,
        evidenceHref: (r) => `/engagements/${engagementId}/evidence/${r.evidence_id}?source=evidence`,
    };

    if (!canView) return null;
    if (isLoading) {
        return (
            <div role="status" aria-busy="true" className="rounded-xl border border-slate-800 bg-slate-900/40 p-5 space-y-3">
                <span className="sr-only">Loading reports</span>
                <div className="flex items-center gap-3"><Skeleton className="h-9 w-9" /><Skeleton className="h-6 w-64 border-transparent" /></div>
                <Skeleton className="h-4 w-80 border-transparent" />
                <Skeleton className="h-8 w-full max-w-xl" />
            </div>
        );
    }
    if (isError) {
        return <QueryError compact title="Couldn't load this engagement's reports" error={error} onRetry={() => { void refetch(); }}
            className="rounded-xl border border-slate-800 bg-slate-900/40" />;
    }
    const current = currentReport(reports);
    const previous = (reports ?? []).filter(r => r.id !== current?.id);

    return (
        <div className="space-y-3">
            {current ? (
                <CurrentReportCard r={current} actions={actions} onSelectLayout={onSelectLayout}
                    onUpload={canEdit ? () => setUploadOpen(true) : undefined} />
            ) : canEdit ? (
                <div id={CURRENT_REPORT_ANCHOR} className="flex flex-wrap items-center gap-3 rounded-xl border border-dashed border-slate-800 px-4 py-3">
                    <FileBarChart className="h-4 w-4 text-slate-500" />
                    <p className="flex-1 min-w-[12rem] text-xs text-slate-500">
                        No report saved yet. Generate one below and use <span className="text-slate-400">Save to Engagement</span>, or upload a report made elsewhere.
                    </p>
                    <Button size="sm" variant="outline" className="border-slate-700 text-slate-300 hover:bg-slate-800 gap-1.5" onClick={() => setUploadOpen(true)}>
                        <Upload className="h-3.5 w-3.5" /> Upload report
                    </Button>
                </div>
            ) : null}
            <PreviousReports reports={previous} actions={actions} />

            <ReportPreviewDialog report={previewing} onClose={() => setPreviewing(null)} />
            <ReportLabelDialog engagementId={engagementId} report={labelling} onClose={() => setLabelling(null)} />
            <IssueReportDialog engagementId={engagementId} report={issuing} reviewState={reviewState} onClose={() => setIssuing(null)} />
            <UploadReportDialog engagementId={engagementId} open={uploadOpen} onOpenChange={setUploadOpen} hasPinned={!!reports?.some(r => r.is_pinned)} />
        </div>
    );
}

/** Preview a stored report: PDF in the browser's viewer, HTML in a sandboxed
 *  iframe (a null origin; scripts only under RedWire's locked-down report
 *  policy, lib/report-html-trust), Markdown as text, else a download. */
export function ReportPreviewDialog({ report, onClose }: { report: EngagementReport | null; onClose: () => void }) {
    const [state, setState] = useState<{ url?: string; text?: string; error?: string; loading: boolean; scripts?: boolean }>({ loading: false });
    const kind = report ? previewKind(report) : null;

    useEffect(() => {
        if (!report || !kind) { setState({ loading: false }); return; }
        let cancelled = false;
        let url: string | undefined;
        setState({ loading: true });
        fetchReportBlob(report).then(async (blob) => {
            if (cancelled) return;
            if (kind === 'markdown') setState({ text: await blob.text(), loading: false });
            else {
                const scripts = kind === 'html' && hasLockedDownCsp(await blob.text());
                if (cancelled) return;
                url = URL.createObjectURL(blob); setState({ url, loading: false, scripts });
            }
        }).catch((err) => { if (!cancelled) setState({ error: getErrorMessage(err, 'Failed to load the report'), loading: false }); });
        return () => { cancelled = true; if (url) URL.revokeObjectURL(url); };
    }, [report, kind]);

    return (
        <Dialog open={!!report} onOpenChange={(o) => { if (!o) onClose(); }}>
            <DialogContent className="max-w-5xl max-h-[90vh] flex flex-col">
                <DialogHeader>
                    <DialogTitle className="text-white flex items-center gap-2">
                        <Eye className="h-5 w-5 text-primary" /> {report ? reportName(report) : 'Report'}
                    </DialogTitle>
                    <DialogDescription asChild>
                        <div className="text-sm text-slate-400 flex flex-wrap items-center gap-3">
                            {report && (<>
                                <span className="font-medium text-slate-300">{report.filename}</span>
                                <FormatBadge format={report.format} />
                                <span className="text-xs">{formatBytes(report.file_size)} · {formatDate(report.generated_at)}</span>
                            </>)}
                        </div>
                    </DialogDescription>
                </DialogHeader>
                <div className="flex-1 min-h-0 rounded-lg border border-slate-800 bg-slate-950/50 overflow-hidden">
                    {!kind && report ? (
                        <div className="flex items-center justify-center min-h-[300px]">
                            <div className="text-center space-y-3">
                                <div className="p-4 rounded-2xl bg-slate-800/60 border border-slate-700 inline-block">
                                    {report.format === 'docx' ? <FileType2 className="h-10 w-10 text-sky-400" />
                                        : report.format === 'xlsx' ? <FileSpreadsheet className="h-10 w-10 text-lime-400" />
                                        : <Archive className="h-10 w-10 text-amber-400" />}
                                </div>
                                <p className="text-sm text-slate-400 max-w-sm">{reportFormatLabel(report.format)} files can&apos;t be previewed here. Download it to open it.</p>
                            </div>
                        </div>
                    ) : state.loading ? (
                        <div className="flex items-center justify-center min-h-[60vh]"><Spinner size="xl" className="text-slate-500" /></div>
                    ) : state.error ? (
                        <QueryError title="Couldn't load the report" error={new Error(state.error)} />
                    ) : kind === 'markdown' ? (
                        <div className="overflow-auto max-h-[65vh] p-6">
                            <pre className="whitespace-pre-wrap font-mono text-sm text-slate-300 leading-relaxed">{state.text}</pre>
                        </div>
                    ) : state.url ? (
                        <iframe
                            src={state.url}
                            className="w-full h-full min-h-[65vh]"
                            title="Report preview"
                            // HTML: never allow-same-origin, so it stays a null origin
                            // with no access to the app. Its scripts run only under
                            // RedWire's own report policy (no network, no forms);
                            // any other HTML, an uploaded file say, gets none.
                            sandbox={kind === 'html' ? (state.scripts ? 'allow-scripts' : '') : undefined}
                        />
                    ) : null}
                </div>
                <DialogFooter className="flex items-center justify-between sm:justify-between gap-2 pt-2">
                    <Button variant="ghost" onClick={onClose} className="text-slate-400 hover:text-white"><X className="h-4 w-4 mr-1.5" /> Close</Button>
                    {report && (
                        <Button onClick={() => void downloadReport(report)} className="bg-primary hover:bg-primary/90 text-white gap-1.5">
                            <Download className="h-4 w-4" /> Download
                        </Button>
                    )}
                </DialogFooter>
            </DialogContent>
        </Dialog>
    );
}

function ReportLabelDialog({ engagementId, report, onClose }: { engagementId: string; report: EngagementReport | null; onClose: () => void }) {
    const update = useUpdateEngagementReport(engagementId);
    const [label, setLabel] = useState('');
    const [producedIn, setProducedIn] = useState('');
    useEffect(() => { setLabel(report?.label ?? ''); setProducedIn(report?.produced_in ?? ''); }, [report]);
    const save = async () => {
        if (!report) return;
        try {
            await update.mutateAsync({ reportId: report.id, label: label.trim() || null,
                ...(report.source === 'UPLOADED' ? { produced_in: producedIn.trim() || null } : {}) });
            toast.success('Report updated');
            onClose();
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to update the report'));
        }
    };
    return (
        <Dialog open={!!report} onOpenChange={(o) => { if (!o) onClose(); }}>
            <DialogContent className="max-w-md" onKeyDown={submitOnEnter(save, update.isPending)}>
                <DialogHeader>
                    <DialogTitle className="text-white">Report label</DialogTitle>
                    <DialogDescription className="text-slate-400">A short note shown instead of the file name, e.g. “Draft v2” or “Final delivered”.</DialogDescription>
                </DialogHeader>
                <div className="space-y-4 py-2">
                    <div className="space-y-1.5">
                        <Label htmlFor="report-label" className="text-slate-300">Label</Label>
                        <Input id="report-label" value={label} maxLength={100} onChange={e => setLabel(e.target.value)}
                            placeholder={report?.filename} className="bg-slate-950/50 border-slate-800 text-white" autoFocus />
                    </div>
                    {report?.source === 'UPLOADED' && (
                        <div className="space-y-1.5">
                            <Label htmlFor="report-produced-in" className="text-slate-300">Produced in</Label>
                            <Input id="report-produced-in" value={producedIn} maxLength={255} onChange={e => setProducedIn(e.target.value)}
                                placeholder="e.g. Word, Dradis, the client's portal" className="bg-slate-950/50 border-slate-800 text-white" />
                        </div>
                    )}
                </div>
                <DialogFooter>
                    <Button variant="ghost" onClick={onClose}>Cancel</Button>
                    <Button type="submit" onClick={save} disabled={update.isPending} className="bg-primary hover:bg-primary/90">
                        {update.isPending && <Spinner className="mr-2" />} Save
                    </Button>
                </DialogFooter>
            </DialogContent>
        </Dialog>
    );
}

/** Issue a report: permanent. For a generated report the finding numbers it
 *  printed become fixed (backend utils/report_issue.py); an uploaded one is
 *  only recorded as issued, since RedWire can't know what it numbered. */
function IssueReportDialog({ engagementId, report, reviewState, onClose }: {
    engagementId: string; report: EngagementReport | null; reviewState?: ReportReviewState; onClose: () => void;
}) {
    const issue = useIssueEngagementReport(engagementId);
    const [label, setLabel] = useState('');
    const [reference, setReference] = useState('');
    const [version, setVersion] = useState('');
    const [pin, setPin] = useState(true);
    const choice = report ? issueStatusChoice(report, !!reviewState?.required || reviewState?.can_finalize === false) : null;
    const [issueStatus, setIssueStatus] = useState<IssueStatus>('FINAL');
    useEffect(() => {
        setLabel(report?.label ?? ''); setReference(report?.reference ?? ''); setVersion(report?.version ?? '');
        setPin(true);
        if (report) setIssueStatus(issueStatusChoice(report, !!reviewState?.required || reviewState?.can_finalize === false).initial);
        // Re-seed when another report is opened, not when the review state refetches.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [report]);
    const generated = report?.source === 'GENERATED';
    const count = report?.finding_count;
    const blockedReason = issueBlockedReason(issueStatus, reviewState);
    const blocked = !!blockedReason;
    const submit = async () => {
        if (!report || blocked) return;
        try {
            const res = await issue.mutateAsync({
                reportId: report.id, label: label.trim() || null, pin,
                reference: reference.trim() || null, version: version.trim() || null, status: issueStatus,
            });
            const parts = [`Issued “${reportName(res.report)}” as ${issueStatus === 'DRAFT' ? 'a draft' : 'final'}`];
            if (generated) {
                parts.push(res.numbers_fixed > 0
                    ? `${res.numbers_fixed} finding ${pluralize(res.numbers_fixed, 'number')} ${res.numbers_fixed === 1 ? 'is' : 'are'} now permanent`
                    : 'no new finding numbers to fix');
                if (res.numbers_moved > 0) parts.push(`${res.numbers_moved} got the next free number (another issued report had taken theirs)`);
            }
            if (issueStatus === 'DRAFT' && reviewState?.required) parts.push('reviewers have been notified');
            toast.success(parts.join('; '));
            onClose();
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to issue the report'));
        }
    };
    const draft = issueStatus === 'DRAFT';
    return (
        <Dialog open={!!report} onOpenChange={(o) => { if (!o) onClose(); }}>
            <DialogContent className="max-w-lg" onKeyDown={submitOnEnter(submit, issue.isPending || blocked)}>
                <DialogHeader>
                    <DialogTitle className="text-white flex items-center gap-2"><Send className="h-5 w-5 text-emerald-400" /> Issue report</DialogTitle>
                    <DialogDescription asChild>
                        <div className="space-y-2 text-slate-400">
                            <p>Record that <span className="text-slate-200">{report ? reportName(report) : 'this report'}</span> went out. This can&apos;t be undone.</p>
                            {generated ? (
                                <>
                                    <p>
                                        The finding numbers it printed{count != null ? <> ({count} {pluralize(count, 'finding')})</> : null} become <span className="text-slate-200">permanent</span>:
                                        every later report keeps them, new findings get the next free numbers, and a deleted finding&apos;s number is never reused.
                                        Findings are still listed most severe first, so numbers can read out of order.
                                    </p>
                                    {count == null && (
                                        <p className="text-amber-400/90">
                                            This report was saved before RedWire recorded its numbers. They&apos;ll be worked out from its saved settings and today&apos;s findings, which may differ from what it printed.
                                        </p>
                                    )}
                                </>
                            ) : (
                                <p>It wasn&apos;t generated here, so it is only recorded as issued: finding numbers don&apos;t change.</p>
                            )}
                        </div>
                    </DialogDescription>
                </DialogHeader>
                <div className="space-y-4 py-2">
                    <div className="space-y-1.5">
                        <Label className="text-slate-300" id="issue-status-label">Issue as</Label>
                        <div role="radiogroup" aria-labelledby="issue-status-label" className="grid grid-cols-2 gap-2">
                            {(['DRAFT', 'FINAL'] as IssueStatus[]).map(st => {
                                const allowed = !!choice?.allowed.includes(st);
                                const on = issueStatus === st;
                                return (
                                    <button key={st} type="button" role="radio" aria-checked={on} disabled={!allowed}
                                        onClick={() => setIssueStatus(st)}
                                        className={cn('rounded-lg border px-3 py-2 text-left transition-colors disabled:opacity-40 disabled:cursor-not-allowed',
                                            on ? (st === 'DRAFT' ? 'border-amber-500/50 bg-amber-500/10' : 'border-emerald-500/50 bg-emerald-500/10')
                                                : 'border-slate-800 bg-slate-950/50 hover:bg-accent')}>
                                        <span className={cn('block text-sm font-medium', on ? (st === 'DRAFT' ? 'text-amber-300' : 'text-emerald-300') : 'text-slate-300')}>
                                            {st === 'DRAFT' ? 'Draft' : 'Final'}
                                        </span>
                                        <span className="block text-[11px] text-slate-500">
                                            {st === 'DRAFT' ? 'For review or comment' : 'The document as delivered'}
                                        </span>
                                    </button>
                                );
                            })}
                        </div>
                        {choice?.lockedReason && <p className="text-xs text-slate-500">{choice.lockedReason}</p>}
                        {draft && reviewState?.required && (
                            <p className="text-xs text-slate-500">
                                Report review is required: members who can issue this engagement&apos;s reports are asked to review it, and a final can be issued once it has {reviewState.min_approvals} {pluralize(reviewState.min_approvals, 'approval')}.
                            </p>
                        )}
                    </div>
                    {blockedReason && (
                        <div role="alert" className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-sm">
                            <p className="flex items-start gap-2 text-amber-300">
                                <AlertTriangle className="h-4 w-4 mt-0.5 shrink-0" /> {blockedReason}
                            </p>
                        </div>
                    )}
                    <div className="space-y-1.5">
                        <Label htmlFor="issue-label" className="text-slate-300">Label</Label>
                        <Input id="issue-label" value={label} maxLength={100} onChange={e => setLabel(e.target.value)}
                            placeholder={draft ? 'e.g. Draft for review' : 'e.g. Final v1.0'} className="bg-slate-950/50 border-slate-800 text-white" autoFocus />
                    </div>
                    <div className="grid gap-4 sm:grid-cols-[1fr_8rem]">
                        <div className="space-y-1.5">
                            <Label htmlFor="issue-reference" className="text-slate-300">Reference</Label>
                            <Input id="issue-reference" value={reference} maxLength={120} onChange={e => setReference(e.target.value)}
                                placeholder="e.g. RT-2026-014" className="bg-slate-950/50 border-slate-800 text-white" />
                        </div>
                        <div className="space-y-1.5">
                            <Label htmlFor="issue-version" className="text-slate-300">Version</Label>
                            <Input id="issue-version" value={version} maxLength={40} onChange={e => setVersion(e.target.value)}
                                placeholder="e.g. 1.0" className="bg-slate-950/50 border-slate-800 text-white" />
                        </div>
                    </div>
                    <p className="text-xs text-slate-500 -mt-2">
                        What it went out as{generated ? ' (prefilled with what it printed; changing them here doesn’t change the file)' : ''}.
                    </p>
                    {report?.file_sha256 ? (
                        <FileHash hash={report.file_sha256} />
                    ) : (
                        <p className="text-xs text-slate-500">The file&apos;s SHA-256 is worked out and recorded when you issue it.</p>
                    )}
                    <div className="flex items-center justify-between gap-3">
                        <Label htmlFor="issue-pin" className="text-slate-300">Pin as the current report</Label>
                        <Switch id="issue-pin" checked={pin} onCheckedChange={setPin} />
                    </div>
                </div>
                <DialogFooter>
                    <Button variant="ghost" onClick={onClose}>Cancel</Button>
                    <Button type="submit" onClick={submit} disabled={issue.isPending || blocked}
                        className={cn('text-white', draft ? 'bg-amber-600 hover:bg-amber-600/90' : 'bg-emerald-600 hover:bg-emerald-600/90')}>
                        {issue.isPending && <Spinner className="mr-2" />} {draft ? 'Issue draft' : 'Issue final'}
                    </Button>
                </DialogFooter>
            </DialogContent>
        </Dialog>
    );
}

function UploadReportDialog({ engagementId, open, onOpenChange, hasPinned }: {
    engagementId: string; open: boolean; onOpenChange: (v: boolean) => void; hasPinned: boolean;
}) {
    const limits = useUploadLimits();
    const upload = useUploadEngagementReport(engagementId);
    const [file, setFile] = useState<File | null>(null);
    const [label, setLabel] = useState('');
    const [producedIn, setProducedIn] = useState('');
    const [pin, setPin] = useState(false);
    useEffect(() => { if (open) { setFile(null); setLabel(''); setProducedIn(''); setPin(false); } }, [open]);
    const submit = async () => {
        if (!file) return;
        try {
            await upload.mutateAsync({ file, label: label.trim() || undefined, producedIn: producedIn.trim() || undefined, pin });
            toast.success('Report uploaded');
            onOpenChange(false);
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to upload the report'));
        }
    };
    return (
        <Dialog open={open} onOpenChange={onOpenChange}>
            <DialogContent className="max-w-lg">
                <DialogHeader>
                    <DialogTitle className="text-white flex items-center gap-2"><Upload className="h-5 w-5 text-primary" /> Upload report</DialogTitle>
                    <DialogDescription className="text-slate-400">
                        A report produced in another system or delivered from elsewhere. It is stored in Evidence and listed with this engagement&apos;s reports.
                    </DialogDescription>
                </DialogHeader>
                <div className="space-y-4 py-2">
                    {!file ? (
                        <FileDropzone onFiles={(files) => setFile(files[0])} maxSizeBytes={limits.evidence} disabled={upload.isPending}
                            compact hint="PDF, Word, HTML, Markdown…" />
                    ) : (
                        <SelectedFileCard file={file} onRemove={() => setFile(null)} disabled={upload.isPending} />
                    )}
                    <div className="grid gap-4 sm:grid-cols-2">
                        <div className="space-y-1.5">
                            <Label htmlFor="upload-report-label" className="text-slate-300">Label</Label>
                            <Input id="upload-report-label" value={label} maxLength={100} onChange={e => setLabel(e.target.value)}
                                placeholder="e.g. Final delivered" className="bg-slate-950/50 border-slate-800 text-white" />
                        </div>
                        <div className="space-y-1.5">
                            <Label htmlFor="upload-report-from" className="text-slate-300">Produced in</Label>
                            <Input id="upload-report-from" value={producedIn} maxLength={255} onChange={e => setProducedIn(e.target.value)}
                                placeholder="e.g. Word, Dradis" className="bg-slate-950/50 border-slate-800 text-white" />
                        </div>
                    </div>
                    <label className="flex items-center gap-3 text-sm text-slate-300">
                        <Switch checked={pin} onCheckedChange={setPin} />
                        Pin as the current report{hasPinned && <span className="text-xs text-slate-500">(unpins the pinned one)</span>}
                    </label>
                </div>
                <DialogFooter>
                    <Button variant="ghost" onClick={() => onOpenChange(false)}>Cancel</Button>
                    <Button type="submit" onClick={submit} disabled={!file || upload.isPending} className="bg-primary hover:bg-primary/90">
                        {upload.isPending ? <><Spinner className="mr-2" /> Uploading…</> : 'Upload'}
                    </Button>
                </DialogFooter>
            </DialogContent>
        </Dialog>
    );
}

/** The engagement page's title-line chip: "Report: <name> · <date>" (pin
 *  icon when pinned), linking to the Reporting tab's current-report card.
 *  Nothing while loading, on error, or when the engagement has no report. */
export function CurrentReportChip({ engagementId, href, className }: { engagementId: string; href: string; className?: string }) {
    const canView = useEngagementViewGate(engagementId, 'evidence_view');
    const { data } = useEngagementReports(engagementId, canView);
    const r = currentReport(data);
    if (!r) return null;
    const name = reportName(r);
    return (
        <Link href={href} title={`${r.is_pinned ? 'Pinned' : 'Latest'} report: ${name} · ${formatDateTime(r.generated_at)}`}
            className={cn('inline-flex min-w-0 max-w-full overflow-hidden whitespace-nowrap items-center gap-1.5 rounded-full border border-slate-700 bg-slate-900/60 px-2.5 py-0.5 text-xs text-slate-300 hover:border-primary/40 hover:text-white transition-colors', className)}>
            {r.is_pinned ? <Pin className="h-3 w-3 shrink-0 text-primary" /> : <FileBarChart className="h-3 w-3 shrink-0 text-slate-400" />}
            <span className="shrink-0 text-slate-500">Report:</span>
            <span className="truncate">{name}</span>
            <span className="shrink-0 text-slate-500">· {formatDate(r.generated_at)}</span>
        </Link>
    );
}
