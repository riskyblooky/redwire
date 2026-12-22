'use client';

/**
 * Revision history of a published template (finding / test case template or
 * runbook): the revisions with who and when on the left, a field-level diff
 * between two of them on the right. Opened from the template library and
 * from a finding's "template changed since" banner (with the pair preset).
 */

import { useEffect, useState } from 'react';
import { ArrowRight, History } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Spinner } from '@/components/ui/spinner';
import {
    useTemplateRevisionDiff, useTemplateRevisions, type TemplateHistoryKind, type TemplateRevision,
} from '@/lib/hooks/use-template-history';
import { computeLineDiff } from '@/lib/line-diff';
import { formatDateTime } from '@/lib/dates';
import { SEVERITY_BADGE } from '@/lib/severity';
import { cn, parseUTCDate } from '@/lib/utils';
import { QueryError } from '@/components/ui/query-error';

export const TEMPLATE_FIELD_LABELS: Record<string, string> = {
    title: 'Title',
    name: 'Name',
    category: 'Category',
    runbook_type: 'Runbook type',
    description: 'Description',
    impact: 'Impact',
    mitigations: 'Mitigations',
    fix_verification: 'How to confirm the fix',
    references: 'References',
    steps: 'Steps',
    expected_result: 'Expected result',
    internal_notes: 'Internal notes',
    attack_technique_ids: 'ATT&CK techniques',
    default_severity: 'Default severity',
    default_cvss_score: 'Default score',
    default_cvss_vector: 'Default vector',
    default_score_model: 'Default scoring model',
    default_score_inputs: 'Default score inputs',
    default_tags: 'Default tags',
    items: 'Test cases',
};

const EVENT_LABEL: Record<string, string> = {
    published: 'Published',
    edited: 'Edited',
    baseline: 'Baseline',
};

const SHORT_FIELDS = new Set([
    'title', 'name', 'category', 'runbook_type', 'attack_technique_ids', 'default_severity',
    'default_cvss_score', 'default_cvss_vector', 'default_score_model', 'default_tags',
]);

function show(v: unknown): string {
    if (v === null || v === undefined || v === '') return '';
    if (Array.isArray(v)) return v.join(', ');
    if (typeof v === 'object') return JSON.stringify(v, null, 2);
    return String(v);
}

export function fieldLabel(field: string) {
    return TEMPLATE_FIELD_LABELS[field] ?? field;
}

function FieldChange({ field, before, after }: { field: string; before: unknown; after: unknown }) {
    const label = fieldLabel(field);
    const oldText = show(before);
    const newText = show(after);
    if (SHORT_FIELDS.has(field)) {
        const sev = field === 'default_severity';
        return (
            <div className="space-y-1">
                <h4 className="text-[10px] font-bold text-muted-foreground uppercase tracking-widest">{label}</h4>
                <div className="flex items-center gap-2 text-xs flex-wrap">
                    <Badge variant="outline" className={cn('line-through opacity-70',
                        (sev && SEVERITY_BADGE[oldText]) || 'border-red-500/30 text-red-400 bg-red-500/10')}>
                        {oldText || 'empty'}
                    </Badge>
                    <ArrowRight className="h-3 w-3 text-slate-500 shrink-0" />
                    <Badge variant="outline" className={cn(
                        (sev && SEVERITY_BADGE[newText]) || 'border-green-500/30 text-green-400 bg-green-500/10')}>
                        {newText || 'empty'}
                    </Badge>
                </div>
            </div>
        );
    }
    const lines = computeLineDiff(oldText, newText);
    return (
        <div className="space-y-1">
            <h4 className="text-[10px] font-bold text-muted-foreground uppercase tracking-widest">{label}</h4>
            <div className="bg-slate-950 rounded-lg border border-slate-800 overflow-hidden font-mono text-[11px] max-h-72 overflow-y-auto">
                {lines.map((line, i) => (
                    <div key={i} className={cn(
                        'px-3 py-0.5 leading-relaxed whitespace-pre-wrap break-all',
                        line.type === 'add' && 'bg-green-500/10 text-green-300 border-l-2 border-green-500',
                        line.type === 'remove' && 'bg-red-500/10 text-red-300 border-l-2 border-red-500 line-through opacity-70',
                        line.type === 'same' && 'text-slate-500',
                    )}>
                        <span className="select-none text-slate-600 mr-2 inline-block w-4 text-right">
                            {line.type === 'add' ? '+' : line.type === 'remove' ? '-' : ' '}
                        </span>
                        {line.text || ' '}
                    </div>
                ))}
            </div>
        </div>
    );
}

function who(r: TemplateRevision) {
    return r.created_by_full_name || r.created_by_username || 'Unknown user';
}

