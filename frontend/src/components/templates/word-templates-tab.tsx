'use client';

/**
 * Templates → Word Templates: customer .docx report templates (docxtpl /
 * Jinja). Same permissions as report themes and layout templates: upload,
 * replace, edit, make default and delete need manage_report_layout_templates;
 * listing, downloading and the variable reference are open to anyone signed
 * in. A client the reader can't see comes back hidden (`client_hidden`, no
 * id or name). The reference is the backend's single list of variables
 * (GET /report-docx-templates/variables).
 */

import { useMemo, useRef, useState } from 'react';
import { toast } from 'sonner';
import {
    AlertTriangle, CheckCircle2, Copy, Download, FileText, FileUp, Pencil, RefreshCw, Search, Star, StarOff,
    Trash2, Upload, HelpCircle,
} from 'lucide-react';
import { apiErrorMessage } from '@/lib/api';
import { cn, formatBytes, timeAgo } from '@/lib/utils';
import { useGlobalPermission } from '@/lib/hooks/use-permissions';
import { useClients } from '@/lib/hooks/use-clients';
import {
    downloadDocxStarterTemplate, downloadDocxTemplate, useDeleteDocxTemplate, useDocxTemplateVariables,
    useReplaceDocxTemplateFile, useReportDocxTemplates, useUpdateDocxTemplate, useUploadDocxTemplate,
    useValidateDocxTemplate, type DocxTemplateVariable, type ReportDocxTemplate,
} from '@/lib/hooks/use-report-docx-templates';
import { useConfirmDialog } from '@/components/ui/confirm-dialog';
import { TableRowsSkeleton } from '@/components/ui/skeletons';
import { LoadSwap } from '@/components/ui/load-swap';
import { useExpectedRows } from '@/lib/hooks/use-expected-rows';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { Badge } from '@/components/ui/badge';
import { ResultCount } from '@/components/ui/result-count';
import { PageLoader, Spinner } from '@/components/ui/spinner';
import { RowActionsMenu } from '@/components/ui/row-actions-menu';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { QueryError } from '@/components/ui/query-error';

const NO_CLIENT = '_none';

function StatusBadge({ t, onClick }: { t: ReportDocxTemplate; onClick: () => void }) {
    if (t.validation_status === 'ok') {
        return (
            <Badge variant="outline" className="bg-emerald-500/10 text-emerald-400 border-emerald-500/20 gap-1 text-xs">
                <CheckCircle2 className="h-3 w-3" /> Valid
            </Badge>
        );
    }
    if (t.validation_status === 'warning') {
        return (
            <button type="button" onClick={(e) => { e.stopPropagation(); onClick(); }}
                className="inline-flex" aria-label="Show validation warnings">
                <Badge variant="outline" className="bg-amber-500/10 text-amber-400 border-amber-500/20 gap-1 text-xs cursor-pointer">
                    <AlertTriangle className="h-3 w-3" /> Warnings
                </Badge>
            </button>
        );
    }
    return <Badge variant="outline" className="text-muted-foreground border-border text-xs">Not checked</Badge>;
}

function ClientSelect({ value, onChange, disabled }: { value: string | null; onChange: (v: string | null) => void; disabled?: boolean }) {
    const { data: clients = [], isError } = useClients();
    return (
        <Select value={value || NO_CLIENT} onValueChange={(v) => onChange(v === NO_CLIENT ? null : v)} disabled={disabled || isError}>
            <SelectTrigger className="bg-secondary border-border">
                <SelectValue placeholder="No client (global)" />
            </SelectTrigger>
            <SelectContent className="bg-popover border-border">
                <SelectItem value={NO_CLIENT}>No client (global)</SelectItem>
                {clients.map((c) => <SelectItem key={c.id} value={c.id}>{c.name}</SelectItem>)}
            </SelectContent>
        </Select>
    );
}

function UploadDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
    const upload = useUploadDocxTemplate();
    const [file, setFile] = useState<File | null>(null);
    const [name, setName] = useState('');
    const [description, setDescription] = useState('');
    const [clientId, setClientId] = useState<string | null>(null);

    const reset = () => { setFile(null); setName(''); setDescription(''); setClientId(null); };
    const submit = async () => {
        if (!file) { toast.error('Choose a .docx file'); return; }
        if (!name.trim()) { toast.error('Give the template a name'); return; }
        try {
            const t = await upload.mutateAsync({ file, name: name.trim(), description: description.trim() || undefined, client_id: clientId });
            if (t.validation_status === 'warning') {
                toast.warning('Template uploaded with warnings', { description: t.validation_error ?? undefined });
            } else {
                toast.success('Word template uploaded');
            }
            reset();
            onOpenChange(false);
        } catch (e) {
            toast.error(apiErrorMessage(e, 'Upload failed'));
        }
    };

    return (
        <Dialog open={open} onOpenChange={(o) => { if (!o) reset(); onOpenChange(o); }}>
            <DialogContent className="bg-card border-border sm:max-w-lg">
                <DialogHeader>
                    <DialogTitle>Upload Word template</DialogTitle>
                    <DialogDescription>
                        A .docx with Jinja tags. It is checked and test-rendered with sample data; a template
                        whose tags don&apos;t parse is refused.
                    </DialogDescription>
                </DialogHeader>
                <form onSubmit={(e) => { e.preventDefault(); void submit(); }} className="space-y-4">
                <div className="space-y-4">
                    <div className="space-y-1.5">
                        <Label htmlFor="docx-file">File</Label>
                        <Input id="docx-file" type="file" accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                            className="bg-secondary border-border"
                            onChange={(e) => {
                                const f = e.target.files?.[0] ?? null;
                                setFile(f);
                                if (f && !name) setName(f.name.replace(/\.docx$/i, ''));
                            }} />
                    </div>
                    <div className="space-y-1.5">
                        <Label htmlFor="docx-name">Name</Label>
                        <Input id="docx-name" value={name} maxLength={255} onChange={(e) => setName(e.target.value)} className="bg-secondary border-border" />
                    </div>
                    <div className="space-y-1.5">
                        <Label htmlFor="docx-desc">Description</Label>
                        <Textarea id="docx-desc" value={description} rows={2} onChange={(e) => setDescription(e.target.value)} className="bg-secondary border-border" />
                    </div>
                    <div className="space-y-1.5">
                        <Label>Client</Label>
                        <ClientSelect value={clientId} onChange={setClientId} />
                        <p className="text-xs text-muted-foreground">Linked templates are offered first when generating for that client.</p>
                    </div>
                </div>
                <DialogFooter>
                    <Button type="button" variant="outline" onClick={() => { reset(); onOpenChange(false); }}>Cancel</Button>
                    <Button type="submit" disabled={upload.isPending} className="bg-primary hover:bg-primary/90 text-white gap-2">
                        {upload.isPending ? <Spinner /> : <Upload className="h-4 w-4" />} Upload
                    </Button>
                </DialogFooter>
                </form>
            </DialogContent>
        </Dialog>
    );
}

function ReplaceDialog({ template, onClose }: { template: ReportDocxTemplate | null; onClose: () => void }) {
    const replace = useReplaceDocxTemplateFile();
    const [file, setFile] = useState<File | null>(null);
    // The picked file belongs to one target. Every close path (Cancel, Esc,
    // success) clears `template` in the parent, so resetting whenever the
    // target changes means a file picked for A can never be sent to B.
    const [pickedFor, setPickedFor] = useState<string | null>(null);
    const targetId = template?.id ?? null;
    if (pickedFor !== targetId) {
        setPickedFor(targetId);
        setFile(null);
    }
    const submit = async () => {
        if (!template || !file) { toast.error('Choose a .docx file'); return; }
        try {
            const t = await replace.mutateAsync({ id: template.id, file });
            if (t.validation_status === 'warning') toast.warning('File replaced with warnings', { description: t.validation_error ?? undefined });
            else toast.success('Template file replaced');
            onClose();
        } catch (e) {
            toast.error(apiErrorMessage(e, 'Replace failed'));
        }
    };
    return (
        <Dialog open={!!template} onOpenChange={(o) => { if (!o) onClose(); }}>
            <DialogContent className="bg-card border-border sm:max-w-lg">
                <DialogHeader>
                    <DialogTitle>Replace file</DialogTitle>
                    <DialogDescription>
                        Upload a new version of “{template?.name}”. Name, client and default stay as they are.
                    </DialogDescription>
                </DialogHeader>
                <Input type="file" accept=".docx" className="bg-secondary border-border"
                    onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
                <DialogFooter>
                    <Button variant="outline" onClick={onClose}>Cancel</Button>
                    <Button onClick={submit} disabled={replace.isPending || !file} className="bg-primary hover:bg-primary/90 text-white gap-2">
                        {replace.isPending ? <Spinner /> : <FileUp className="h-4 w-4" />} Replace
                    </Button>
                </DialogFooter>
            </DialogContent>
        </Dialog>
    );
}

