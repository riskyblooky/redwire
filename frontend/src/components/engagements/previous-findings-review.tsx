'use client';

/**
 * "Review previous findings" (docs/finding-history.md): from the
 * engagement's Findings tab, walk the findings the client's earlier
 * engagements left open and record what this engagement found for each:
 *
 * - Still open / Re-found / Partially fixed: link it to a finding here
 *   (an existing one, or a copy made now: title, write-up, severity and
 *   marking; not evidence or assets).
 * - Fixed / Not tested: a verification, kept on this engagement. Fixed can
 *   also mark the older finding fixed (off by default; needs edit rights
 *   there).
 *
 * Earlier engagements the user can't open are left out and counted.
 */

import { useMemo, useState } from 'react';
import Link from 'next/link';
import { History, RotateCcw } from 'lucide-react';
import { toast } from 'sonner';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Progress } from '@/components/ui/progress';
import { QueryError } from '@/components/ui/query-error';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Spinner } from '@/components/ui/spinner';
import { Textarea } from '@/components/ui/textarea';
import { getErrorMessage } from '@/components/ui/confirm-dialog';
import { SEVERITY_BADGE } from '@/lib/severity';
import { cn } from '@/lib/utils';
import { useDebounce } from '@/lib/hooks/use-debounce';
import { useFindingsPage } from '@/lib/hooks/use-findings';
import {
    useDeleteVerification,
    usePreviousFindingsReview,
    useRecordReview,
    type ReviewItem,
    type ReviewOutcome,
} from '@/lib/hooks/use-previous-findings-review';
import { useDeleteFindingLink } from '@/lib/hooks/use-finding-links';
import { groupReviewItems, monthYear, outcomeTone, previousLabel, REVIEW_OUTCOMES, reviewSummary } from '@/lib/finding-history';

/** The Findings tab button: shown once the engagement has a client and
 *  something to review; the badge counts what is left. */
export function ReviewPreviousFindingsButton({ engagementId }: { engagementId: string }) {
    const [open, setOpen] = useState(false);
    const probe = usePreviousFindingsReview(engagementId, { limit: 1 });
    if (!probe.data?.has_client || probe.data.total === 0) return null;
    const left = probe.data.unreviewed;
    return (
        <>
            <Button size="sm" variant="outline" className="h-9 text-xs gap-1.5" onClick={() => setOpen(true)}
                title="Walk the findings the client's earlier engagements left open">
                <History className="h-4 w-4" />
                Review previous findings
                {left > 0 && <Badge className="ml-1 h-5 px-1.5 text-[10px] bg-primary/20 text-primary border-0">{left}</Badge>}
            </Button>
            {open && <ReviewDialog engagementId={engagementId} open={open} onOpenChange={setOpen} />}
        </>
    );
}