export function TemplateHistoryDialog({
    kind, templateId, templateName, open, onOpenChange, initialFrom, initialTo,
}: {
    kind: TemplateHistoryKind;
    templateId: string | null | undefined;
    templateName?: string;
    open: boolean;
    onOpenChange: (open: boolean) => void;
    /** Preset pair (e.g. a finding's revision → the latest). */
    initialFrom?: number | null;
    initialTo?: number | null;
}) {
    const revisions = useTemplateRevisions(kind, templateId, open);
    const items = revisions.data?.items ?? [];
    const latest = items[0]?.revision ?? null;
    const [to, setTo] = useState<number | null>(initialTo ?? null);
    const [from, setFrom] = useState<number | null>(initialFrom ?? null);
    useEffect(() => {
        if (open) {
            setTo(initialTo ?? null);
            setFrom(initialFrom ?? null);
        }
    }, [open, initialFrom, initialTo]);
    const toRev = to ?? latest;
    const fromRev = from ?? (toRev && toRev > 1 ? toRev - 1 : null);
    const diff = useTemplateRevisionDiff(kind, templateId, fromRev, toRev, open && !!toRev && (fromRev ?? 0) < toRev);

    const pick = (r: TemplateRevision) => { setTo(r.revision); setFrom(null); };

    return (
        <Dialog open={open} onOpenChange={onOpenChange}>
            <DialogContent className="max-w-5xl max-h-[85vh] flex flex-col">
                <DialogHeader>
                    <DialogTitle className="flex items-center gap-2">
                        <History className="h-5 w-5 text-primary" /> Revision history
                    </DialogTitle>
                    <DialogDescription>
                        {templateName ? <>&ldquo;{templateName}&rdquo;: </> : null}
                        each published version, and what changed between them.
                    </DialogDescription>
                </DialogHeader>
                {revisions.isError ? (
                    <QueryError title="Couldn't load the version history" error={revisions.error} onRetry={() => { void revisions.refetch(); }} />
                ) : revisions.isLoading ? (
                    <div className="flex justify-center py-12"><Spinner size="lg" className="text-primary" /></div>
                ) : items.length === 0 ? (
                    <p className="text-sm text-muted-foreground py-8 text-center">
                        No published versions yet. A revision is recorded when the template is published and each time a published version is edited.
                    </p>
                ) : (
                    <div className="grid grid-cols-1 md:grid-cols-[16rem_1fr] gap-4 min-h-0 flex-1">
                        <ul className="space-y-1 overflow-y-auto max-h-[60vh] pr-1" aria-label="Revisions">
                            {items.map(r => {
                                const active = r.revision === toRev;
                                return (
                                    <li key={r.id}>
                                        <button type="button" onClick={() => pick(r)} aria-pressed={active}
                                            className={cn('w-full text-left rounded-md border px-3 py-2 transition-colors',
                                                active ? 'border-primary/50 bg-primary/10' : 'border-slate-800 hover:bg-accent')}>
                                            <div className="flex items-center justify-between gap-2">
                                                <span className="text-sm font-semibold text-white">Revision {r.revision}</span>
                                                <Badge variant="outline" className="text-[10px] border-slate-700 text-slate-400">
                                                    {EVENT_LABEL[r.event] ?? r.event}
                                                </Badge>
                                            </div>
                                            <div className="text-xs text-muted-foreground mt-0.5 truncate">
                                                {who(r)} · {formatDateTime(parseUTCDate(r.created_at))}
                                            </div>
                                            {r.event !== 'baseline' && r.changed_fields.length > 0 && (
                                                <div className="text-[11px] text-slate-500 mt-0.5 truncate">
                                                    {r.changed_fields.map(fieldLabel).join(', ')}
                                                </div>
                                            )}
                                        </button>
                                    </li>
                                );
                            })}
                        </ul>
                        <div className="min-w-0 overflow-y-auto max-h-[60vh] space-y-4">
                            <div className="flex items-center gap-2 flex-wrap text-sm">
                                <span className="text-muted-foreground">Compare</span>
                                <Select value={fromRev ? String(fromRev) : 'none'}
                                    onValueChange={v => { if (v !== 'none') setFrom(Number(v)); }}>
                                    <SelectTrigger className="h-8 w-40 bg-slate-800/50 border-slate-700" aria-label="From revision">
                                        <SelectValue />
                                    </SelectTrigger>
                                    <SelectContent>
                                        {!fromRev && <SelectItem value="none">(first version)</SelectItem>}
                                        {items.filter(r => toRev && r.revision < toRev).map(r => (
                                            <SelectItem key={r.id} value={String(r.revision)}>Revision {r.revision}</SelectItem>
                                        ))}
                                    </SelectContent>
                                </Select>
                                <ArrowRight className="h-4 w-4 text-slate-500" />
                                <Select value={toRev ? String(toRev) : undefined} onValueChange={v => { setTo(Number(v)); setFrom(null); }}>
                                    <SelectTrigger className="h-8 w-40 bg-slate-800/50 border-slate-700" aria-label="To revision">
                                        <SelectValue />
                                    </SelectTrigger>
                                    <SelectContent>
                                        {items.map(r => (
                                            <SelectItem key={r.id} value={String(r.revision)}>
                                                Revision {r.revision}{r.revision === latest ? ' (current)' : ''}
                                            </SelectItem>
                                        ))}
                                    </SelectContent>
                                </Select>
                            </div>
                            {diff.isLoading ? (
                                <div className="flex justify-center py-8"><Spinner className="text-primary" /></div>
                            ) : diff.isError ? (
                                <QueryError compact title="Couldn't load the diff" error={diff.error} onRetry={() => { void diff.refetch(); }} />
                            ) : diff.data ? (
                                diff.data.changes.length === 0 ? (
                                    <p className="text-sm text-muted-foreground">No differences.</p>
                                ) : (
                                    <div className="space-y-4">
                                        {diff.data.changes.map(c => <FieldChange key={c.field} {...c} />)}
                                    </div>
                                )
                            ) : null}
                        </div>
                    </div>
                )}
            </DialogContent>
        </Dialog>
    );
}
