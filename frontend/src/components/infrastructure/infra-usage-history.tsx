'use client';

/**
 * infra-usage-history.tsx — engagement usage history for infrastructure.
 *
 *  - `InfraUsageHistory`: a server's or domain's assignments (engagement,
 *    client, purpose, dates), with End / Delete per row and an "Assign to
 *    engagement" action for infra_edit holders.
 *  - `AssignInfraDialog`: records an assignment. Given a target it asks for
 *    the engagement; given an engagement it asks for the server or domain.
 *    A burned domain, or one already used against the same client, comes
 *    back as a 409 with warnings: they're shown and "Assign anyway" resends
 *    with confirm.
 */

import { useState } from 'react';
import Link from 'next/link';
import { toast } from 'sonner';
import { AlertTriangle, Briefcase, CalendarCheck, History, Plus, Trash2 } from 'lucide-react';
import { apiErrorMessage } from '@/lib/api';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { Spinner } from '@/components/ui/spinner';
import { QueryError } from '@/components/ui/query-error';
import { CollapsibleSection } from '@/components/ui/collapsible-section';
import { MiniPager, usePagedRows } from '@/components/ui/mini-pager';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { useConfirmDialog } from '@/components/ui/confirm-dialog';
import { useGlobalPermission } from '@/lib/hooks/use-permissions';
import { useConfigurableTypes } from '@/lib/hooks/use-configurable-types';
import { useEngagements } from '@/lib/hooks/use-engagements';
import { useInfraItems } from '@/lib/hooks/use-infra';
import { useInfraDomains } from '@/lib/hooks/use-infra-domains';
import {
    assignmentWarnings, useCreateInfraAssignment, useDeleteInfraAssignment, useEndInfraAssignment, useInfraHistory,
    type InfraAssignment, type InfraAssignmentTarget, type InfraAssignmentWarning,
} from '@/lib/hooks/use-infra-assignments';
import { formatDate } from '@/lib/dates';
import { cn, parseDateOnly } from '@/lib/utils';

/** Today as YYYY-MM-DD in the browser's zone (what a date input holds). */
export function todayISO(): string {
    return new Date().toLocaleDateString('en-CA');
}

export function formatDay(value?: string | null): string {
    return value ? formatDate(parseDateOnly(value)) : '';
}

function dateRange(a: InfraAssignment): string {
    return `${formatDay(a.started_on)} – ${a.ended_on ? formatDay(a.ended_on) : 'ongoing'}`;
}

/** One assignment row: what / where, dates, and End / Delete for editors. */
export function AssignmentRow({ a, show, canEdit }: {
    a: InfraAssignment;
    /** 'engagement' names the engagement (a server's / domain's history);
     *  'target' names the server or domain (an engagement's infrastructure). */
    show: 'engagement' | 'target';
    canEdit: boolean;
}) {
    const endAssignment = useEndInfraAssignment();
    const deleteAssignment = useDeleteInfraAssignment();
    const { confirm, ConfirmDialog } = useConfirmDialog();

    const end = async () => {
        try {
            await endAssignment.mutateAsync({ id: a.id, ended_on: todayISO() });
            toast.success('Assignment ended');
        } catch (err) {
            toast.error(apiErrorMessage(err, 'Failed to end assignment'));
        }
    };
    const remove = async () => {
        const ok = await confirm({
            title: 'Delete assignment',
            description: 'Remove this entry from the usage history? Use End instead to keep the record.',
            confirmLabel: 'Delete', variant: 'destructive',
        });
        if (!ok) return;
        try {
            await deleteAssignment.mutateAsync(a.id);
            toast.success('Assignment deleted');
        } catch (err) {
            toast.error(apiErrorMessage(err, 'Failed to delete assignment'));
        }
    };

    return (
        <div className="flex items-start justify-between gap-3 rounded-lg border border-border bg-secondary/40 p-2.5 text-xs group">
            <div className="min-w-0 space-y-0.5">
                <div className="flex items-center gap-2 flex-wrap">
                    {show === 'engagement' ? (
                        <Link href={`/engagements/${a.engagement_id}`} className="font-semibold text-foreground hover:text-primary truncate">
                            {a.engagement_name || 'Engagement'}
                        </Link>
                    ) : (
                        <span className="font-semibold text-foreground truncate">{a.target_name}</span>
                    )}
                    {a.purpose && (
                        <Badge variant="outline" className="text-[10px] px-1.5 py-0.5 leading-none border-border text-muted-foreground">{a.purpose}</Badge>
                    )}
                    {a.is_active ? (
                        <Badge className="text-[10px] px-1.5 py-0.5 leading-none border-none bg-emerald-500/10 text-emerald-400">Active</Badge>
                    ) : (
                        <Badge className="text-[10px] px-1.5 py-0.5 leading-none border-none bg-slate-500/10 text-slate-400">Ended</Badge>
                    )}
                </div>
                <div className="text-muted-foreground">
                    {dateRange(a)}
                    {show === 'engagement' && a.client_name && <> · {a.client_name}</>}
                    {show === 'target' && a.target_type && <> · {a.target_type}</>}
                </div>
                {a.notes && <p className="text-muted-foreground italic whitespace-pre-wrap">{a.notes}</p>}
            </div>
            {canEdit && (
                <div className="flex items-center gap-1 shrink-0">
                    {!a.ended_on && (
                        <Button size="sm" variant="ghost" className="h-6 px-2 text-[11px] text-muted-foreground hover:text-foreground"
                            disabled={endAssignment.isPending} onClick={end} title="End today">
                            <CalendarCheck className="h-3 w-3 mr-1" /> End
                        </Button>
                    )}
                    <Button size="icon" variant="ghost" aria-label="Delete assignment" title="Delete"
                        className="h-6 w-6 text-muted-foreground hover:text-red-400" onClick={remove}>
                        <Trash2 className="h-3 w-3" />
                    </Button>
                </div>
            )}
            <ConfirmDialog />
        </div>
    );
}

