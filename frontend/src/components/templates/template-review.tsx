'use client';

/**
 * Review-workflow pieces shared by the template editors and the /templates
 * preview dialogs (finding / test case templates, runbooks):
 *
 * - `ReviewerFeedbackBanner` — a rejected draft's review note.
 * - `TemplateAuthorship` — author, submitted, publisher (names come from the
 *   *_by_full_name / *_by_username fields every template response carries).
 * - `PreviewReviewPanel` — approve / reject a submission from the preview,
 *   for holders of the library's manage permission (the backend's reviewer).
 */
import { useState } from 'react';
import { toast } from 'sonner';
import { AlertTriangle, Check, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { getErrorMessage } from '@/components/ui/confirm-dialog';
import type { LibraryConfig, LibraryItem } from '@/components/templates/library-tab';
import { formatDate } from '@/lib/dates';
import type { TemplateStatus } from '@/lib/types';
import { cn, parseUTCDate } from '@/lib/utils';

/** The author / publisher fields of a template response (utils.user_refs). */
export interface TemplateAuthorFields {
    status: TemplateStatus;
    created_by?: string | null;
    created_at?: string | null;
    submitted_at?: string | null;
    published_at?: string | null;
    published_by?: string | null;
}

type UserRefs = {
    created_by_full_name?: string | null;
    created_by_username?: string | null;
    published_by_full_name?: string | null;
    published_by_username?: string | null;
};

const when = (iso?: string | null) => (iso ? formatDate(parseUTCDate(iso)) : null);

/** A rejected draft's feedback (the backend clears the note on resubmit / publish). */
export function ReviewerFeedbackBanner({ status, note, className }: {
    status?: TemplateStatus; note?: string | null; className?: string;
}) {
    if (status !== 'DRAFT' || !note) return null;
    return (
        <div role="status" className={cn('rounded-lg border border-yellow-500/30 bg-yellow-500/5 p-4', className)}>
            <div className="flex items-center gap-2 mb-2">
                <AlertTriangle className="h-4 w-4 text-yellow-400" />
                <span className="text-xs uppercase tracking-wide text-yellow-400 font-medium">Reviewer Feedback</span>
            </div>
            <p className="text-sm text-slate-200 whitespace-pre-wrap">{note}</p>
        </div>
    );
}

/** "By Alice · submitted 3 Dec · published by Bob on 4 Dec". */
export function TemplateAuthorship({ item, className }: { item: TemplateAuthorFields; className?: string }) {
    const refs = item as TemplateAuthorFields & UserRefs;
    const author = refs.created_by_full_name || refs.created_by_username || (item.created_by ? null : 'a deleted user');
    const publisher = refs.published_by_full_name || refs.published_by_username;
    const parts: string[] = [];
    if (author) parts.push(`By ${author}${when(item.created_at) ? ` on ${when(item.created_at)}` : ''}`);
    if (item.status === 'SUBMITTED' && item.submitted_at) parts.push(`submitted ${when(item.submitted_at)}`);
    if ((item.status === 'PUBLISHED' || item.status === 'ARCHIVED') && (publisher || item.published_at)) {
        parts.push(`published${publisher ? ` by ${publisher}` : ''}${item.published_at ? ` on ${when(item.published_at)}` : ''}`);
    }
    if (parts.length === 0) return null;
    return <p className={cn('text-xs text-muted-foreground', className)}>{parts.join(' · ')}</p>;
}

/** Approve / reject a SUBMITTED template inside its preview. Renders nothing
 *  unless `canReview` (the library's manage permission) and the item is
 *  awaiting review. `onDone` runs after either action (close the dialog). */
export function PreviewReviewPanel<T extends LibraryItem>({ config: c, item, canReview, onDone }: {
    config: LibraryConfig<T>;
    item: T;
    canReview: boolean;
    onDone: () => void;
}) {
    const approve = c.useApprove();
    const reject = c.useReject();
    const [rejecting, setRejecting] = useState(false);
    const [note, setNote] = useState('');
    if (!canReview || item.status !== 'SUBMITTED') return null;

    const onApprove = async () => {
        try {
            // Pinned to the revision on screen (GHSA-9cvp-w26m-49j9): a change
            // since the preview loaded is refused with 409.
            await approve.mutateAsync({ id: item.id, expected_updated_at: item.updated_at ?? undefined });
            toast.success(`${c.kind} published`);
            onDone();
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to publish'));
        }
    };
    const onReject = async () => {
        const text = note.trim();
        if (!text) return;
        try {
            await reject.mutateAsync({ id: item.id, review_note: text });
            toast.success('Submission rejected');
            onDone();
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to reject'));
        }
    };

    return (
        <div className="rounded-lg border border-primary/30 bg-primary/5 p-4 space-y-3">
            <div className="flex items-center justify-between gap-3 flex-wrap">
                <span className="text-sm text-slate-200">Awaiting review</span>
                {!rejecting && (
                    <div className="flex items-center gap-2">
                        <Button size="sm" variant="outline" className="gap-1.5 border-red-500/40 text-red-400 hover:bg-red-500/10 hover:text-red-300"
                            onClick={() => setRejecting(true)}>
                            <X className="h-4 w-4" /> Reject
                        </Button>
                        <Button size="sm" className="gap-1.5 bg-green-600 hover:bg-green-700 text-white" disabled={approve.isPending}
                            onClick={onApprove}>
                            <Check className="h-4 w-4" /> Approve &amp; publish
                        </Button>
                    </div>
                )}
            </div>
            {rejecting && (
                <div className="space-y-2">
                    <Label htmlFor={`preview-reject-${item.id}`} className="text-slate-300 text-xs uppercase tracking-wide">Feedback for the author</Label>
                    <Textarea id={`preview-reject-${item.id}`} value={note} onChange={e => setNote(e.target.value)} autoFocus
                        placeholder="What needs to change before this can be published?" rows={4}
                        className="bg-slate-800/50 border-slate-700" />
                    <div className="flex justify-end gap-2">
                        <Button size="sm" variant="ghost" onClick={() => { setRejecting(false); setNote(''); }}>Cancel</Button>
                        <Button size="sm" className="gap-1.5 bg-red-600 hover:bg-red-700 text-white" disabled={!note.trim() || reject.isPending}
                            onClick={onReject}>
                            <X className="h-4 w-4" /> Reject to draft
                        </Button>
                    </div>
                </div>
            )}
        </div>
    );
}
