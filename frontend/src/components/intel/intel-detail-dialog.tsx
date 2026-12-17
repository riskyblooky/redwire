'use client';

import { MarkdownPreview } from '@/components/ui/markdown-editor';
import { FileDropzone } from '@/components/ui/file-dropzone';
import { useUploadLimits } from '@/lib/hooks/use-upload-limits';

import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { LinkedEntitiesList } from '@/components/ui/linked-entities-list';
import {
    Dialog,
    DialogContent,
    DialogHeader,
    DialogTitle,
    DialogDescription,
} from '@/components/ui/dialog';
import {
    Bug,
    Shield,
    Newspaper,
    BookOpen,
    Zap,
    FileText,
    ExternalLink,
    Link2,
    Trash2,
    Paperclip,
    Download,
    Pencil,
    CheckCircle2,
    XCircle,
    RotateCcw,
    type LucideIcon,
} from 'lucide-react';
import { useState } from 'react';
import { useRouter } from 'next/navigation';
import {
    useIntelItem, useUnlinkIntel, useUploadIntelAttachment, useDeleteIntelAttachment, useSetIntelReviewStatus,
    type IntelReviewStatus,
} from '@/lib/hooks/use-intel';
import { IntelEditDialog } from '@/components/intel/intel-edit-dialog';
import { IntelLinkDialog } from '@/components/intel/intel-link-dialog';
import { apiErrorMessage } from '@/lib/api';
import { toast } from 'sonner';
import api from '@/lib/api';
import { downloadBlob, filenameFromDisposition } from '@/lib/download';
import { SEVERITY_BADGE } from '@/lib/severity';
import { useGlobalPermission } from '@/lib/hooks/use-permissions';
import { useConfirmDialog } from '@/components/ui/confirm-dialog';
import { formatBytes, timeAgo, pluralize } from '@/lib/utils';
import { Spinner } from '@/components/ui/spinner';
import { QueryError } from '@/components/ui/query-error';

// ── Constants ───────────────────────────────────────────────────

export const INTEL_TYPE_CONFIG: Record<string, { label: string; color: string; icon: LucideIcon }> = {
    CVE: { label: 'CVE', color: 'bg-red-500/15 text-red-400 border-red-500/30', icon: Bug },
    ADVISORY: { label: 'Advisory', color: 'bg-amber-500/15 text-amber-400 border-amber-500/30', icon: Shield },
    ARTICLE: { label: 'Article', color: 'bg-blue-500/15 text-blue-400 border-blue-500/30', icon: Newspaper },
    ZINE: { label: 'Zine', color: 'bg-purple-500/15 text-purple-400 border-purple-500/30', icon: BookOpen },
    EXPLOIT: { label: 'Exploit', color: 'bg-rose-500/15 text-rose-400 border-rose-500/30', icon: Zap },
    OTHER: { label: 'Other', color: 'bg-slate-500/15 text-slate-400 border-slate-500/30', icon: FileText },
};

export const INTEL_SEVERITY_CONFIG: Record<string, { label: string; color: string }> = {
    CRITICAL: { label: 'Critical', color: SEVERITY_BADGE.CRITICAL },
    HIGH: { label: 'High', color: SEVERITY_BADGE.HIGH },
    MEDIUM: { label: 'Medium', color: SEVERITY_BADGE.MEDIUM },
    LOW: { label: 'Low', color: SEVERITY_BADGE.LOW },
    INFO: { label: 'Info', color: SEVERITY_BADGE.INFO },
};