/** A server's or domain's usage history, with the assign action. Starts
 *  collapsed and pages 10 at a time: a long-lived server collects many. */
export function InfraUsageHistory({ target, targetName }: { target: InfraAssignmentTarget; targetName: string }) {
    const historyQuery = useInfraHistory(target);
    const { data: rows = [], isLoading } = historyQuery;
    const canEdit = useGlobalPermission('infra_edit');
    const [assignOpen, setAssignOpen] = useState(false);
    const { rows: pageRows, pager } = usePagedRows(rows, 10);

    return (
        <>
            <CollapsibleSection icon={History} iconColor="text-primary" title="Usage history" defaultOpen={false}
                count={isLoading ? undefined : rows.length}
                right={canEdit && (
                    <Button size="sm" variant="outline" className="h-7 text-xs gap-1" onClick={() => setAssignOpen(true)}>
                        <Plus className="h-3 w-3" /> Assign to engagement
                    </Button>
                )}>
                {isLoading ? (
                    <div className="flex justify-center py-3"><Spinner className="text-primary" /></div>
                ) : historyQuery.isError ? (
                    <QueryError compact title="Couldn't load usage history" error={historyQuery.error} onRetry={() => { void historyQuery.refetch(); }} />
                ) : rows.length === 0 ? (
                    <p className="text-xs text-muted-foreground italic py-3 text-center border border-dashed border-border rounded-lg">
                        Not used by any engagement you can see.
                    </p>
                ) : (
                    <div className="space-y-1.5">
                        {pageRows.map(a => <AssignmentRow key={a.id} a={a} show="engagement" canEdit={canEdit} />)}
                        <MiniPager {...pager} />
                    </div>
                )}
            </CollapsibleSection>
            {assignOpen && (
                <AssignInfraDialog open onOpenChange={setAssignOpen} target={target} targetName={targetName} />
            )}
        </>
    );
}

/** Record an assignment. Pass ``target`` (pick the engagement) or
 *  ``engagementId`` (pick a server or domain). */
