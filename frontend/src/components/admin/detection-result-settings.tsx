'use client';

/**
 * Admin → Policies → Detection results (docs/configurable-statuses.md §3).
 *
 * Whether the blue team caught a test case, separate from whether the attack
 * worked. Each result has an immutable key and an editable label, colour,
 * order and outcome (what it counts as in stats and reports). "Not assessed"
 * is where every test case starts: it can be renamed but not deleted.
 */

import { useState } from 'react';
import { ArrowDown, ArrowUp, Plus, ScanEye, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import {
    Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Spinner } from '@/components/ui/spinner';
import { ReadOnlyNotice } from '@/components/admin/read-only-notice';
import { getErrorMessage } from '@/lib/api';
import { DETECTION_OUTCOME_LABELS } from '@/lib/detection-result';
import { useGlobalPermission } from '@/lib/hooks/use-permissions';
import {
    useCreateDetectionResult, useDeleteDetectionResult, useDetectionResultCatalog, useReorderDetectionResults,
    useUpdateDetectionResult,
    type DetectionOutcome, type DetectionResultDef, type DetectionResultInput,
} from '@/lib/hooks/use-detection-results';
import { submitOnEnter } from '@/lib/submit-on-enter';
import { pluralize } from '@/lib/utils';
import { QueryError } from '@/components/ui/query-error';

const ASSESSED_OUTCOMES: DetectionOutcome[] = ['detected', 'partial', 'missed'];

function LabelInput({ result, disabled, onSave }: {
    result: DetectionResultDef;
    disabled: boolean;
    onSave: (label: string) => void;
}) {
    const [value, setValue] = useState(result.label);
    const [prev, setPrev] = useState(result.label);
    if (result.label !== prev) { setPrev(result.label); setValue(result.label); }
    const commit = () => {
        const v = value.trim();
        if (!v) setValue(result.label);
        else if (v !== result.label) onSave(v);
    };
    return (
        <Input
            value={value}
            disabled={disabled}
            aria-label={`Label of ${result.key}`}
            maxLength={100}
            onChange={e => setValue(e.target.value)}
            onBlur={commit}
            onKeyDown={e => { if (e.key === 'Enter') (e.target as HTMLInputElement).blur(); }}
            className="h-8 text-sm"
        />
    );
}

export function DetectionResultSettings() {
    const { data, isLoading, isError, error, refetch } = useDetectionResultCatalog();
    const canManage = useGlobalPermission('manage_site_settings');
    const create = useCreateDetectionResult();
    const update = useUpdateDetectionResult();
    const reorder = useReorderDetectionResults();
    const remove = useDeleteDetectionResult();

    const [newLabel, setNewLabel] = useState('');
    const [newColor, setNewColor] = useState('#64748b');
    const [newOutcome, setNewOutcome] = useState<DetectionOutcome>('partial');
    const [deleting, setDeleting] = useState<DetectionResultDef | null>(null);
    const [moveTo, setMoveTo] = useState('');

    const results = data?.results ?? [];
    const describe = (o: DetectionOutcome) => data?.outcomes.find(x => x.outcome === o)?.description;
    const busy = create.isPending || update.isPending || reorder.isPending || remove.isPending;

    const save = async (key: string, body: DetectionResultInput, ok?: string) => {
        try {
            await update.mutateAsync({ ...body, key });
            if (ok) toast.success(ok);
        } catch (e) {
            toast.error(getErrorMessage(e, 'Failed to update the result'));
        }
    };

    const move = async (index: number, delta: -1 | 1) => {
        const keys = results.map(r => r.key);
        const j = index + delta;
        if (j < 0 || j >= keys.length) return;
        [keys[index], keys[j]] = [keys[j], keys[index]];
        try { await reorder.mutateAsync(keys); } catch (e) { toast.error(getErrorMessage(e, 'Failed to reorder')); }
    };

    const add = async () => {
        if (!newLabel.trim()) return;
        try {
            await create.mutateAsync({ label: newLabel.trim(), color: newColor, outcome: newOutcome });
            setNewLabel('');
            toast.success('Result added');
        } catch (e) {
            toast.error(getErrorMessage(e, 'Failed to add the result'));
        }
    };

    const confirmDelete = async () => {
        if (!deleting) return;
        try {
            await remove.mutateAsync({ key: deleting.key, moveTo: moveTo || undefined });
            toast.success(`Deleted ${deleting.label}`);
            setDeleting(null);
        } catch (e) {
            toast.error(getErrorMessage(e, 'Failed to delete the result'));
        }
    };

    return (
        <Card className="border-slate-800 bg-slate-900/50">
            <CardHeader className="pb-3">
                <CardTitle className="text-base flex items-center gap-2">
                    <ScanEye className="h-4 w-4 text-sky-400" />
                    Detection results
                </CardTitle>
                <CardDescription>
                    What operators record about whether the blue team caught a test case, separate from whether the
                    attack worked. A result&apos;s <em>outcome</em> is what it counts as in detection stats and reports;
                    its key never changes, so renaming one never touches test cases or automation rules.
                </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
                {!canManage && <ReadOnlyNotice permission="manage_site_settings" />}
                {isError ? (
                    <QueryError title="Couldn't load the detection results" error={error} onRetry={() => { void refetch(); }} />
                ) : isLoading ? <Spinner /> : (
                    <div className="rounded-lg border border-slate-800 divide-y divide-slate-800">
                        {results.map((r, i) => (
                            <div key={r.key} className="grid grid-cols-[auto_auto_minmax(8rem,1fr)_11rem_auto] items-center gap-2 p-2">
                                <div className="flex flex-col">
                                    <Button variant="ghost" size="icon" className="h-5 w-5" aria-label={`Move ${r.label} up`}
                                        disabled={!canManage || busy || i === 0} onClick={() => move(i, -1)}>
                                        <ArrowUp className="h-3 w-3" />
                                    </Button>
                                    <Button variant="ghost" size="icon" className="h-5 w-5" aria-label={`Move ${r.label} down`}
                                        disabled={!canManage || busy || i === results.length - 1} onClick={() => move(i, 1)}>
                                        <ArrowDown className="h-3 w-3" />
                                    </Button>
                                </div>
                                <label className="relative cursor-pointer" title="Colour">
                                    <span className="block h-8 w-8 rounded-md border border-slate-700" style={{ backgroundColor: r.color }} />
                                    <input
                                        type="color"
                                        aria-label={`Colour of ${r.label}`}
                                        value={r.color}
                                        disabled={!canManage}
                                        onChange={e => save(r.key, { color: e.target.value })}
                                        className="absolute inset-0 opacity-0 cursor-pointer disabled:cursor-default"
                                    />
                                </label>
                                <div className="space-y-0.5">
                                    <LabelInput result={r} disabled={!canManage} onSave={label => save(r.key, { label }, 'Result renamed')} />
                                    <p className="font-mono text-[10px] text-muted-foreground px-1">
                                        {r.key}{r.usage != null && ` · ${r.usage} test ${pluralize(r.usage, 'case')}`}
                                    </p>
                                </div>
                                {r.is_default ? (
                                    <span className="px-2 text-xs text-muted-foreground" title={describe('not_assessed')}>
                                        Default · not assessed
                                    </span>
                                ) : (
                                    <Select value={r.outcome} disabled={!canManage}
                                        onValueChange={v => save(r.key, { outcome: v as DetectionOutcome })}>
                                        <SelectTrigger className="h-8 text-xs" aria-label={`Outcome of ${r.label}`}>
                                            <SelectValue />
                                        </SelectTrigger>
                                        <SelectContent>
                                            {ASSESSED_OUTCOMES.map(o => (
                                                <SelectItem key={o} value={o} className="text-xs">Counts as: {DETECTION_OUTCOME_LABELS[o]}</SelectItem>
                                            ))}
                                        </SelectContent>
                                    </Select>
                                )}
                                <Button
                                    variant="ghost" size="icon" className="h-8 w-8 text-muted-foreground hover:text-red-400"
                                    aria-label={`Delete ${r.label}`}
                                    title={r.is_default ? 'Every test case starts here: it can be renamed but not deleted' : 'Delete'}
                                    disabled={!canManage || busy || !!r.is_default}
                                    onClick={() => { setDeleting(r); setMoveTo(''); }}
                                >
                                    <Trash2 className="h-4 w-4" />
                                </Button>
                            </div>
                        ))}
                    </div>
                )}

                {canManage && (
                    <div className="flex items-end gap-2" onKeyDown={submitOnEnter(add, busy || !newLabel.trim())}>
                        <div className="flex-1 space-y-1">
                            <Label htmlFor="dr-new" className="text-xs text-muted-foreground">New result</Label>
                            <Input id="dr-new" value={newLabel} maxLength={100} placeholder="e.g. Alerted, no response"
                                onChange={e => setNewLabel(e.target.value)} className="h-9" />
                        </div>
                        <Select value={newOutcome} onValueChange={v => setNewOutcome(v as DetectionOutcome)}>
                            <SelectTrigger className="h-9 w-40 text-xs" aria-label="New result outcome"><SelectValue /></SelectTrigger>
                            <SelectContent>
                                {ASSESSED_OUTCOMES.map(o => (
                                    <SelectItem key={o} value={o} className="text-xs">Counts as: {DETECTION_OUTCOME_LABELS[o]}</SelectItem>
                                ))}
                            </SelectContent>
                        </Select>
                        <input type="color" aria-label="New result colour" value={newColor}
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
                                ? `${deleting.usage} test case${deleting.usage === 1 ? ' has' : 's have'} this result. Choose where to move ${deleting.usage === 1 ? 'it' : 'them'}. Version history keeps the old result.`
                                : 'No test cases use this result. Version history keeps the old result.'}
                        </DialogDescription>
                    </DialogHeader>
                    {!!deleting?.usage && (
                        <div className="space-y-1">
                            <Label className="text-xs text-muted-foreground">Move test cases to</Label>
                            <Select value={moveTo} onValueChange={setMoveTo}>
                                <SelectTrigger aria-label="Move test cases to"><SelectValue placeholder="Choose a result" /></SelectTrigger>
                                <SelectContent>
                                    {results.filter(t => t.key !== deleting.key).map(t => <SelectItem key={t.key} value={t.key}>{t.label}</SelectItem>)}
                                </SelectContent>
                            </Select>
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
