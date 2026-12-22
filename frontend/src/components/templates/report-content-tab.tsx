'use client';

/**
 * Templates → Report Content: the content library (docs/report-engine-weasyprint.md
 * 9.5). Reusable text — methodology, severity definitions, legal paragraphs —
 * that a report layout's text block links to and prints as it currently
 * reads. Anyone can browse; manage_report_layout_templates can change it.
 * System items (seeded by RedWire) can be edited but not deleted. Deleting
 * an item copies its text into every block that used it.
 *
 * `?item=<id>` opens that item (the block editor's "Edit in library").
 */
import { useEffect, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { toast } from 'sonner';
import { Library, Pencil, Plus, Search, Trash2 } from 'lucide-react';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { QueryError } from '@/components/ui/query-error';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { MarkdownEditor } from '@/components/ui/markdown-editor';
import { useConfirmDialog } from '@/components/ui/confirm-dialog';
import { useGlobalPermission } from '@/lib/hooks/use-permissions';
import {
    useCreateReportContentItem, useDeleteReportContentItem, useReportContentItems, useUpdateReportContentItem,
    type ReportContentItem,
} from '@/lib/hooks/use-report-content';
import { getErrorMessage } from '@/lib/api';
import { pluralize } from '@/lib/utils';

interface Draft {
    id?: string;
    name: string;
    description: string;
    content: string;
    tags: string;
    is_system?: boolean;
}

const EMPTY: Draft = { name: '', description: '', content: '', tags: '' };

const fromItem = (i: ReportContentItem): Draft => ({
    id: i.id, name: i.name, description: i.description ?? '', content: i.content, tags: (i.tags ?? []).join(', '), is_system: i.is_system,
});

const usage = (i: ReportContentItem) => {
    const parts = [];
    if (i.used_in_layouts) parts.push(`${i.used_in_layouts} ${pluralize(i.used_in_layouts, 'layout block')}`);
    if (i.used_in_templates) parts.push(`${i.used_in_templates} ${pluralize(i.used_in_templates, 'template block')}`);
    return parts.join(', ');
};

export function ReportContentTab() {
    const canManage = useGlobalPermission('manage_report_layout_templates');
    const [q, setQ] = useState('');
    const { data: items = [], isLoading, isError, error, refetch } = useReportContentItems();
    const create = useCreateReportContentItem();
    const update = useUpdateReportContentItem();
    const remove = useDeleteReportContentItem();
    const { confirm, ConfirmDialog } = useConfirmDialog();
    const [draft, setDraft] = useState<Draft | null>(null);
    const router = useRouter();
    const searchParams = useSearchParams();
    const openId = searchParams?.get('item') || null;

    // "Edit in library": open the item once the list is in.
    useEffect(() => {
        if (!openId || !items.length) return;
        const item = items.find(i => i.id === openId);
        if (item) setDraft(fromItem(item));
        const params = new URLSearchParams(searchParams?.toString());
        params.delete('item');
        router.replace(`/templates?${params.toString()}`, { scroll: false });
    }, [openId, items, router, searchParams]);

    const needle = q.trim().toLowerCase();
    const shown = needle
        ? items.filter(i => `${i.name} ${i.description ?? ''} ${(i.tags ?? []).join(' ')} ${i.content}`.toLowerCase().includes(needle))
        : items;

    const save = async () => {
        if (!draft) return;
        const data = {
            name: draft.name.trim(),
            description: draft.description.trim() || null,
            content: draft.content,
            tags: draft.tags.split(',').map(t => t.trim()).filter(Boolean),
        };
        if (!data.name) { toast.error('Give the item a name'); return; }
        try {
            if (draft.id) await update.mutateAsync({ id: draft.id, data });
            else await create.mutateAsync(data);
            toast.success(draft.id ? 'Library item saved' : 'Library item created');
            setDraft(null);
        } catch (err) {
            toast.error(getErrorMessage(err, 'Could not save the library item'));
        }
    };

    const del = async (i: ReportContentItem) => {
        const used = usage(i);
        const ok = await confirm({
            title: `Delete “${i.name}”?`,
            description: used
                ? `It is used by ${used}. They keep a copy of its text as their own, so no report loses it, but they no longer follow the library.`
                : 'No layout or template uses it.',
            confirmLabel: 'Delete',
        });
        if (ok !== true) return;
        try {
            await remove.mutateAsync(i.id);
            toast.success('Library item deleted', used ? { description: `Its text was copied into ${used}.` } : undefined);
        } catch (err) {
            toast.error(getErrorMessage(err, 'Could not delete the library item'));
        }
    };

    return (
        <Card className="border-border bg-card/50 backdrop-blur-xs">
            <CardHeader>
                <div className="flex items-center justify-between gap-4 flex-wrap">
                    <div>
                        <CardTitle className="text-foreground">Report Content</CardTitle>
                        <CardDescription>
                            Reusable report text. A layout&apos;s text block linked to an item prints its current text, variables filled in.
                        </CardDescription>
                    </div>
                    <div className="flex items-center gap-3">
                        <div className="relative">
                            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
                            <Input placeholder="Search the library…" value={q} onChange={e => setQ(e.target.value)} className="pl-9 w-64" />
                        </div>
                        {canManage && (
                            <Button onClick={() => setDraft({ ...EMPTY })} className="gap-2" data-testid="report-content-new">
                                <Plus className="h-4 w-4" /> New item
                            </Button>
                        )}
                    </div>
                </div>
            </CardHeader>
            <CardContent>
                {isLoading ? (
                    <div className="space-y-2"><Skeleton className="h-10 w-full" /><Skeleton className="h-10 w-full" /></div>
                ) : isError ? (
                    <QueryError error={error} onRetry={() => refetch()} />
                ) : shown.length === 0 ? (
                    <div className="text-center py-12">
                        <Library className="h-10 w-10 mx-auto text-muted-foreground/50 mb-3" />
                        <p className="text-sm text-muted-foreground">{needle ? 'No item matches.' : 'The library is empty.'}</p>
                    </div>
                ) : (
                    <Table>
                        <TableHeader>
                            <TableRow className="border-border">
                                <TableHead>Name</TableHead>
                                <TableHead>Tags</TableHead>
                                <TableHead>Used by</TableHead>
                                <TableHead className="w-24 text-right" />
                            </TableRow>
                        </TableHeader>
                        <TableBody>
                            {shown.map(i => (
                                <TableRow key={i.id} className="border-border cursor-pointer hover:bg-accent/50" onClick={() => setDraft(fromItem(i))}
                                    data-testid={`report-content-row-${i.id}`}>
                                    <TableCell>
                                        <div className="flex items-center gap-2">
                                            <span className="font-medium text-foreground">{i.name}</span>
                                            {i.is_system && <Badge variant="secondary" className="text-[10px]" title="Seeded by RedWire: can be edited, not deleted">System</Badge>}
                                        </div>
                                        {i.description && <p className="text-xs text-muted-foreground mt-0.5">{i.description}</p>}
                                    </TableCell>
                                    <TableCell>
                                        <div className="flex flex-wrap gap-1">
                                            {(i.tags ?? []).map(t => <Badge key={t} variant="outline" className="text-[10px]">{t}</Badge>)}
                                        </div>
                                    </TableCell>
                                    <TableCell className="text-xs text-muted-foreground">{usage(i) || '—'}</TableCell>
                                    <TableCell className="text-right" onClick={e => e.stopPropagation()}>
                                        {canManage && (
                                            <div className="flex justify-end gap-1">
                                                <Button size="icon" variant="ghost" className="h-8 w-8" aria-label={`Edit ${i.name}`} onClick={() => setDraft(fromItem(i))}>
                                                    <Pencil className="h-4 w-4" />
                                                </Button>
                                                {!i.is_system && (
                                                    <Button size="icon" variant="ghost" className="h-8 w-8 text-red-400 hover:text-red-300" aria-label={`Delete ${i.name}`}
                                                        onClick={() => { void del(i); }}>
                                                        <Trash2 className="h-4 w-4" />
                                                    </Button>
                                                )}
                                            </div>
                                        )}
                                    </TableCell>
                                </TableRow>
                            ))}
                        </TableBody>
                    </Table>
                )}
            </CardContent>

            <Dialog open={!!draft} onOpenChange={o => { if (!o) setDraft(null); }}>
                <DialogContent className="max-w-3xl max-h-[90vh] overflow-y-auto">
                    <DialogHeader>
                        <DialogTitle>{draft?.id ? (canManage ? 'Edit library item' : 'Library item') : 'New library item'}</DialogTitle>
                        <DialogDescription>
                            Markdown, with report variables such as {'{{ engagement.name }}'} or {'{{ counts.critical }}'}: they fill in when a report is generated.
                            {draft?.is_system && ' A system item: you can change it, not delete it.'}
                        </DialogDescription>
                    </DialogHeader>
                    {draft && (
                        <form id="report-content-form" className="space-y-4" onSubmit={e => { e.preventDefault(); if (canManage) void save(); }}>
                            <div className="space-y-1.5">
                                <Label htmlFor="rc-name">Name</Label>
                                <Input id="rc-name" value={draft.name} maxLength={255} disabled={!canManage}
                                    onChange={e => setDraft({ ...draft, name: e.target.value })} />
                            </div>
                            <div className="space-y-1.5">
                                <Label htmlFor="rc-desc">Description</Label>
                                <Input id="rc-desc" value={draft.description} maxLength={500} disabled={!canManage}
                                    onChange={e => setDraft({ ...draft, description: e.target.value })} />
                            </div>
                            <div className="space-y-1.5">
                                <Label htmlFor="rc-tags">Tags</Label>
                                <Input id="rc-tags" value={draft.tags} placeholder="Comma-separated" disabled={!canManage}
                                    onChange={e => setDraft({ ...draft, tags: e.target.value })} />
                            </div>
                            <div className="space-y-1.5">
                                <Label>Text</Label>
                                <MarkdownEditor value={draft.content} onChange={v => setDraft(d => (d ? { ...d, content: v } : d))}
                                    imageScope="library" minHeight="300px" disabled={!canManage} placeholder="Write the reusable text…" />
                            </div>
                        </form>
                    )}
                    <DialogFooter>
                        <Button variant="outline" onClick={() => setDraft(null)}>{canManage ? 'Cancel' : 'Close'}</Button>
                        {canManage && (
                            <Button type="submit" form="report-content-form" disabled={create.isPending || update.isPending} data-testid="report-content-save">
                                {draft?.id ? 'Save' : 'Create'}
                            </Button>
                        )}
                    </DialogFooter>
                </DialogContent>
            </Dialog>
            <ConfirmDialog />
        </Card>
    );
}
