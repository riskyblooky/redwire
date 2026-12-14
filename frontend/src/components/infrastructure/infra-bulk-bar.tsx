'use client';

/**
 * infra-bulk-bar.tsx — bulk actions on the selected servers or domains:
 * set status, burn (with an optional reason) and end their current
 * assignments (POST /infra/bulk; infra_edit). Assignments on engagements the
 * user can't view are left alone and reported back.
 */

import { useState } from 'react';
import { toast } from 'sonner';
import { CalendarCheck, Flame, X } from 'lucide-react';
import { apiErrorMessage } from '@/lib/api';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Spinner } from '@/components/ui/spinner';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { useConfirmDialog } from '@/components/ui/confirm-dialog';
import { useBulkInfraAction, type InfraBulkKind, type InfraBulkResult } from '@/lib/hooks/use-infra';
import { pluralize } from '@/lib/utils';

const BULK_MAX = 200;

function report(r: InfraBulkResult, noun: string) {
    const parts = [`${r.updated} ${pluralize(r.updated, noun)} updated`];
    if (r.ended_assignments) parts.push(`${r.ended_assignments} ${pluralize(r.ended_assignments, 'assignment')} ended`);
    if (r.unchanged) parts.push(`${r.unchanged} unchanged`);
    if (r.skipped.length) {
        toast.warning(parts.join(' · '), {
            description: r.skipped.map(s => `${s.name}: ${s.reason}`).join('\n'),
        });
    } else {
        toast.success(parts.join(' · '));
    }
}

export function InfraBulkBar({ kind, selected, statuses, onClear }: {
    kind: InfraBulkKind;
    selected: string[];
    statuses: { value: string; label: string }[];
    onClear: () => void;
}) {
    const bulk = useBulkInfraAction();
    const { confirm, ConfirmDialog } = useConfirmDialog();
    const [burnOpen, setBurnOpen] = useState(false);
    const [reason, setReason] = useState('');
    const noun = kind === 'server' ? 'server' : 'domain';
    const count = selected.length;
    if (count === 0) return null;
    const tooMany = count > BULK_MAX;

    const run = async (body: Parameters<typeof bulk.mutateAsync>[0]) => {
        try {
            report(await bulk.mutateAsync(body), noun);
            onClear();
        } catch (err) {
            toast.error(apiErrorMessage(err, 'Bulk action failed'));
        }
    };

    const setStatus = async (status: string) => {
        const label = statuses.find(s => s.value === status)?.label ?? status;
        if (!await confirm({
            title: `Set status to ${label}`,
            description: `Set ${count} ${pluralize(count, noun)} to ${label}?`,
            confirmLabel: 'Set status',
        })) return;
        await run({ kind, action: 'set_status', ids: selected, status });
    };

    const endAssignments = async () => {
        if (!await confirm({
            title: 'End assignments',
            description: `End the current engagement assignments of ${count} ${pluralize(count, noun)} today? `
                + 'Assignments on engagements you can\'t view are left alone.',
            confirmLabel: 'End assignments',
        })) return;
        await run({ kind, action: 'end_assignments', ids: selected });
    };

    return (
        <div className="sticky top-2 z-10 flex items-center gap-2 flex-wrap rounded-lg border border-primary/30 bg-slate-900/95 px-3 py-2 shadow-lg">
            <span className="text-sm text-white font-medium">{count} selected</span>
            {tooMany && <span className="text-xs text-amber-400">At most {BULK_MAX} at a time</span>}
            <div className="flex items-center gap-2 ml-auto flex-wrap">
                <Select value="" onValueChange={setStatus} disabled={bulk.isPending || tooMany}>
                    <SelectTrigger className="h-8 w-36 text-xs bg-slate-900 border-slate-700 text-white" aria-label="Set status">
                        <SelectValue placeholder="Set status…" />
                    </SelectTrigger>
                    <SelectContent>
                        {statuses.map(s => <SelectItem key={s.value} value={s.value}>{s.label}</SelectItem>)}
                    </SelectContent>
                </Select>
                <Button size="sm" variant="outline" className="h-8 gap-1 text-xs border-red-500/40 text-red-400 hover:bg-red-500/10"
                    disabled={bulk.isPending || tooMany} onClick={() => { setReason(''); setBurnOpen(true); }}>
                    <Flame className="h-3.5 w-3.5" /> Burn
                </Button>
                <Button size="sm" variant="outline" className="h-8 gap-1 text-xs border-slate-700 text-slate-300"
                    disabled={bulk.isPending || tooMany} onClick={endAssignments}>
                    <CalendarCheck className="h-3.5 w-3.5" /> End assignments
                </Button>
                {bulk.isPending && <Spinner size="sm" />}
                <Button size="sm" variant="ghost" className="h-8 gap-1 text-xs text-slate-400" onClick={onClear}>
                    <X className="h-3.5 w-3.5" /> Clear
                </Button>
            </div>

            <Dialog open={burnOpen} onOpenChange={setBurnOpen}>
                <DialogContent className="bg-slate-900 border-slate-700 text-white sm:max-w-md">
                    <DialogHeader>
                        <DialogTitle className="flex items-center gap-2"><Flame className="h-5 w-5 text-red-400" /> Mark burned</DialogTitle>
                        <DialogDescription>
                            Mark {count} {pluralize(count, noun)} burned as of today (an earlier burned date is kept).
                        </DialogDescription>
                    </DialogHeader>
                    <form className="space-y-4" onSubmit={async e => {
                        e.preventDefault();
                        setBurnOpen(false);
                        await run({ kind, action: 'burn', ids: selected, burned_reason: reason.trim() || undefined });
                    }}>
                        <div className="space-y-2">
                            <Label className="text-slate-300 text-sm">Reason</Label>
                            <Input value={reason} onChange={e => setReason(e.target.value)} autoFocus
                                className="bg-slate-800/50 border-slate-700 text-white" placeholder="Blocklisted, flagged by the blue team…" />
                        </div>
                        <div className="flex justify-end gap-2">
                            <Button type="button" variant="outline" className="border-slate-700 text-slate-300" onClick={() => setBurnOpen(false)}>Cancel</Button>
                            <Button type="submit" className="bg-red-600 hover:bg-red-500 text-white">Mark burned</Button>
                        </div>
                    </form>
                </DialogContent>
            </Dialog>
            <ConfirmDialog />
        </div>
    );
}