function EditDialog({ template, onClose }: { template: ReportDocxTemplate | null; onClose: () => void }) {
    const update = useUpdateDocxTemplate();
    const [name, setName] = useState('');
    const [description, setDescription] = useState('');
    const [clientId, setClientId] = useState<string | null>(null);
    const [loadedFor, setLoadedFor] = useState<string | null>(null);
    // Reload the fields from the record on every open, and forget them on
    // every close (Cancel, Esc or Save all clear `template` in the parent),
    // so reopening never shows abandoned edits.
    const targetId = template?.id ?? null;
    if (loadedFor !== targetId) {
        setLoadedFor(targetId);
        setName(template?.name ?? '');
        setDescription(template?.description ?? '');
        setClientId(template?.client_id ?? null);
    }
    const submit = async () => {
        if (!template) return;
        if (!name.trim()) { toast.error('Give the template a name'); return; }
        try {
            // A link to a client the user can't see stays unless they pick another one.
            const client = template.client_hidden && clientId === null ? {} : { client_id: clientId };
            await update.mutateAsync({ id: template.id, data: { name: name.trim(), description: description.trim() || null, ...client } });
            toast.success('Template updated');
            onClose();
        } catch (e) {
            toast.error(apiErrorMessage(e, 'Update failed'));
        }
    };
    return (
        <Dialog open={!!template} onOpenChange={(o) => { if (!o) onClose(); }}>
            <DialogContent className="bg-card border-border sm:max-w-lg">
                <DialogHeader>
                    <DialogTitle>Edit Word template</DialogTitle>
                    <DialogDescription>Name, description and client link.</DialogDescription>
                </DialogHeader>
                <form onSubmit={(e) => { e.preventDefault(); void submit(); }} className="space-y-4">
                <div className="space-y-4">
                    <div className="space-y-1.5">
                        <Label htmlFor="docx-edit-name">Name</Label>
                        <Input id="docx-edit-name" value={name} maxLength={255} onChange={(e) => setName(e.target.value)} className="bg-secondary border-border" />
                    </div>
                    <div className="space-y-1.5">
                        <Label htmlFor="docx-edit-desc">Description</Label>
                        <Textarea id="docx-edit-desc" value={description} rows={2} onChange={(e) => setDescription(e.target.value)} className="bg-secondary border-border" />
                    </div>
                    <div className="space-y-1.5">
                        <Label>Client</Label>
                        <ClientSelect value={clientId} onChange={setClientId} />
                        {template?.client_hidden && clientId === null && (
                            <p className="text-xs text-muted-foreground">Linked to a client you can&apos;t see. The link stays unless you pick another client.</p>
                        )}
                    </div>
                </div>
                <DialogFooter>
                    <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
                    <Button type="submit" disabled={update.isPending} className="bg-primary hover:bg-primary/90 text-white">
                        {update.isPending ? <Spinner /> : 'Save'}
                    </Button>
                </DialogFooter>
                </form>
            </DialogContent>
        </Dialog>
    );
}

function exampleText(v: DocxTemplateVariable): string {
    if (v.example === null || v.example === undefined) return '';
    if (typeof v.example === 'string') return v.example;
    return JSON.stringify(v.example);
}

async function copy(text: string) {
    try {
        await navigator.clipboard.writeText(text);
        toast.success('Copied', { description: text });
    } catch {
        toast.error('Could not copy to the clipboard');
    }
}