export function AssignInfraDialog({ open, onOpenChange, target, targetName, engagementId }: {
    open: boolean;
    onOpenChange: (open: boolean) => void;
    target?: InfraAssignmentTarget;
    targetName?: string;
    engagementId?: string;
}) {
    const create = useCreateInfraAssignment();
    const { data: infraTypes = [] } = useConfigurableTypes('infra');
    const { data: engagements = [] } = useEngagements();
    const pickTarget = !target;
    const { data: serverPage } = useInfraItems({ limit: 200 }, open && pickTarget);
    const { data: domainPage } = useInfraDomains({ limit: 200, sort_by: 'name' }, open && pickTarget);

    const [kind, setKind] = useState<'server' | 'domain'>('server');
    const [targetId, setTargetId] = useState('');
    const [engId, setEngId] = useState(engagementId ?? '');
    const [purpose, setPurpose] = useState('');
    const [startedOn, setStartedOn] = useState(todayISO());
    const [notes, setNotes] = useState('');
    const [warnings, setWarnings] = useState<InfraAssignmentWarning[] | null>(null);

    const chosen: InfraAssignmentTarget | null = target ?? (targetId ? { kind, id: targetId } : null);

    const submit = async (confirmed: boolean) => {
        if (!chosen) { toast.error(`Pick a ${kind}`); return; }
        if (!engId) { toast.error('Pick an engagement'); return; }
        if (!startedOn) { toast.error('Start date is required'); return; }
        try {
            await create.mutateAsync({
                ...(chosen.kind === 'server' ? { infra_item_id: chosen.id } : { domain_id: chosen.id }),
                engagement_id: engId,
                purpose: purpose.trim() || null,
                started_on: startedOn,
                notes: notes.trim() || null,
                confirm: confirmed,
            });
            toast.success('Assigned to engagement');
            onOpenChange(false);
        } catch (err) {
            const w = assignmentWarnings(err);
            if (w) { setWarnings(w); return; }
            toast.error(apiErrorMessage(err, 'Failed to assign'));
        }
    };

    const options = kind === 'server'
        ? (serverPage?.items ?? []).map(s => ({ id: s.id, label: `${s.name} · ${s.infra_type}` }))
        : (domainPage?.items ?? []).map(d => ({ id: d.id, label: `${d.name} · ${d.status}` }));

    return (
        <Dialog open={open} onOpenChange={onOpenChange}>
            <DialogContent className="bg-card border-border text-foreground sm:max-w-md">
                <DialogHeader>
                    <DialogTitle className="flex items-center gap-2">
                        <Briefcase className="h-5 w-5 text-primary" />
                        Assign to engagement
                    </DialogTitle>
                    <DialogDescription>
                        {targetName ? <>Record that an engagement uses <strong>{targetName}</strong>.</>
                            : 'Record which server or domain this engagement uses.'}
                    </DialogDescription>
                </DialogHeader>
                <div className="space-y-3">
                    {pickTarget && (
                        <div className="grid grid-cols-3 gap-2">
                            <div className="space-y-1.5">
                                <Label className="text-xs text-muted-foreground">Kind</Label>
                                <Select value={kind} onValueChange={v => { setKind(v as 'server' | 'domain'); setTargetId(''); setWarnings(null); }}>
                                    <SelectTrigger className="bg-secondary/50 border-border"><SelectValue /></SelectTrigger>
                                    <SelectContent>
                                        <SelectItem value="server">Server</SelectItem>
                                        <SelectItem value="domain">Domain</SelectItem>
                                    </SelectContent>
                                </Select>
                            </div>
                            <div className="space-y-1.5 col-span-2">
                                <Label className="text-xs text-muted-foreground">{kind === 'server' ? 'Server' : 'Domain'} *</Label>
                                <Select value={targetId} onValueChange={v => { setTargetId(v); setWarnings(null); }}>
                                    <SelectTrigger className="bg-secondary/50 border-border">
                                        <SelectValue placeholder={options.length ? `Choose a ${kind}…` : `No ${kind}s yet`} />
                                    </SelectTrigger>
                                    <SelectContent>
                                        {options.map(o => <SelectItem key={o.id} value={o.id}>{o.label}</SelectItem>)}
                                    </SelectContent>
                                </Select>
                            </div>
                        </div>
                    )}
                    {!engagementId && (
                        <div className="space-y-1.5">
                            <Label className="text-xs text-muted-foreground">Engagement *</Label>
                            <Select value={engId} onValueChange={v => { setEngId(v); setWarnings(null); }}>
                                <SelectTrigger className="bg-secondary/50 border-border">
                                    <SelectValue placeholder="Choose an engagement…" />
                                </SelectTrigger>
                                <SelectContent>
                                    {engagements.map(e => (
                                        <SelectItem key={e.id} value={e.id}>
                                            {e.name}{e.client_name ? ` · ${e.client_name}` : ''}
                                        </SelectItem>
                                    ))}
                                </SelectContent>
                            </Select>
                        </div>
                    )}
                    <div className="grid grid-cols-2 gap-2">
                        <div className="space-y-1.5">
                            <Label className="text-xs text-muted-foreground">Purpose</Label>
                            <Input value={purpose} onChange={e => setPurpose(e.target.value)} maxLength={20}
                                list="infra-purpose-options" placeholder="e.g. C2, PHISHING"
                                className="bg-secondary/50 border-border" />
                            <datalist id="infra-purpose-options">
                                {infraTypes.map(t => <option key={t.name} value={t.name} />)}
                            </datalist>
                        </div>
                        <div className="space-y-1.5">
                            <Label className="text-xs text-muted-foreground">Start date *</Label>
                            <Input type="date" value={startedOn} onChange={e => setStartedOn(e.target.value)}
                                className="bg-secondary/50 border-border" />
                        </div>
                    </div>
                    <div className="space-y-1.5">
                        <Label className="text-xs text-muted-foreground">Notes</Label>
                        <Textarea value={notes} onChange={e => setNotes(e.target.value)} className="bg-secondary/50 border-border min-h-[60px]" />
                    </div>

                    {warnings && (
                        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 space-y-1.5" role="alert">
                            {warnings.map(w => (
                                <p key={w.code} className="flex items-start gap-1.5 text-xs text-amber-400">
                                    <AlertTriangle className="h-3.5 w-3.5 shrink-0 mt-0.5" /> {w.msg}
                                </p>
                            ))}
                        </div>
                    )}

                    <div className="flex justify-end gap-2 pt-1">
                        <Button variant="outline" className="border-border" onClick={() => onOpenChange(false)}>Cancel</Button>
                        <Button
                            onClick={() => submit(!!warnings)}
                            disabled={create.isPending}
                            className={cn('text-white', warnings ? 'bg-amber-600 hover:bg-amber-600/90' : 'bg-primary hover:bg-primary/90')}
                        >
                            {create.isPending && <Spinner className="mr-2" />}
                            {warnings ? 'Assign anyway' : 'Assign'}
                        </Button>
                    </div>
                </div>
            </DialogContent>
        </Dialog>
    );
}
