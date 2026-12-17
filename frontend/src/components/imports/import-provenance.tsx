'use client';

/**
 * "View what this created" and "Undo import" for one scanner import: on a
 * scan-history row and on the wizard's results step.
 *
 * The record list comes from GET /imports/scans/{id}/records, which also
 * says for each record whether an undo would remove it now and, if not,
 * why. The undo (POST .../undo) removes what nobody touched since and
 * answers with what it removed and what it kept.
 */

import { useState } from 'react';
import Link from 'next/link';
import { Bug, ChevronDown, Layers, List, Server, Undo2 } from 'lucide-react';
import { toast } from 'sonner';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Spinner } from '@/components/ui/spinner';
import { useConfirmDialog } from '@/components/ui/confirm-dialog';
import { apiErrorMessage } from '@/lib/api';
import { formatDateTime } from '@/lib/dates';
import { listFilterHref } from '@/lib/list-filters';
import { SEVERITY_BADGE } from '@/lib/severity';
import { cn, parseUTCDate, pluralize } from '@/lib/utils';
import { usePermission } from '@/lib/hooks/use-permissions';
import {
    useImportRecords, useUndoImport, type ImportRecord, type ImportUndoResponse,
} from '@/lib/hooks/use-imports';

const SHOWN = 200;

function recordHref(r: ImportRecord): string {
    if (r.kind === 'finding') return `/findings/${r.id}`;
    return `/assets/${r.kind === 'port' ? r.asset_id : r.id}`;
}

function RecordRow({ r, outcome, undone }: { r: ImportRecord; outcome?: 'removed' | 'kept'; undone?: boolean }) {
    const kept = outcome ? outcome === 'kept' : !r.removable;
    const gone = outcome === 'removed';
    return (
        <li className="flex items-center gap-2 py-1 text-xs">
            {r.kind === 'finding' && r.severity && (
                <Badge className={cn('h-4 border px-1 text-[9px] font-bold uppercase', SEVERITY_BADGE[r.severity] || SEVERITY_BADGE.INFO)}>
                    {r.severity.slice(0, 1)}
                </Badge>
            )}
            {gone ? (
                <span className="min-w-0 truncate text-muted-foreground line-through">{r.kind === 'port' ? `${r.asset_label} ${r.label}` : r.label}</span>
            ) : (
                <Link href={recordHref(r)} className="min-w-0 truncate text-foreground hover:underline">
                    {r.kind === 'port' ? <><span className="font-mono">{r.label}</span> <span className="text-muted-foreground">on {r.asset_label}</span></> : r.label}
                </Link>
            )}
            <span className={cn('ml-auto shrink-0 text-[11px]', kept ? 'text-amber-400' : 'text-muted-foreground')}>
                {kept ? `Kept: ${r.reason || 'changed since the import'}` : gone ? 'Removed' : undone ? '' : 'Undo removes'}
            </span>
        </li>
    );
}

function RecordGroup({ title, icon: Icon, records, outcome, undone }: {
    title: string; icon: typeof Bug; records: ImportRecord[]; outcome?: 'removed' | 'kept'; undone?: boolean;
}) {
    if (records.length === 0) return null;
    return (
        <div>
            <div className="mb-0.5 flex items-center gap-1.5 text-[10px] font-bold uppercase tracking-widest text-muted-foreground">
                <Icon className="h-3 w-3" /> {title} ({records.length})
            </div>
            <ul className="divide-y divide-border/50">
                {records.slice(0, SHOWN).map((r) => <RecordRow key={`${r.kind}-${r.id}`} r={r} outcome={outcome} undone={undone} />)}
            </ul>
            {records.length > SHOWN && (
                <p className="pt-1 text-[11px] text-muted-foreground">and {records.length - SHOWN} more</p>
            )}
        </div>
    );
}

function Groups({ records, outcome, undone }: { records: ImportRecord[]; outcome?: 'removed' | 'kept'; undone?: boolean }) {
    const of = (k: ImportRecord['kind']) => records.filter((r) => r.kind === k);
    return (
        <div className="space-y-3">
            <RecordGroup title="Findings" icon={Bug} records={of('finding')} outcome={outcome} undone={undone} />
            <RecordGroup title="Assets" icon={Server} records={of('asset')} outcome={outcome} undone={undone} />
            <RecordGroup title="Ports" icon={Layers} records={of('port')} outcome={outcome} undone={undone} />
        </div>
    );
}