function ReviewDialog({ engagementId, open, onOpenChange }: { engagementId: string; open: boolean; onOpenChange: (o: boolean) => void }) {
    const review = usePreviousFindingsReview(engagementId, { enabled: open });
    const [hideReviewed, setHideReviewed] = useState(false);
    const d = review.data;
    const groups = useMemo(() => {
        const items = (d?.items ?? []).filter((i) => !hideReviewed || i.state === 'unreviewed');
        return groupReviewItems(items);
    }, [d, hideReviewed]);

    return (
        <Dialog open={open} onOpenChange={onOpenChange}>
            <DialogContent className="max-w-4xl max-h-[88vh] flex flex-col gap-4">
                <DialogHeader>
                    <DialogTitle className="flex items-center gap-2"><History className="h-5 w-5 text-primary" />Review previous findings</DialogTitle>
                    <DialogDescription>
                        Findings the client&apos;s earlier engagements left open. Record what this engagement found for each;
                        reports print it under the finding and in the Previous findings block.
                    </DialogDescription>
                </DialogHeader>

                {review.isError ? (
                    <QueryError title="Couldn't load the earlier findings" error={review.error} onRetry={() => { void review.refetch(); }} />
                ) : review.isLoading || !d ? (
                    <div className="flex items-center justify-center py-12"><Spinner size="lg" className="text-primary" /></div>
                ) : (
                    <>
                        <div className="flex items-center gap-4">
                            <div className="flex-1 space-y-1">
                                <div className="flex justify-between text-xs text-muted-foreground">
                                    <span>{d.reviewed} of {d.total} reviewed</span>
                                    {d.unreviewed > 0 && <span>{d.unreviewed} left</span>}
                                </div>
                                <Progress value={d.total ? (d.reviewed / d.total) * 100 : 0} className="h-1.5" />
                            </div>
                            <label className="flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
                                <Checkbox checked={hideReviewed} onCheckedChange={(c) => setHideReviewed(!!c)} />
                                Hide reviewed
                            </label>
                        </div>
                        {(d.hidden_engagements > 0 || d.total > d.items.length) && (
                            <p className="text-[11px] text-muted-foreground">
                                {d.hidden_engagements > 0 && `${d.hidden_engagements} earlier engagement${d.hidden_engagements === 1 ? '' : 's'} you can't open ${d.hidden_engagements === 1 ? 'is' : 'are'} left out. `}
                                {d.total > d.items.length && `Showing the first ${d.items.length} of ${d.total}.`}
                            </p>
                        )}
                        <div className="flex-1 overflow-y-auto -mx-1 px-1 space-y-5">
                            {groups.length === 0 ? (
                                <p className="py-10 text-center text-sm text-muted-foreground">
                                    {hideReviewed ? 'Everything is reviewed.' : 'Nothing to review.'}
                                </p>
                            ) : groups.map((g) => (
                                <section key={g.engagementId} className="space-y-2">
                                    <h3 className="flex items-baseline gap-2 text-sm font-semibold text-white">
                                        <Link href={`/engagements/${g.engagementId}`} className="hover:underline">{g.name}</Link>
                                        <span className="text-xs font-normal text-muted-foreground">
                                            {monthYear(g.start)}{g.unreviewed ? ` · ${g.unreviewed} left` : ''}
                                        </span>
                                    </h3>
                                    <ul className="space-y-1.5">
                                        {g.items.map((it) => (
                                            <ReviewRow key={it.previous.finding_id ?? previousLabel(it.previous)} item={it}
                                                engagementId={engagementId} canEdit={d.can_edit} canCreate={d.can_create} />
                                        ))}
                                    </ul>
                                </section>
                            ))}
                        </div>
                    </>
                )}
            </DialogContent>
        </Dialog>
    );
}

function ReviewRow({ item, engagementId, canEdit, canCreate }: {
    item: ReviewItem; engagementId: string; canEdit: boolean; canCreate: boolean;
}) {
    const [picking, setPicking] = useState<ReviewOutcome | null>(null);
    const undoVer = useDeleteVerification();
    const undoLink = useDeleteFindingLink();
    const p = item.previous;
    const reviewed = item.state !== 'unreviewed';

    const undo = () => {
        const onError = (e: unknown) => toast.error(getErrorMessage(e, "Couldn't undo"));
        if (item.verification) undoVer.mutate(item.verification.id, { onError });
        else for (const l of item.links.filter((x) => x.relation !== 'RELATED')) undoLink.mutate(l.link_id, { onError });
    };

    return (
        <li className={cn('rounded-lg border px-3 py-2.5', reviewed ? 'border-slate-800/60 bg-slate-950/20' : 'border-slate-800 bg-slate-900/40')}>
            <div className="flex items-start justify-between gap-3">
                <div className="min-w-0 space-y-1">
                    <div className="flex items-center gap-2">
                        {p.severity && <Badge variant="outline" className={cn('text-[9px] px-1.5 py-0 shrink-0', SEVERITY_BADGE[p.severity] ?? '')}>{p.severity}</Badge>}
                        {p.finding_id && !p.snapshot_only ? (
                            <Link href={`/findings/${p.finding_id}`} target="_blank" className="truncate text-sm text-white hover:underline">{previousLabel(p)}</Link>
                        ) : (
                            <span className="truncate text-sm text-white">{previousLabel(p)}</span>
                        )}
                    </div>
                    {p.status_label && <div className="text-[11px] text-muted-foreground">{p.status_label} there</div>}
                </div>
                <div className="flex shrink-0 flex-wrap items-center justify-end gap-1">
                    {reviewed ? (
                        <>
                            <Badge variant="outline" className={cn('text-[10px] max-w-[22rem] truncate',
                                outcomeTone(item.verification?.outcome ?? item.links.find((l) => l.relation !== 'RELATED')?.relation))}>
                                {reviewSummary(item)}
                            </Badge>
                            {item.verification?.marked_fixed && <span className="text-[10px] text-muted-foreground">marked fixed there</span>}
                            {canEdit && (
                                <Button aria-label="Undo" size="icon" variant="ghost" className="h-7 w-7 text-slate-500 hover:text-white"
                                    onClick={undo} disabled={undoVer.isPending || undoLink.isPending} title="Undo">
                                    <RotateCcw className="h-3.5 w-3.5" />
                                </Button>
                            )}
                        </>
                    ) : canEdit ? (
                        REVIEW_OUTCOMES.map((o) => (
                            <Button key={o.value} size="sm" variant="outline"
                                className={cn('h-7 px-2 text-[11px]', picking === o.value && outcomeTone(o.value))}
                                onClick={() => setPicking(picking === o.value ? null : o.value)}>
                                {o.label}
                            </Button>
                        ))
                    ) : (
                        <span className="text-[11px] text-muted-foreground">Not reviewed</span>
                    )}
                </div>
            </div>
            {picking && !reviewed && p.finding_id && (
                <RecordForm key={picking} outcome={picking} previousFindingId={p.finding_id} previousRef={p.report_number}
                    previousEngagement={p.engagement_name} engagementId={engagementId} canCreate={canCreate}
                    onDone={() => setPicking(null)} />
            )}
        </li>
    );
}