export const INTEL_REVIEW_CONFIG: Record<IntelReviewStatus, { label: string; color: string }> = {
    NEW: { label: 'New', color: 'bg-cyan-500/15 text-cyan-400 border-cyan-500/30' },
    REVIEWED: { label: 'Reviewed', color: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30' },
    DISMISSED: { label: 'Dismissed', color: 'bg-slate-500/15 text-slate-400 border-slate-500/30' },
};


// ── Component ───────────────────────────────────────────────────

interface IntelDetailDialogProps {
    itemId: string;
    onClose: () => void;
}

export function IntelDetailDialog({ itemId, onClose }: IntelDetailDialogProps) {
    const uploadLimits = useUploadLimits();
    const { data: item, isLoading, isError, error, refetch } = useIntelItem(itemId);
    const unlinkIntel = useUnlinkIntel();
    const uploadAttachment = useUploadIntelAttachment();
    const deleteAttachment = useDeleteIntelAttachment();
    const setReview = useSetIntelReviewStatus();
    const router = useRouter();
    const [editing, setEditing] = useState(false);
    const [linking, setLinking] = useState(false);
    // Attachments and links change the item: intel_edit, as the API checks.
    const canEdit = useGlobalPermission('intel_edit');
    const { confirm, ConfirmDialog } = useConfirmDialog();

    if (!item && isLoading) {
        return (
            <Dialog open onOpenChange={() => onClose()}>
                <DialogContent className="bg-slate-900 border-slate-700 text-white">
                    <DialogHeader>
                        <DialogTitle className="sr-only">Loading intel item</DialogTitle>
                    </DialogHeader>
                    <div className="flex items-center justify-center py-12">
                        <Spinner size="xl" className="text-cyan-400" />
                    </div>
                </DialogContent>
            </Dialog>
        );
    }

    if (!item && isError) {
        return (
            <Dialog open onOpenChange={() => onClose()}>
                <DialogContent className="bg-slate-900 border-slate-700 text-white">
                    <DialogHeader>
                        <DialogTitle className="sr-only">Intel item</DialogTitle>
                    </DialogHeader>
                    <QueryError title="Couldn't load this intel item" error={error} onRetry={() => { void refetch(); }} />
                </DialogContent>
            </Dialog>
        );
    }

    if (!item) return null;

    const typeConf = INTEL_TYPE_CONFIG[item.item_type] || INTEL_TYPE_CONFIG.OTHER;
    const TypeIcon = typeConf.icon;
    const allLinked = [...(item.linked_findings || []), ...(item.linked_testcases || []), ...(item.linked_notes || [])];
    const review = INTEL_REVIEW_CONFIG[item.review_status] || INTEL_REVIEW_CONFIG.NEW;

    const markAs = async (status: IntelReviewStatus) => {
        try {
            await setReview.mutateAsync({ ids: [itemId], status });
            toast.success(`Marked ${INTEL_REVIEW_CONFIG[status].label.toLowerCase()}`);
        } catch (err) {
            toast.error(apiErrorMessage(err, 'Failed to update review state'));
        }
    };

    const handleFileUpload = async (files: File[]) => {
        if (files.length === 0) return;
        try {
            await uploadAttachment.mutateAsync({ itemId, files });
            toast.success(`${files.length} ${pluralize(files.length, 'file')} uploaded`);
        } catch {
            toast.error('Upload failed');
        }
    };

    const handleDownload = async (attachmentId: string, fallbackName: string) => {
        try {
            const res = await api.get<Blob>(`/intel/items/${itemId}/attachments/${attachmentId}/download`, { responseType: 'blob' });
            downloadBlob(res.data, filenameFromDisposition(res.headers['content-disposition'], fallbackName));
        } catch {
            toast.error('Download failed');
        }
    };

    return (
        <Dialog open onOpenChange={() => onClose()}>
            <DialogContent className="bg-slate-900 border-slate-700 text-white sm:max-w-2xl max-h-[80vh] overflow-y-auto">
                <div className="w-full min-w-0" style={{ overflowWrap: 'anywhere' }}>
                <DialogHeader>
                    <DialogTitle className="flex items-center gap-2 text-lg min-w-0 pr-6">
                        <div className={`p-1.5 rounded-lg border shrink-0 ${typeConf.color}`}>
                            <TypeIcon className="h-4 w-4" />
                        </div>
                        <span className="truncate min-w-0" title={item.title}>{item.title}</span>
                    </DialogTitle>
                    <DialogDescription className="sr-only">Intel item details</DialogDescription>
                    <div className="flex items-center gap-3 pt-1 flex-wrap">
                        {item.cve_id && (
                            <Badge className="text-xs bg-red-500/10 text-red-400 border-red-500/30 font-mono">
                                {item.cve_id}
                            </Badge>
                        )}
                        {item.severity && INTEL_SEVERITY_CONFIG[item.severity] && (
                            <Badge className={`text-xs ${INTEL_SEVERITY_CONFIG[item.severity].color}`}>
                                {INTEL_SEVERITY_CONFIG[item.severity].label}
                            </Badge>
                        )}
                        <Badge className={`text-xs ${typeConf.color}`}>
                            {typeConf.label}
                        </Badge>
                        <Badge className={`text-xs ${review.color}`}>{review.label}</Badge>
                        {item.source && <span className="text-xs text-slate-500">via {item.source}</span>}
                    </div>
                    {item.review_status !== 'NEW' && item.reviewed_at && (
                        <p className="text-xs text-muted-foreground">
                            {review.label} {item.reviewed_by_username ? <>by {item.reviewed_by_full_name || item.reviewed_by_username} </> : null}{timeAgo(item.reviewed_at)}
                        </p>
                    )}
                    <div className="flex items-center gap-2 pt-2 flex-wrap">
                        {canEdit && item.review_status !== 'REVIEWED' && (
                            <Button size="sm" variant="outline" className="h-7 gap-1.5 border-slate-700 hover:bg-accent"
                                disabled={setReview.isPending} onClick={() => markAs('REVIEWED')}>
                                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" /> Mark reviewed
                            </Button>
                        )}
                        {canEdit && item.review_status !== 'DISMISSED' && (
                            <Button size="sm" variant="outline" className="h-7 gap-1.5 border-slate-700 hover:bg-accent"
                                disabled={setReview.isPending} onClick={() => markAs('DISMISSED')}>
                                <XCircle className="h-3.5 w-3.5 text-slate-400" /> Dismiss
                            </Button>
                        )}
                        {canEdit && item.review_status !== 'NEW' && (
                            <Button size="sm" variant="outline" className="h-7 gap-1.5 border-slate-700 hover:bg-accent"
                                disabled={setReview.isPending} onClick={() => markAs('NEW')}>
                                <RotateCcw className="h-3.5 w-3.5" /> Back to new
                            </Button>
                        )}
                        {canEdit && (
                            <Button size="sm" variant="outline" className="h-7 gap-1.5 border-slate-700 hover:bg-accent"
                                onClick={() => setEditing(true)}>
                                <Pencil className="h-3.5 w-3.5" /> Edit
                            </Button>
                        )}
                        {canEdit && (
                            <Button size="sm" variant="outline" className="h-7 gap-1.5 border-slate-700 hover:bg-accent"
                                onClick={() => setLinking(true)}>
                                <Link2 className="h-3.5 w-3.5" /> Link to…
                            </Button>
                        )}
                        <Button size="sm" variant="outline" className="h-7 gap-1.5 border-slate-700 hover:bg-accent"
                            title="Open a new finding pre-filled from this item, in an engagement you choose"
                            onClick={() => router.push(`/findings/new?intelItemId=${encodeURIComponent(itemId)}`)}>
                            <Bug className="h-3.5 w-3.5 text-red-400" /> Create finding
                        </Button>
                    </div>
                </DialogHeader>

                <div className="space-y-5 mt-2">
                    {/* Content */}
                    {item.content && (
                        <div className="rounded-lg bg-slate-950/50 border border-slate-800 p-4" style={{ overflowWrap: 'anywhere', wordBreak: 'break-word' }}>
                            <MarkdownPreview value={item.content} theme="dark" />
                        </div>
                    )}

                    {/* Source URL (an entry without a link is keyed by its guid
                        or a urn:redwire:intel: hash — not something to open) */}
                    {item.source_url && /^https?:\/\//i.test(item.source_url) && (
                        <a
                            href={item.source_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="flex items-center gap-2 text-sm text-cyan-400 hover:text-cyan-300 transition-colors min-w-0"
                        >
                            <ExternalLink className="h-4 w-4 shrink-0" />
                            <span className="truncate">{item.source_url}</span>
                        </a>
                    )}

                    {/* Attachments */}
                    {((item.attachments && item.attachments.length > 0) || item.source === 'manual') && (
                        <div className="space-y-2">
                            <div className="flex items-center justify-between">
                                <h4 className="text-sm font-semibold text-white flex items-center gap-2">
                                    <Paperclip className="h-4 w-4 text-cyan-400" />
                                    Attachments
                                    <span className="text-xs text-slate-500">({item.attachments?.length || 0})</span>
                                </h4>
                                {uploadAttachment.isPending && (
                                    <Spinner size="sm" className="text-slate-400" />
                                )}
                            </div>
                            {item.attachments && item.attachments.length > 0 ? (
                                <div className="space-y-1">
                                    {item.attachments.map(att => (
                                        <div key={att.id} className="flex items-center justify-between rounded-lg bg-slate-950/50 border border-slate-800 px-3 py-2 min-w-0">
                                            <div className="flex items-center gap-2 min-w-0 flex-1">
                                                <FileText className="h-4 w-4 text-slate-500 shrink-0" />
                                                <span className="text-sm text-slate-300 truncate">{att.original_filename}</span>
                                                <span className="text-[10px] text-slate-600 shrink-0">{formatBytes(att.file_size)}</span>
                                            </div>
                                            <div className="flex items-center gap-1 shrink-0">
                                                <Button aria-label="Download"
                                                    variant="ghost"
                                                    size="icon"
                                                    className="h-6 w-6 text-slate-500 hover:text-cyan-400"
                                                    onClick={() => handleDownload(att.id, att.original_filename)}
                                                >
                                                    <Download className="h-3 w-3" />
                                                </Button>
                                                {canEdit && <Button
                                                    variant="ghost"
                                                    size="icon"
                                                    className="h-6 w-6 text-slate-600 hover:text-red-400"
                                                    aria-label="Delete attachment"
                                                    onClick={async () => {
                                                        if (!await confirm({
                                                            title: 'Delete Attachment',
                                                            description: `Delete "${att.original_filename}"? This cannot be undone.`,
                                                            confirmLabel: 'Delete',
                                                        })) return;
                                                        await deleteAttachment.mutateAsync({ itemId, attachmentId: att.id });
                                                        toast.success('Attachment deleted');
                                                    }}
                                                >
                                                    <Trash2 className="h-3 w-3" />
                                                </Button>}
                                            </div>
                                        </div>
                                    ))}
                                </div>
                            ) : null}

                            {item.source === 'manual' && canEdit && (
                                <FileDropzone
                                    onFiles={handleFileUpload}
                                    multiple
                                    maxSizeBytes={uploadLimits.intel_attachment}
                                    disabled={uploadAttachment.isPending}
                                    compact
                                    hint="Reports, IOCs, samples, or screenshots"
                                />
                            )}
                        </div>
                    )}

                    {/* Linked Entities */}
                    <div className="space-y-2">
                        <h4 className="text-sm font-semibold text-white flex items-center gap-2">
                            <Link2 className="h-4 w-4 text-cyan-400" />
                            Linked Entities
                            <span className="text-xs text-slate-500">({allLinked.length})</span>
                        </h4>
                        <LinkedEntitiesList
                            entities={allLinked}
                            emptyText="No linked findings, test cases, or notes yet."
                            onUnlink={!canEdit ? undefined : async (entity) => {
                                await unlinkIntel.mutateAsync({ itemId, entityType: entity.type, entityId: entity.id });
                                toast.success('Unlinked');
                            }}
                        />
                    </div>

                    {/* Meta */}
                    <div className="flex items-center gap-4 text-xs text-slate-500 border-t border-slate-800 pt-3">
                        <span>Created {timeAgo(item.created_at)}</span>
                        {item.published_at && <span>Published {timeAgo(item.published_at)}</span>}
                    </div>
                </div>
                </div>
            </DialogContent>
            <ConfirmDialog />
            {editing && <IntelEditDialog item={item} onClose={() => setEditing(false)} />}
            {linking && (
                <IntelLinkDialog
                    itemId={itemId}
                    linked={{
                        finding: (item.linked_findings || []).map(e => e.id),
                        testcase: (item.linked_testcases || []).map(e => e.id),
                        note: (item.linked_notes || []).map(e => e.id),
                    }}
                    onClose={() => setLinking(false)}
                />
            )}
        </Dialog>
    );
}