export function ImportProvenance({ scanImportId, engagementId, undoneAt, defaultOpen = false }: {
    scanImportId: string;
    engagementId: string;
    undoneAt?: string | null;
    defaultOpen?: boolean;
}) {
    const [open, setOpen] = useState(defaultOpen);
    const [outcome, setOutcome] = useState<ImportUndoResponse | null>(null);
    const records = useImportRecords(scanImportId, open && !outcome);
    const undo = useUndoImport();
    const { confirm, ConfirmDialog } = useConfirmDialog();
    // The API checks each record against its own delete permission; the
    // button shows for anyone holding one of them.
    const perms = [
        usePermission(engagementId, 'finding_delete'), usePermission(engagementId, 'finding_delete_any'),
        usePermission(engagementId, 'asset_delete'), usePermission(engagementId, 'asset_delete_any'),
        usePermission(engagementId, 'asset_edit'), usePermission(engagementId, 'asset_edit_any'),
    ];
    const canUndo = perms.some(Boolean);
    const undone = !!(undoneAt || outcome);

    const list = records.data?.records ?? [];
    const removable = list.filter((r) => r.removable).length;

    const handleUndo = async () => {
        const counts = records.data
            ? ` ${removable} of ${list.length} remaining ${pluralize(list.length, 'record')} will be removed; the rest are kept.`
            : '';
        const ok = await confirm({
            title: 'Undo this import?',
            description: 'Removes the assets, ports and findings this import created that nobody has edited or linked to anything since. '
                + 'Edited or linked records are kept, and assets that existed before the import are never deleted.' + counts
                + ' This cannot be reversed; re-import the file to get them back.',
            confirmLabel: 'Undo import',
        });
        if (ok !== true) return;
        try {
            const res = await undo.mutateAsync({ scanImportId, engagementId });
            setOutcome(res);
            setOpen(true);
            if (res.already_undone || (res.removed.length === 0 && res.kept.length === 0)) toast.info(res.message);
            else toast.success('Import undone', { description: res.message });
        } catch (err) {
            toast.error('Undo failed', { description: apiErrorMessage(err, 'Unknown error') });
        }
    };

    return (
        <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-2">
                <Button type="button" variant="outline" size="sm" className="h-7 text-xs" onClick={() => setOpen((o) => !o)}
                    aria-expanded={open}>
                    <ChevronDown className={cn('mr-1 h-3.5 w-3.5 transition-transform', open && 'rotate-180')} />
                    View what this created
                </Button>
                <Link href={listFilterHref('findings', { import_id: scanImportId, engagement_id: [engagementId] })}
                    className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground hover:underline">
                    <List className="h-3 w-3" /> Findings list
                </Link>
                <Link href={listFilterHref('assets', { import_id: scanImportId, engagement_id: [engagementId] })}
                    className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground hover:underline">
                    <List className="h-3 w-3" /> Assets list
                </Link>
                <span className="ml-auto" />
                {undone ? (
                    <Badge variant="secondary" className="text-[10px]">
                        Undone{undoneAt ? ` ${formatDateTime(parseUTCDate(undoneAt))}` : ''}
                    </Badge>
                ) : canUndo && (
                    <Button type="button" variant="outline" size="sm" disabled={undo.isPending}
                        className="h-7 border-red-500/30 text-xs text-red-400 hover:bg-red-500/10"
                        onClick={handleUndo}>
                        {undo.isPending ? <Spinner className="mr-1" /> : <Undo2 className="mr-1 h-3.5 w-3.5" />}
                        Undo import
                    </Button>
                )}
            </div>

            {open && (
                <div className="rounded-lg border border-border bg-card/40 p-3">
                    {outcome ? (
                        <div className="space-y-3">
                            <p className="text-xs text-foreground">{outcome.message}</p>
                            {outcome.removed.length > 0 && (
                                <details>
                                    <summary className="cursor-pointer text-xs text-muted-foreground">Removed ({outcome.removed.length})</summary>
                                    <div className="pt-2"><Groups records={outcome.removed} outcome="removed" /></div>
                                </details>
                            )}
                            {outcome.kept.length > 0 && (
                                <div>
                                    <p className="mb-1 text-xs text-amber-400">Kept ({outcome.kept.length}): edited or linked since the import</p>
                                    <Groups records={outcome.kept} outcome="kept" />
                                </div>
                            )}
                        </div>
                    ) : records.isLoading ? (
                        <div className="flex items-center gap-2 text-xs text-muted-foreground"><Spinner /> Loading…</div>
                    ) : records.error ? (
                        <p className="text-xs text-red-400">{apiErrorMessage(records.error, 'Could not load the records')}</p>
                    ) : list.length === 0 ? (
                        <p className="text-xs text-muted-foreground">
                            None of the records this import created remain{undone ? '' : ' (or it ran before imports recorded what they created)'}.
                        </p>
                    ) : (
                        <div className="space-y-2">
                            {!undone && (
                                <p className="text-[11px] text-muted-foreground">
                                    {removable} of {list.length} would be removed by an undo now; the rest are kept, with the reason.
                                </p>
                            )}
                            {undone && (
                                <p className="text-[11px] text-muted-foreground">
                                    This import was undone; these records were kept.
                                </p>
                            )}
                            <Groups records={list} undone={undone} />
                        </div>
                    )}
                </div>
            )}
            <ConfirmDialog />
        </div>
    );
}
