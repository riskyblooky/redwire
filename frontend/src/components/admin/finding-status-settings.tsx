'use client';

/**
 * Admin → Policies → Finding statuses (docs/configurable-statuses.md).
 *
 * Each status has an immutable key and an editable label, colour, order,
 * report group and set of roles. Roles are what the code acts on (peer
 * review, evidence lock, two-person rule, what counts as resolved / fixed);
 * the backend refuses any change that would leave a required role unbound,
 * and a status holding a security role can't be deleted.
 */

import { useState } from 'react';
import { ArrowDown, ArrowUp, ListChecks, Plus, Shield, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Checkbox } from '@/components/ui/checkbox';
import {
    Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Spinner } from '@/components/ui/spinner';
import { ReadOnlyNotice } from '@/components/admin/read-only-notice';
import { getErrorMessage } from '@/lib/api';
import { findingStatusIcon } from '@/lib/finding-status';
import { useGlobalPermission } from '@/lib/hooks/use-permissions';
import {
    useCreateFindingStatus, useDeleteFindingStatus, useFindingStatusCatalog, useReorderFindingStatuses,
    useUpdateFindingStatus,
    type FindingReportGroup, type FindingStatusDef, type FindingStatusInput, type FindingStatusRole, type FindingStatusRoleInfo,
} from '@/lib/hooks/use-finding-statuses';
import { submitOnEnter } from '@/lib/submit-on-enter';
import { typeBadgeStyle } from '@/lib/type-style';
import { pluralize } from '@/lib/utils';
import { QueryError } from '@/components/ui/query-error';

const ROLE_LABEL: Record<FindingStatusRole, string> = {
    initial: 'Initial',
    outstanding: 'Outstanding',
    needs_peer_review: 'Needs peer review',
    no_self_attest: 'No self-attest',
    evidence_locked: 'Evidence locked',
    resolved: 'Resolved',
    fixed: 'Fixed',
    remediation_target: 'Remediation target',
    excluded: 'Excluded',
    notify_reviewers: 'Notify reviewers',
};

const GROUP_LABEL: Record<FindingReportGroup, string> = {
    open: 'Open', progress: 'In progress', remediated: 'Remediated', accepted: 'Risk accepted',
};

function RolePicker({ status, roles, disabled, onChange }: {
    status: FindingStatusDef;
    roles: FindingStatusRoleInfo[];
    disabled: boolean;
    onChange: (roles: FindingStatusRole[]) => void;
}) {
    const toggle = (role: FindingStatusRole) => onChange(
        status.roles.includes(role) ? status.roles.filter(r => r !== role) : [...status.roles, role]);
    return (
        <Popover>
            <PopoverTrigger asChild>
                <button
                    type="button"
                    disabled={disabled}
                    aria-label={`Roles of ${status.label}`}
                    className="flex flex-wrap gap-1 text-left min-h-7 rounded-md px-1 py-0.5 hover:bg-accent disabled:cursor-default disabled:hover:bg-transparent"
                >
                    {status.roles.length === 0 && <span className="text-xs text-muted-foreground italic">No roles</span>}
                    {status.roles.map(r => {
                        const info = roles.find(x => x.role === r);
                        return (
                            <Badge key={r} variant="outline" className="text-[10px] gap-1 border-slate-700 text-slate-300">
                                {info?.security && <Shield className="h-2.5 w-2.5 text-amber-400" />}
                                {ROLE_LABEL[r] ?? r}
                            </Badge>
                        );
                    })}
                </button>
            </PopoverTrigger>
            <PopoverContent className="w-80 p-2" align="start">
                <div className="space-y-1">
                    {roles.map(info => (
                        <label key={info.role} className="flex items-start gap-2 rounded-md p-1.5 hover:bg-accent cursor-pointer">
                            <Checkbox
                                checked={status.roles.includes(info.role)}
                                onCheckedChange={() => toggle(info.role)}
                                className="mt-0.5"
                            />
                            <span className="space-y-0.5">
                                <span className="flex items-center gap-1 text-xs font-medium text-slate-200">
                                    {info.security && <Shield className="h-3 w-3 text-amber-400" />}
                                    {ROLE_LABEL[info.role] ?? info.role}
                                </span>
                                <span className="block text-[11px] text-muted-foreground">{info.description}</span>
                            </span>
                        </label>
                    ))}
                </div>
                <p className="mt-2 border-t border-slate-800 pt-2 text-[11px] text-muted-foreground">
                    Giving this status a one-status role moves it here from the status that has it.
                </p>
            </PopoverContent>
        </Popover>
    );
}

