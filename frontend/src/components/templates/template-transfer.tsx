'use client';

/**
 * Import / Export for a template library tab (docs/template-import-export.md).
 *
 * Export saves the selected rows, or the list as currently searched and
 * filtered, as a portable JSON file. Import reads such a file, asks the
 * server for a preview and shows the Import Review dialog: what's new,
 * identical or conflicting (with a field diff and a keep / replace toggle
 * per item), and for runbooks which test case templates are reused or
 * created. Imported items arrive as the importer's drafts unless they tick
 * "Publish on import" (offered only when they may publish to the library).
 */

import { useRef, useState } from 'react';
import { toast } from 'sonner';
import { ChevronDown, Download, Upload } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import {
    DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { Switch } from '@/components/ui/switch';
import { TemplateStatusBadge } from '@/components/templates/template-status-badge';
import { getErrorMessage } from '@/lib/api';
import { computeLineDiff } from '@/lib/line-diff';
import {
    exportTemplates, TEMPLATE_IMPORT_MAX_BYTES, useApplyTemplateImport, usePreviewTemplateImport,
    type ImportDecision, type ImportPreviewItem, type TemplateExportRequest, type TemplateImportPreview,
    type TemplateTransferDocument, type TransferType,
} from '@/lib/hooks/use-template-transfer';
import { cn } from '@/lib/utils';

const NOUN: Record<TransferType, [string, string]> = {
    finding: ['finding template', 'finding templates'],
    testcase: ['test case template', 'test case templates'],
    runbook: ['runbook', 'runbooks'],
};
const plural = (n: number, t: TransferType) => `${n} ${NOUN[t][n === 1 ? 0 : 1]}`;

const FIELD_LABEL: Record<string, string> = {
    title: 'Title', name: 'Name', category: 'Category', description: 'Description', impact: 'Impact',
    mitigations: 'Mitigations', references: 'References', attack_technique_ids: 'ATT&CK techniques',
    steps: 'Steps', expected_result: 'Expected result', runbook_type: 'Type', items: 'Steps (tree)',
    default_severity: 'Default severity', default_cvss_score: 'Default CVSS score',
    default_cvss_vector: 'Default CVSS vector', default_score_model: 'Scoring model',
    default_score_inputs: 'Scoring inputs', default_tags: 'Default tags',
};

const outlineButton = 'border-slate-700 bg-slate-800/50 text-slate-300 hover:bg-slate-800 hover:text-white gap-2';

export function TemplateTransferControls({ type, selectedIds, filters, onExported }: {
    type: TransferType;
    selectedIds: string[];
    /** The tab's current search / filters (the "filtered list" export). */
    filters: Omit<TemplateExportRequest, 'type' | 'ids'>;
    onExported?: () => void;
}) {
    const fileRef = useRef<HTMLInputElement>(null);
    const [exporting, setExporting] = useState(false);
    const [review, setReview] = useState<{ document: TemplateTransferDocument; preview: TemplateImportPreview } | null>(null);
    const preview = usePreviewTemplateImport();

    const runExport = async (body: TemplateExportRequest) => {
        setExporting(true);
        try {
            const n = await exportTemplates(body);
            toast.success(`Exported ${plural(n, type)}`);
            onExported?.();
        } catch (err) {
            toast.error(getErrorMessage(err, 'Export failed'));
        } finally {
            setExporting(false);
        }
    };

    const onFile = async (file: File | undefined) => {
        if (fileRef.current) fileRef.current.value = '';
        if (!file) return;
        if (file.size > TEMPLATE_IMPORT_MAX_BYTES) {
            toast.error(`That file is too large (max ${TEMPLATE_IMPORT_MAX_BYTES / (1024 * 1024)} MB).`);
            return;
        }
        let document: TemplateTransferDocument;
        try {
            document = JSON.parse(await file.text());
        } catch {
            toast.error('That file is not valid JSON.');
            return;
        }
        if (!document || typeof document !== 'object' || document.kind !== 'redwire-template-export') {
            toast.error('That file is not a RedWire template export.');
            return;
        }
        if (document.type !== type) {
            const other = document.type && NOUN[document.type] ? NOUN[document.type][1] : 'another kind of template';
            toast.error(`That file holds ${other}; import it on that tab.`);
            return;
        }
        try {
            setReview({ document, preview: await preview.mutateAsync(document) });
        } catch (err) {
            toast.error(getErrorMessage(err, 'Could not read the import file'));
        }
    };

    return (
        <>
            <DropdownMenu>
                <DropdownMenuTrigger asChild>
                    <Button variant="outline" className={outlineButton} disabled={exporting}>
                        <Download className="h-4 w-4" /> Export <ChevronDown className="h-3.5 w-3.5 opacity-60" />
                    </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                    <DropdownMenuItem disabled={selectedIds.length === 0}
                        onSelect={() => runExport({ type, ids: selectedIds })}>
                        Export selected ({selectedIds.length})
                    </DropdownMenuItem>
                    <DropdownMenuItem onSelect={() => runExport({ type, ...filters })}>
                        Export filtered list
                    </DropdownMenuItem>
                </DropdownMenuContent>
            </DropdownMenu>
            <Button variant="outline" className={outlineButton} disabled={preview.isPending}
                onClick={() => fileRef.current?.click()}>
                <Upload className="h-4 w-4" /> Import
            </Button>
            <input ref={fileRef} type="file" accept=".json,application/json" className="hidden"
                aria-label={`Import ${NOUN[type][1]}`} onChange={e => onFile(e.target.files?.[0])} />
            {review && (
                <ImportReviewDialog type={type} document={review.document} preview={review.preview}
                    onClose={() => setReview(null)} />
            )}
        </>
    );
}

function FieldDiff({ field, old: oldV, new: newV }: { field: string; old?: string | null; new?: string | null }) {
    const lines = computeLineDiff(oldV ?? '', newV ?? '');
    return (
        <div className="space-y-1">
            <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">{FIELD_LABEL[field] ?? field}</div>
            <div className="max-h-48 overflow-auto rounded-md border border-slate-800 bg-slate-950/60 p-2 font-mono text-[11px] leading-relaxed">
                {lines.map((l, i) => (
                    <div key={i} className={cn('whitespace-pre-wrap px-1',
                        l.type === 'add' && 'bg-green-500/10 text-green-300',
                        l.type === 'remove' && 'bg-red-500/10 text-red-300',
                        l.type === 'same' && 'text-slate-500')}>
                        <span className="mr-1 select-none opacity-50">{l.type === 'add' ? '+' : l.type === 'remove' ? '-' : ' '}</span>
                        {l.text || ' '}
                    </div>
                ))}
            </div>
        </div>
    );
}

function Chip({ n, label, className }: { n: number; label: string; className?: string }) {
    return <Badge variant="outline" className={cn('text-xs border-slate-700 text-slate-300', className)}>{n} {label}</Badge>;
}

function ImportReviewDialog({ type, document, preview, onClose }: {
    type: TransferType;
    document: TemplateTransferDocument;
    preview: TemplateImportPreview;
    onClose: () => void;
}) {
    const apply = useApplyTemplateImport();
    const [decisions, setDecisions] = useState<Record<string, ImportDecision>>({});
    const [publish, setPublish] = useState(false);
    const [expanded, setExpanded] = useState<string | null>(null);

    const items = type === 'runbook' ? preview.runbooks : preview.items;
    const by = (a: ImportPreviewItem['action']) => items.filter(i => i.action === a);
    const conflicts = by('conflict');
    const fresh = by('new');
    const identical = by('identical');
    const replacing = conflicts.filter(c => decisions[c.name] === 'replace').length;
    const tcNew = preview.testcases.filter(t => t.action === 'new' && t.used_by.length > 0);
    const tcReused = preview.testcases.filter(t => t.action === 'exists');
    const writes = fresh.length + replacing;

    const onImport = async () => {
        try {
            const r = await apply.mutateAsync({ document, decisions, publish });
            const parts = [`${r.created} created`, `${r.updated} replaced`, `${r.skipped} skipped`];
            if (r.type === 'runbook') parts.push(`${r.testcases_created} test cases created, ${r.testcases_reused} reused`);
            toast.success(`Import done: ${parts.join(', ')}${r.status === 'DRAFT' && r.created ? ' (new items are your drafts)' : ''}`);
            r.warnings.slice(0, 3).forEach(w => toast.warning(w));
            onClose();
        } catch (err) {
            toast.error(getErrorMessage(err, 'Import failed'));
        }
    };

    return (
        <Dialog open onOpenChange={open => { if (!open) onClose(); }}>
            <DialogContent className="max-w-3xl max-h-[85vh] overflow-y-auto">
                <DialogHeader>
                    <DialogTitle className="text-white">Import {NOUN[type][1]}</DialogTitle>
                    <DialogDescription>
                        Names are matched case-insensitively against the {NOUN[type][1]} you can see.
                        Identical items are skipped; for each conflict choose whether to keep yours or replace it.
                    </DialogDescription>
                </DialogHeader>

                <div className="flex flex-wrap gap-2">
                    <Chip n={fresh.length} label="new" className="border-green-500/30 text-green-400" />
                    <Chip n={conflicts.length} label={conflicts.length === 1 ? 'conflict' : 'conflicts'} className="border-yellow-500/30 text-yellow-400" />
                    <Chip n={identical.length} label="identical" />
                    {type === 'runbook' && (
                        <>
                            <Chip n={tcNew.length} label="test cases new" />
                            <Chip n={tcReused.length} label="test cases reused" />
                        </>
                    )}
                </div>

                {preview.warnings.length > 0 && (
                    <ul className="space-y-1 rounded-md border border-yellow-500/30 bg-yellow-500/5 p-3 text-xs text-yellow-300">
                        {preview.warnings.map(w => <li key={w}>{w}</li>)}
                    </ul>
                )}

                {conflicts.length > 0 && (
                    <section className="space-y-2">
                        <h3 className="text-sm font-medium text-white">Conflicts</h3>
                        {conflicts.map(c => {
                            const replace = decisions[c.name] === 'replace';
                            const open = expanded === c.name;
                            return (
                                <div key={c.name} className="rounded-md border border-slate-800 bg-slate-900/40 p-3 space-y-2">
                                    <div className="flex items-center gap-3">
                                        <button type="button" className="flex-1 text-left text-sm text-white hover:underline"
                                            aria-expanded={open} onClick={() => setExpanded(open ? null : c.name)}>
                                            {c.name}
                                            <span className="ml-2 text-xs text-slate-500">
                                                {Object.keys(c.diff).map(f => FIELD_LABEL[f] ?? f).join(', ')} differ
                                            </span>
                                        </button>
                                        {c.existing_status && <TemplateStatusBadge status={c.existing_status} />}
                                        <label className={cn('flex items-center gap-2 text-xs select-none',
                                            c.can_replace ? 'text-slate-300 cursor-pointer' : 'text-slate-600')}
                                            title={c.can_replace ? undefined : "You can't edit this item (someone else's published item without the library's manage permission, or a submitted / archived one)"}>
                                            <span className={cn(!replace && 'text-white')}>Keep existing</span>
                                            <Switch checked={replace} disabled={!c.can_replace}
                                                aria-label={`Replace ${c.name} with the imported version`}
                                                onCheckedChange={v => setDecisions(d => ({ ...d, [c.name]: v ? 'replace' : 'keep_existing' }))} />
                                            <span className={cn(replace && 'text-white')}>Replace with imported</span>
                                        </label>
                                    </div>
                                    {open && (
                                        <div className="space-y-2">
                                            {Object.entries(c.diff).map(([f, d]) => <FieldDiff key={f} field={f} old={d.old} new={d.new} />)}
                                        </div>
                                    )}
                                </div>
                            );
                        })}
                    </section>
                )}

                {fresh.length > 0 && (
                    <details className="rounded-md border border-slate-800 p-3 text-sm">
                        <summary className="cursor-pointer text-slate-300">{plural(fresh.length, type)} will be created</summary>
                        <ul className="mt-2 space-y-0.5 text-xs text-slate-400">
                            {fresh.map(i => (
                                <li key={i.name}>
                                    {i.name}
                                    {i.missing_templates.length > 0 && (
                                        <span className="ml-2 text-yellow-400">skips {i.missing_templates.length} unknown step{i.missing_templates.length === 1 ? '' : 's'}</span>
                                    )}
                                </li>
                            ))}
                        </ul>
                    </details>
                )}

                {type === 'runbook' && preview.testcases.length > 0 && (
                    <details className="rounded-md border border-slate-800 p-3 text-sm">
                        <summary className="cursor-pointer text-slate-300">
                            Test case templates: {tcReused.length} already in your library (reused), {tcNew.length} new
                        </summary>
                        <p className="mt-2 text-xs text-slate-500">New test case templates are created only for the runbooks you import.</p>
                        <ul className="mt-2 space-y-0.5 text-xs">
                            {preview.testcases.map(t => (
                                <li key={t.name} className="flex items-center gap-2 text-slate-400">
                                    <span className={t.action === 'exists' ? 'text-slate-300' : 'text-green-400'}>{t.action === 'exists' ? 'reuse' : 'new'}</span>
                                    {t.name}
                                    {t.action === 'exists' && Object.keys(t.diff).length > 0 && (
                                        <span className="text-slate-600">(your library's version is kept)</span>
                                    )}
                                </li>
                            ))}
                        </ul>
                    </details>
                )}

                {preview.can_publish && (
                    <label className="flex items-start gap-2 text-sm text-slate-300 cursor-pointer select-none">
                        <Checkbox checked={publish} onCheckedChange={v => setPublish(v === true)} className="mt-0.5" />
                        <span>
                            Publish on import
                            <span className="block text-xs text-slate-500">
                                New items go live for everyone straight away instead of arriving as your drafts.
                            </span>
                        </span>
                    </label>
                )}

                <DialogFooter>
                    <Button variant="ghost" onClick={onClose}>Cancel</Button>
                    <Button className="bg-primary hover:bg-primary/90 text-white" disabled={writes === 0 || apply.isPending}
                        onClick={onImport}>
                        <Upload className="h-4 w-4 mr-2" /> Import {plural(writes, type)}
                    </Button>
                </DialogFooter>
            </DialogContent>
        </Dialog>
    );
}