/** Searchable reference of every template variable, with copyable snippets. */
export function DocxVariableReference() {
    const { data, isLoading, isError, error, refetch } = useDocxTemplateVariables();
    const [q, setQ] = useState('');
    const rows = useMemo(() => {
        const all = data?.variables ?? [];
        const needle = q.trim().toLowerCase();
        if (!needle) return all;
        return all.filter((v) => v.path.toLowerCase().includes(needle) || v.description.toLowerCase().includes(needle)
            || v.type.toLowerCase().includes(needle));
    }, [data, q]);

    return (
        <Card className="border-slate-800 bg-slate-900/50">
            <CardHeader>
                <div className="flex flex-wrap items-center justify-between gap-4">
                    <div>
                        <CardTitle className="text-white flex items-center gap-2"><HelpCircle className="h-4 w-4 text-primary" /> Template reference</CardTitle>
                        <CardDescription>Every variable a Word template can use. Click a snippet to copy it. Help → User guide has the full authoring guide.</CardDescription>
                    </div>
                    <div className="relative">
                        <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
                        <Input placeholder="Search variables…" value={q} onChange={(e) => setQ(e.target.value)}
                            className="pl-9 w-64 bg-secondary border-border" aria-label="Search variables" />
                    </div>
                </div>
            </CardHeader>
            <CardContent className="space-y-3">
                {isLoading ? <PageLoader size="lg" /> : isError ? (
                    <QueryError title="Couldn't load the field reference" error={error} onRetry={() => { void refetch(); }} />
                ) : (
                    <>
                        {!q && (
                            <ul className="space-y-1 text-xs text-muted-foreground list-disc pl-5">
                                {(data?.notes ?? []).map((n) => <li key={n}>{n}</li>)}
                            </ul>
                        )}
                        <div className="rounded-lg border border-border overflow-hidden max-h-[28rem] overflow-y-auto">
                            <Table>
                                <TableHeader>
                                    <TableRow className="border-border bg-secondary/50">
                                        <TableHead className="text-muted-foreground">Variable</TableHead>
                                        <TableHead className="text-muted-foreground">Type</TableHead>
                                        <TableHead className="text-muted-foreground">Description</TableHead>
                                        <TableHead className="text-muted-foreground">Snippet</TableHead>
                                    </TableRow>
                                </TableHeader>
                                <TableBody>
                                    {rows.map((v) => (
                                        <TableRow key={v.path} className="border-border align-top">
                                            <TableCell className="font-mono text-xs text-foreground whitespace-nowrap">{v.path}</TableCell>
                                            <TableCell><Badge variant="outline" className="text-[10px] border-border text-muted-foreground">{v.type}</Badge></TableCell>
                                            <TableCell className="text-xs text-slate-300">
                                                {v.description}
                                                {exampleText(v) && (
                                                    <span className="block mt-0.5 text-muted-foreground truncate max-w-md" title={exampleText(v)}>
                                                        e.g. {exampleText(v)}
                                                    </span>
                                                )}
                                            </TableCell>
                                            <TableCell>
                                                <button type="button" onClick={() => copy(v.snippet)}
                                                    className="group inline-flex items-center gap-1.5 rounded-sm bg-secondary px-2 py-1 font-mono text-xs text-foreground hover:bg-accent"
                                                    aria-label={`Copy ${v.snippet}`}>
                                                    <span className="whitespace-nowrap">{v.snippet}</span>
                                                    <Copy className="h-3 w-3 text-muted-foreground group-hover:text-foreground" />
                                                </button>
                                            </TableCell>
                                        </TableRow>
                                    ))}
                                </TableBody>
                            </Table>
                        </div>
                        <ResultCount count={rows.length} total={data?.variables.length ?? 0} noun="variable" />
                    </>
                )}
            </CardContent>
        </Card>
    );
}

// Measured heights (px) of the loaded Word templates table, for its skeleton.
const WORD_ROW_H = 70.5;
const WORD_HEAD_H = 48;
const WORD_EMPTY_H = 124;