function RecordForm({ outcome, previousFindingId, previousRef, previousEngagement, engagementId, canCreate, onDone }: {
    outcome: ReviewOutcome; previousFindingId: string; previousRef: string | null; previousEngagement: string | null;
    engagementId: string; canCreate: boolean; onDone: () => void;
}) {
    const links = REVIEW_OUTCOMES.find((o) => o.value === outcome)?.links ?? false;
    const record = useRecordReview(engagementId);
    const [target, setTarget] = useState<string>(canCreate ? '__new__' : '');
    const [note, setNote] = useState('');
    const [markFixed, setMarkFixed] = useState(false);
    const [q, setQ] = useState('');
    const debounced = useDebounce(q, 300);
    const findings = useFindingsPage({ engagement_id: engagementId, q: debounced || undefined, sort_by: 'title',
        sort_order: 'asc', skip: 0, limit: 50 }, links);

    const submit = () => {
        record.mutate({
            previous_finding_id: previousFindingId, outcome, note: note.trim() || null,
            ...(links ? (target === '__new__' ? { create_finding: true } : { finding_id: target })
                : { mark_previous_fixed: outcome === 'FIXED' && markFixed }),
        }, {
            onSuccess: (r) => {
                toast.success(r.created_finding_id ? 'Recorded; the finding was copied here' : 'Recorded');
                onDone();
            },
            onError: (e) => toast.error(getErrorMessage(e, "Couldn't record it")),
        });
    };

    return (
        <div className="mt-3 space-y-3 border-t border-slate-800 pt-3">
            {links && (
                <div className="space-y-1.5">
                    <div className="text-[11px] text-muted-foreground">The finding in this engagement</div>
                    <div className="flex gap-2">
                        <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter findings…" className="h-8 w-48 text-xs" />
                        <Select value={target} onValueChange={setTarget}>
                            <SelectTrigger className="h-8 flex-1 text-xs"><SelectValue placeholder="Pick a finding" /></SelectTrigger>
                            <SelectContent>
                                {canCreate && <SelectItem value="__new__" className="text-xs">Copy it into a new finding here</SelectItem>}
                                {(findings.data?.rows ?? []).map((f) => (
                                    <SelectItem key={f.id} value={f.id} className="text-xs">{f.title}</SelectItem>
                                ))}
                            </SelectContent>
                        </Select>
                    </div>
                    {target === '__new__' && (
                        <p className="text-[11px] text-muted-foreground">Copies the title, write-up, severity and marking; not evidence or assets.</p>
                    )}
                </div>
            )}
            <Textarea value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note (optional)" rows={2} className="text-xs" maxLength={4000} />
            {outcome === 'FIXED' && (
                <label className="flex items-start gap-2 text-xs text-slate-300 cursor-pointer">
                    <Checkbox checked={markFixed} onCheckedChange={(c) => setMarkFixed(!!c)} className="mt-0.5" />
                    <span>
                        Also mark {previousRef || 'the earlier finding'} fixed{previousEngagement ? ` in ${previousEngagement}` : ''}
                        <span className="block text-[11px] text-muted-foreground">Changes its status there; needs edit rights on that engagement.</span>
                    </span>
                </label>
            )}
            <div className="flex justify-end gap-2">
                <Button size="sm" variant="ghost" className="h-7 text-xs" onClick={onDone}>Cancel</Button>
                <Button size="sm" className="h-7 text-xs" onClick={submit} disabled={record.isPending || (links && !target)}>
                    {record.isPending && <Spinner size="sm" className="mr-1" />}
                    Record {REVIEW_OUTCOMES.find((o) => o.value === outcome)?.label.toLowerCase()}
                </Button>
            </div>
        </div>
    );
}