function LabelInput({ status, disabled, onSave }: {
    status: FindingStatusDef;
    disabled: boolean;
    onSave: (label: string) => void;
}) {
    const [value, setValue] = useState(status.label);
    const [prev, setPrev] = useState(status.label);
    if (status.label !== prev) { setPrev(status.label); setValue(status.label); }
    const commit = () => {
        const v = value.trim();
        if (!v) setValue(status.label);
        else if (v !== status.label) onSave(v);
    };
    return (
        <Input
            value={value}
            disabled={disabled}
            aria-label={`Label of ${status.key}`}
            maxLength={100}
            onChange={e => setValue(e.target.value)}
            onBlur={commit}
            onKeyDown={e => { if (e.key === 'Enter') (e.target as HTMLInputElement).blur(); }}
            className="h-8 text-sm"
        />
    );
}

export function FindingStatusSettings() {
    const { data, isLoading, isError, error, refetch } = useFindingStatusCatalog();
    const canManage = useGlobalPermission('manage_site_settings');
    const create = useCreateFindingStatus();
    const update = useUpdateFindingStatus();
    const reorder = useReorderFindingStatuses();
    const remove = useDeleteFindingStatus();

    const [newLabel, setNewLabel] = useState('');
    const [newColor, setNewColor] = useState('#64748b');
    const [deleting, setDeleting] = useState<FindingStatusDef | null>(null);
    const [moveTo, setMoveTo] = useState('');

    const statuses = data?.statuses ?? [];
    const roles = data?.roles ?? [];
    const busy = create.isPending || update.isPending || reorder.isPending || remove.isPending;

    const save = async (key: string, body: FindingStatusInput, ok?: string) => {
        try {
            await update.mutateAsync({ ...body, key });
            if (ok) toast.success(ok);
        } catch (e) {
            toast.error(getErrorMessage(e, 'Failed to update the status'));
        }
    };

    const move = async (index: number, delta: -1 | 1) => {
        const keys = statuses.map(s => s.key);
        const j = index + delta;
        if (j < 0 || j >= keys.length) return;
        [keys[index], keys[j]] = [keys[j], keys[index]];
        try { await reorder.mutateAsync(keys); } catch (e) { toast.error(getErrorMessage(e, 'Failed to reorder')); }
    };

    const add = async () => {
        if (!newLabel.trim()) return;
        try {
            await create.mutateAsync({ label: newLabel.trim(), color: newColor });
            setNewLabel('');
            toast.success('Status added');
        } catch (e) {
            toast.error(getErrorMessage(e, 'Failed to add the status'));
        }
    };

    const confirmDelete = async () => {
        if (!deleting) return;
        try {
            await remove.mutateAsync({ key: deleting.key, moveTo: moveTo || undefined });
            toast.success(`Deleted ${deleting.label}`);
            setDeleting(null);
        } catch (e) {
            toast.error(getErrorMessage(e, 'Failed to delete the status'));
        }
    };

    const securityRoles = (s: FindingStatusDef) => s.roles.filter(r => roles.find(x => x.role === r)?.security);
    const moveTargets = statuses.filter(s => deleting && s.key !== deleting.key && !s.roles.includes('needs_peer_review'));

    return (
        <Card className="border-slate-800 bg-slate-900/50">
            <CardHeader className="pb-3">
                <CardTitle className="text-base flex items-center gap-2">
                    <ListChecks className="h-4 w-4 text-sky-400" />
                    Finding statuses
                </CardTitle>
                <CardDescription>
                    Rename, recolour, reorder and add finding statuses. A status&apos;s key never changes, so
                    renaming one never touches findings, automation rules or dashboards. What a status
                    <em> does</em> comes from its roles: <Shield className="inline h-3 w-3 text-amber-400" /> roles
                    enforce security controls and always stay on at least one status.
                </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
                {!canManage && <ReadOnlyNotice permission="manage_site_settings" />}
                {isError ? (
                    <QueryError title="Couldn't load the finding statuses" error={error} onRetry={() => { void refetch(); }} />
                ) : isLoading ? <Spinner /> : (
                    <div className="rounded-lg border border-slate-800 divide-y divide-slate-800">
                        {statuses.map((s, i) => {
                            const Icon = findingStatusIcon(s.roles);
                            const locked = securityRoles(s);
                            return (
                                <div key={s.key} className="grid grid-cols-[auto_auto_minmax(8rem,14rem)_1fr_11rem_auto] items-center gap-2 p-2">
                                    <div className="flex flex-col">
                                        <Button variant="ghost" size="icon" className="h-5 w-5" aria-label={`Move ${s.label} up`}
                                            disabled={!canManage || busy || i === 0} onClick={() => move(i, -1)}>
                                            <ArrowUp className="h-3 w-3" />
                                        </Button>
                                        <Button variant="ghost" size="icon" className="h-5 w-5" aria-label={`Move ${s.label} down`}
                                            disabled={!canManage || busy || i === statuses.length - 1} onClick={() => move(i, 1)}>
                                            <ArrowDown className="h-3 w-3" />
                                        </Button>
                                    </div>
                                    <label className="relative cursor-pointer" title="Colour">
                                        <span className="flex h-8 w-8 items-center justify-center rounded-md border" style={typeBadgeStyle(s.color)}>
                                            <Icon className="h-4 w-4" />
                                        </span>
                                        <input
                                            type="color"
                                            aria-label={`Colour of ${s.label}`}
                                            value={s.color}
                                            disabled={!canManage}
                                            onChange={e => save(s.key, { color: e.target.value })}
                                            className="absolute inset-0 opacity-0 cursor-pointer disabled:cursor-default"
                                        />
                                    </label>
                                    <div className="space-y-0.5">
                                        <LabelInput status={s} disabled={!canManage} onSave={label => save(s.key, { label }, 'Status renamed')} />
                                        <p className="font-mono text-[10px] text-muted-foreground px-1">
                                            {s.key}{s.usage != null && ` · ${s.usage} ${pluralize(s.usage, 'finding')}`}
                                        </p>
                                    </div>
                                    <RolePicker status={s} roles={roles} disabled={!canManage || busy}
                                        onChange={next => save(s.key, { roles: next })} />
                                    <Select value={s.report_group} disabled={!canManage}
                                        onValueChange={v => save(s.key, { report_group: v as FindingReportGroup })}>
                                        <SelectTrigger className="h-8 text-xs" aria-label={`Report group of ${s.label}`}>
                                            <SelectValue />
                                        </SelectTrigger>
                                        <SelectContent>
                                            {(data?.report_groups ?? []).map(g => (
                                                <SelectItem key={g} value={g} className="text-xs">Report: {GROUP_LABEL[g] ?? g}</SelectItem>
                                            ))}
                                        </SelectContent>
                                    </Select>
                                    <Button
                                        variant="ghost" size="icon" className="h-8 w-8 text-muted-foreground hover:text-red-400"
                                        aria-label={`Delete ${s.label}`}
                                        title={locked.length ? `Enforces ${locked.map(r => ROLE_LABEL[r]).join(', ')}: move those roles first` : 'Delete'}
                                        disabled={!canManage || busy || locked.length > 0}
                                        onClick={() => { setDeleting(s); setMoveTo(''); }}
                                    >
                                        <Trash2 className="h-4 w-4" />
                                    </Button>
                                </div>
                            );
                        })}
                    </div>
                )}

                {canManage && (
                    <div className="flex items-end gap-2" onKeyDown={submitOnEnter(add, busy || !newLabel.trim())}>
                        <div className="flex-1 space-y-1">
                            <Label htmlFor="fs-new" className="text-xs text-muted-foreground">New status</Label>
                            <Input id="fs-new" value={newLabel} maxLength={100} placeholder="e.g. Needs Retest"
                                onChange={e => setNewLabel(e.target.value)} className="h-9" />
                        </div>
                        <input type="color" aria-label="New status colour" value={newColor}
                            onChange={e => setNewColor(e.target.value)}
                            className="h-9 w-10 rounded border border-slate-700 bg-transparent cursor-pointer" />
                        <Button onClick={add} disabled={busy || !newLabel.trim()} className="h-9">
                            <Plus className="h-4 w-4 mr-1" /> Add
                        </Button>
                    </div>
                )}
            </CardContent>

            <Dialog open={!!deleting} onOpenChange={o => !o && setDeleting(null)}>
                <DialogContent onKeyDown={submitOnEnter(confirmDelete, remove.isPending || (!!deleting?.usage && !moveTo))}>
                    <DialogHeader>
                        <DialogTitle>Delete {deleting?.label}?</DialogTitle>
                        <DialogDescription>
                            {deleting?.usage
                                ? `${deleting.usage} finding${deleting.usage === 1 ? ' is' : 's are'} in this status. Choose where to move ${deleting.usage === 1 ? 'it' : 'them'}. Version history keeps the old status.`
                                : 'No findings use this status. Version history keeps the old status.'}
                        </DialogDescription>
                    </DialogHeader>
                    {!!deleting?.usage && (
                        <div className="space-y-1">
                            <Label className="text-xs text-muted-foreground">Move findings to</Label>
                            <Select value={moveTo} onValueChange={setMoveTo}>
                                <SelectTrigger aria-label="Move findings to"><SelectValue placeholder="Choose a status" /></SelectTrigger>
                                <SelectContent>
                                    {moveTargets.map(t => <SelectItem key={t.key} value={t.key}>{t.label}</SelectItem>)}
                                </SelectContent>
                            </Select>
                            <p className="text-[11px] text-muted-foreground">Statuses that need peer review aren&apos;t offered: a bulk move would skip the approvals.</p>
                        </div>
                    )}
                    <DialogFooter>
                        <Button variant="ghost" onClick={() => setDeleting(null)}>Cancel</Button>
                        <Button variant="destructive" onClick={confirmDelete}
                            disabled={remove.isPending || (!!deleting?.usage && !moveTo)}>
                            Delete
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>
        </Card>
    );
}