export function WordTemplatesTab() {
    const canManage = useGlobalPermission('manage_report_layout_templates');
    const { data: templates = [], isLoading, isError, error, refetch } = useReportDocxTemplates();
    const update = useUpdateDocxTemplate();
    const del = useDeleteDocxTemplate();
    const validate = useValidateDocxTemplate();
    const { confirm, ConfirmDialog } = useConfirmDialog();
    const [search, setSearch] = useState('');
    const [uploadOpen, setUploadOpen] = useState(false);
    const [replacing, setReplacing] = useState<ReportDocxTemplate | null>(null);
    const [editing, setEditing] = useState<ReportDocxTemplate | null>(null);
    const [details, setDetails] = useState<ReportDocxTemplate | null>(null);

    const filtered = useMemo(() => {
        const needle = search.trim().toLowerCase();
        if (!needle) return templates;
        return templates.filter((t) => [t.name, t.description, t.client_name, t.original_filename]
            .some((s) => (s ?? '').toLowerCase().includes(needle)));
    }, [templates, search]);

    // Skeleton rows: what the list showed last time.
    const bodyRef = useRef<HTMLTableSectionElement>(null);
    const expected = useExpectedRows('templates_word', {
        fallback: 2, rendered: isLoading || isError ? undefined : filtered.length, bodyRef,
    });

    const run = async (fn: () => Promise<unknown>, ok: string, fail: string) => {
        try { await fn(); toast.success(ok); } catch (e) { toast.error(apiErrorMessage(e, fail)); }
    };

    const remove = async (t: ReportDocxTemplate) => {
        const yes = await confirm({
            title: 'Delete Word Template',
            description: `Delete “${t.name}” and its file? Reports already generated are not affected.`,
            confirmLabel: 'Delete',
        });
        if (yes === true) await run(() => del.mutateAsync(t.id), 'Word template deleted', 'Delete failed');
    };

    const revalidate = async (t: ReportDocxTemplate) => {
        try {
            const r = await validate.mutateAsync(t.id);
            if (r.validation_status === 'warning') toast.warning('Template has warnings', { description: r.validation_error ?? undefined });
            else toast.success('Template renders cleanly');
        } catch (e) {
            toast.error(apiErrorMessage(e, 'Validation failed'));
        }
    };

    return (
        <div className="space-y-4">
            <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                <CardHeader>
                    <div className="flex flex-wrap items-center justify-between gap-4">
                        <div>
                            <CardTitle className="text-white">Word Templates</CardTitle>
                            <CardDescription>
                                Customer .docx report templates (Jinja tags). Choose one when generating a Word report; the default is used when none is chosen.
                            </CardDescription>
                        </div>
                        <div className="flex flex-wrap items-center gap-3">
                            <div className="relative">
                                <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-500" />
                                <Input placeholder="Search templates…" value={search} onChange={(e) => setSearch(e.target.value)}
                                    className="pl-9 w-56 bg-slate-800/50 border-slate-700" aria-label="Search Word templates" />
                            </div>
                            <ResultCount count={filtered.length} total={templates.length} noun="template" />
                            <Button variant="outline" className="gap-2 border-slate-700"
                                onClick={() => downloadDocxStarterTemplate().catch((e) => toast.error(apiErrorMessage(e, 'Download failed')))}>
                                <Download className="h-4 w-4" /> Starter template
                            </Button>
                            {canManage && (
                                <Button className="bg-primary hover:bg-primary/90 text-white gap-2" onClick={() => setUploadOpen(true)}>
                                    <Upload className="h-4 w-4" /> Upload Template
                                </Button>
                            )}
                        </div>
                    </div>
                </CardHeader>
                <CardContent>
                    <LoadSwap loading={isLoading}>
                    {isError ? (
                        <QueryError title="Couldn't load the Word templates" error={error} onRetry={() => { void refetch(); }} />
                    ) : isLoading ? (
                        <div className={cn(expected.rows > 0 && 'rounded-lg border border-transparent')}>
                            <TableRowsSkeleton rows={expected.rows} rowHeight={expected.rowHeight ?? WORD_ROW_H} headerHeight={WORD_HEAD_H}
                                emptyHeight={WORD_EMPTY_H} label="Loading Word templates" />
                        </div>
                    ) : filtered.length === 0 ? (
                        <div className="text-center py-12">
                            <FileText className="h-10 w-10 text-slate-700 mx-auto mb-3" />
                            <p className="text-slate-500">
                                {templates.length === 0
                                    ? 'No Word templates yet. Download the starter template, customise it in Word, and upload it.'
                                    : 'No templates match the search.'}
                            </p>
                        </div>
                    ) : (
                        <div className="rounded-lg border border-slate-800 overflow-x-auto">
                            <Table>
                                <TableHeader>
                                    <TableRow className="border-slate-800 bg-slate-800/30">
                                        <TableHead className="text-slate-400">Name</TableHead>
                                        <TableHead className="text-slate-400">Client</TableHead>
                                        <TableHead className="text-slate-400 text-center">Default</TableHead>
                                        <TableHead className="text-slate-400">Size</TableHead>
                                        <TableHead className="text-slate-400">Updated</TableHead>
                                        <TableHead className="text-slate-400">Validation</TableHead>
                                        <TableHead className="text-right text-slate-400">Actions</TableHead>
                                    </TableRow>
                                </TableHeader>
                                <TableBody ref={bodyRef}>
                                    {filtered.map((t) => (
                                        <TableRow key={t.id} className="border-slate-800 hover:bg-slate-800/50">
                                            <TableCell>
                                                <p className="font-medium text-white">{t.name}</p>
                                                <p className="text-xs text-slate-500 mt-0.5 truncate max-w-xs" title={t.description || t.original_filename}>
                                                    {t.description || t.original_filename}
                                                </p>
                                            </TableCell>
                                            <TableCell className="text-sm text-slate-400">{t.client_name ?? <span className="text-slate-600">{t.client_hidden ? 'A client you can\u2019t see' : 'Global'}</span>}</TableCell>
                                            <TableCell className="text-center">
                                                {t.is_default && <Badge variant="outline" className="bg-emerald-500/10 text-emerald-400 border-emerald-500/20 text-xs">Default</Badge>}
                                            </TableCell>
                                            <TableCell className="text-sm text-slate-400 whitespace-nowrap">{formatBytes(t.file_size)}</TableCell>
                                            <TableCell className="text-sm text-slate-400 whitespace-nowrap" title={t.updated_at}>{timeAgo(t.updated_at)}</TableCell>
                                            <TableCell><StatusBadge t={t} onClick={() => setDetails(t)} /></TableCell>
                                            <TableCell className="text-right">
                                                <div className="flex justify-end items-center gap-1">
                                                    <Button aria-label="Download" variant="ghost" size="icon" className="h-8 w-8 text-slate-400 hover:text-white"
                                                        onClick={() => downloadDocxTemplate(t).catch((e) => toast.error(apiErrorMessage(e, 'Download failed')))}>
                                                        <Download className="h-4 w-4" />
                                                    </Button>
                                                    {canManage && (
                                                        <RowActionsMenu actions={[
                                                            { label: 'Edit details', icon: Pencil, onSelect: () => setEditing(t) },
                                                            { label: 'Replace file', icon: FileUp, onSelect: () => setReplacing(t) },
                                                            t.is_default
                                                                ? { label: 'Unset default', icon: StarOff, onSelect: () => run(() => update.mutateAsync({ id: t.id, data: { is_default: false } }), 'Default cleared', 'Update failed') }
                                                                : { label: 'Make default', icon: Star, onSelect: () => run(() => update.mutateAsync({ id: t.id, data: { is_default: true } }), `“${t.name}” is now the default`, 'Update failed') },
                                                            { label: 'Re-check', icon: RefreshCw, onSelect: () => revalidate(t) },
                                                            { label: 'Delete', icon: Trash2, destructive: true, onSelect: () => remove(t) },
                                                        ]} />
                                                    )}
                                                </div>
                                            </TableCell>
                                        </TableRow>
                                    ))}
                                </TableBody>
                            </Table>
                        </div>
                    )}
                    </LoadSwap>
                </CardContent>
            </Card>

            <DocxVariableReference />

            <UploadDialog open={uploadOpen} onOpenChange={setUploadOpen} />
            <ReplaceDialog template={replacing} onClose={() => setReplacing(null)} />
            <EditDialog template={editing} onClose={() => setEditing(null)} />
            <Dialog open={!!details} onOpenChange={(o) => { if (!o) setDetails(null); }}>
                <DialogContent className="bg-card border-border sm:max-w-xl">
                    <DialogHeader>
                        <DialogTitle className="flex items-center gap-2"><AlertTriangle className="h-4 w-4 text-amber-400" /> Validation warnings</DialogTitle>
                        <DialogDescription>
                            “{details?.name}” was test-rendered with sample data. It can still be used, but a report may fail or miss content until these are fixed.
                        </DialogDescription>
                    </DialogHeader>
                    <pre className={cn('whitespace-pre-wrap break-words rounded-md bg-secondary p-3 text-xs text-foreground max-h-80 overflow-y-auto')}>
                        {details?.validation_error}
                    </pre>
                    <DialogFooter>
                        <Button variant="outline" onClick={() => setDetails(null)}>Close</Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>
            <ConfirmDialog />
        </div>
    );
}
