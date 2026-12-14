/**
 * tags/page.tsx — Tag Management Page
 *
 * CRUD interface for colour-coded tags, one tab per scope (finding, test
 * case and engagement tags; each kind is a separate list).
 *
 *  - Searchable tag table with colour swatch, name, live badge preview and
 *    a "Used by" column: how many findings / test cases / engagements carry
 *    the tag, counting only records the caller can see (GET /tags with
 *    `with_usage`). Each number opens that list filtered to the tag.
 *  - "Unused only" filter.
 *  - Create / edit dialogs (name, hex colour with 16 presets). A name that
 *    matches another tag of the scope ignoring case and separators is
 *    flagged; the backend refuses it (409), so the edit dialog offers a
 *    merge instead.
 *  - Possible-duplicates banner listing such groups with a merge action.
 *  - Merge into…: every record moves to the target tag, the source is
 *    deleted (POST /tags/{id}/merge).
 *  - Delete with a confirmation that states the visible usage.
 *  - Edit / merge / delete gated on `useGlobalPermission('manage_tags')`.
 *
 * Hooks: `useTagsWithUsage`, `useCreateTag`, `useUpdateTag`, `useDeleteTag`,
 * `useMergeTag`, `useGlobalPermission`, `useSeesEveryEngagement`.
 */
'use client';

import { useMemo, useState } from 'react';
import { useGlobalPermission } from '@/lib/hooks/use-permissions';
import {
    useTagsWithUsage, useCreateTag, useUpdateTag, useDeleteTag, useMergeTag, tagKey,
    type TagWithUsage, type TagEntityType,
} from '@/lib/hooks/use-tags';
import { useConfirmDialog, getErrorMessage } from '@/components/ui/confirm-dialog';
import { relevanceComparator } from '@/lib/search-relevance';
import { listFilterHref } from '@/lib/list-filters';
import { CountLink, useSeesEveryEngagement } from '@/components/ui/count-link';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { PageShell, PageHeader } from '@/components/layout/page-shell';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { ResultCount } from '@/components/ui/result-count';
import { Label } from '@/components/ui/label';
import { Badge } from '@/components/ui/badge';
import {
    Dialog,
    DialogContent,
    DialogFooter,
    DialogHeader,
    DialogTitle,
} from '@/components/ui/dialog';
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from '@/components/ui/select';
import {
    Table,
    TableBody,
    TableCell,
    TableHead,
    TableHeader,
    TableRow,
} from '@/components/ui/table';
import { toast } from 'sonner';
import {
    Tags as TagsIcon,
    Plus,
    Search,
    Pencil,
    Trash2,
    Bug,
    ShieldAlert,
    Palette,
    FlaskConical,
    Briefcase,
    Merge,
    AlertTriangle,
    type LucideIcon,
} from 'lucide-react';
import { Spinner } from '@/components/ui/spinner';

// ─── Color presets ───────────────────────────────────────────────
const COLOR_PRESETS = [
    { name: 'Red', value: '#ef4444' },
    { name: 'Orange', value: '#f97316' },
    { name: 'Amber', value: '#f59e0b' },
    { name: 'Yellow', value: '#eab308' },
    { name: 'Lime', value: '#84cc16' },
    { name: 'Emerald', value: '#10b981' },
    { name: 'Teal', value: '#14b8a6' },
    { name: 'Cyan', value: '#06b6d4' },
    { name: 'Blue', value: '#3b82f6' },
    { name: 'Indigo', value: '#6366f1' },
    { name: 'Violet', value: '#7c3aed' },
    { name: 'Purple', value: '#a855f7' },
    { name: 'Fuchsia', value: '#d946ef' },
    { name: 'Pink', value: '#ec4899' },
    { name: 'Rose', value: '#f43f5e' },
    { name: 'Slate', value: '#64748b' },
];

type TabKey = 'findings' | 'testcases' | 'engagements';

const TABS: { key: TabKey; type: TagEntityType; label: string; icon: LucideIcon; description: string }[] = [
    { key: 'findings', type: 'finding', label: 'Finding Tags', icon: Bug,
      description: 'Tags for categorizing and labeling findings across engagements' },
    { key: 'testcases', type: 'testcase', label: 'Test Case Tags', icon: FlaskConical,
      description: 'Tags for categorizing and labeling test cases across engagements' },
    { key: 'engagements', type: 'engagement', label: 'Engagement Tags', icon: Briefcase,
      description: 'Tags for categorizing engagements; a separate list from finding and test case tags' },
];

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** "3 findings, 1 test case" — the non-zero parts of a tag's usage. */
function usageSummary(t: TagWithUsage): string {
    const parts = [
        t.usage.findings ? plural(t.usage.findings, 'finding', 'findings') : null,
        t.usage.testcases ? plural(t.usage.testcases, 'test case', 'test cases') : null,
        t.usage.engagements ? plural(t.usage.engagements, 'engagement', 'engagements') : null,
    ].filter(Boolean);
    return parts.length ? parts.join(', ') : 'no records';
}

/** The other tags of ``tag``'s scope whose name matches ``name`` ignoring
 *  case and separators. */
function similarTags(tags: TagWithUsage[], name: string, type: TagEntityType, excludeId?: string): TagWithUsage[] {
    const key = tagKey(name);
    if (!key) return [];
    return tags.filter(t => t.entity_type === type && t.id !== excludeId && tagKey(t.name) === key);
}


// ═══════════════════════════════════════════════════════════════════
// Main Tags Page
// ═══════════════════════════════════════════════════════════════════
export default function TagsPage() {
    const canManage = useGlobalPermission('manage_tags');
    const seesEverything = useSeesEveryEngagement();
    // The engagements list shows proposed engagements only on request, and
    // the counts include them only for this permission (as the list does).
    const seesProposed = useGlobalPermission('view_all_engagements');

    const { data: tags = [], isLoading } = useTagsWithUsage();
    const createTag = useCreateTag();
    const updateTag = useUpdateTag();
    const deleteTag = useDeleteTag();
    const mergeTag = useMergeTag();

    // ── Tag scope (which tab) ──
    const [activeTab, setActiveTab] = useState<TabKey>('findings');
    const activeType = TABS.find(t => t.key === activeTab)!.type;
    const countByType = useMemo(() => ({
        finding: tags.filter(t => t.entity_type === 'finding').length,
        testcase: tags.filter(t => t.entity_type === 'testcase').length,
        engagement: tags.filter(t => t.entity_type === 'engagement').length,
    }), [tags]);

    // ── UI state ──
    const [search, setSearch] = useState('');
    const [unusedOnly, setUnusedOnly] = useState(false);
    const [isCreateOpen, setIsCreateOpen] = useState(false);
    const [editingTag, setEditingTag] = useState<TagWithUsage | null>(null);
    const [merging, setMerging] = useState<{ source: TagWithUsage; targetId: string } | null>(null);

    // ── Create form state ──
    const [newName, setNewName] = useState('');
    const [newColor, setNewColor] = useState('#3b82f6');

    // ── Edit form state ──
    const [editName, setEditName] = useState('');
    const [editColor, setEditColor] = useState('');

    const { confirm } = useConfirmDialog();

    // ── Filter tags ──
    const filteredTags = tags.filter(tag => {
        if (tag.entity_type !== activeType) return false;   // scope to the active tab
        if (unusedOnly && tag.usage.total > 0) return false;
        if (!search) return true;
        return tag.name.toLowerCase().includes(search.toLowerCase());
    }).sort(relevanceComparator(
        search,
        [tag => tag.name],
        (a, b) => a.name.localeCompare(b.name)
    ));

    // Groups of the active scope's tags that differ only in case / separators.
    const duplicateGroups = useMemo(() => {
        const groups = new Map<string, TagWithUsage[]>();
        for (const t of tags) {
            if (t.entity_type !== activeType) continue;
            const key = tagKey(t.name);
            groups.set(key, [...(groups.get(key) ?? []), t]);
        }
        return [...groups.values()].filter(g => g.length > 1);
    }, [tags, activeType]);
    const duplicateIds = new Set(duplicateGroups.flat().map(t => t.id));

    const createClash = similarTags(tags, newName, activeType)[0];
    const editClash = editingTag ? similarTags(tags, editName, editingTag.entity_type, editingTag.id)[0] : undefined;

    // ── Usage links ──
    const usageHref = (tag: TagWithUsage, kind: 'findings' | 'testcases' | 'engagements') => {
        if (kind === 'engagements') {
            return listFilterHref('engagements', { tag: [tag.id], ...(seesProposed ? { include_proposed: 'true' as const } : {}) });
        }
        return listFilterHref(kind, { tag: [tag.id] });
    };

    // ── Handlers ──
    const handleCreate = async () => {
        if (!newName.trim() || createClash) return;
        try {
            await createTag.mutateAsync({ name: newName.trim(), color: newColor, entity_type: activeType });
            toast.success('Tag created');
            setIsCreateOpen(false);
            setNewName('');
            setNewColor('#3b82f6');
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to create tag'));
        }
    };

    const handleUpdate = async () => {
        if (!editingTag || !editName.trim() || editClash) return;
        try {
            await updateTag.mutateAsync({ id: editingTag.id, name: editName.trim(), color: editColor });
            toast.success('Tag updated');
            setEditingTag(null);
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to update tag'));
        }
    };

    const handleDelete = async (tag: TagWithUsage) => {
        const used = tag.usage.total > 0
            ? `It is on ${usageSummary(tag)}${seesEverything ? '' : ' that you can see'}, and will be removed from them.`
            : `It isn't on any record${seesEverything ? '' : ' that you can see'}.`;
        const hidden = seesEverything ? '' : ' Records in engagements you can\'t view may also carry it; it is removed from those too.';
        const confirmed = await confirm({
            title: 'Delete Tag',
            description: `Delete "${tag.name}"? ${used}${hidden}`,
        });
        if (!confirmed) return;
        try {
            await deleteTag.mutateAsync(tag.id);
            toast.success('Tag deleted');
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to delete tag'));
        }
    };

    const openMerge = (source: TagWithUsage, targetId = '') => {
        setEditingTag(null);
        setMerging({ source, targetId });
    };

    const handleMerge = async () => {
        if (!merging?.targetId) return;
        const target = tags.find(t => t.id === merging.targetId);
        try {
            await mergeTag.mutateAsync({ id: merging.source.id, intoId: merging.targetId });
            toast.success(`Merged "${merging.source.name}" into "${target?.name ?? 'tag'}"`);
            setMerging(null);
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to merge tags'));
        }
    };

    const openEdit = (tag: TagWithUsage) => {
        setEditName(tag.name);
        setEditColor(tag.color || '#3b82f6');
        setEditingTag(tag);
    };

    const mergeTargets = merging
        ? tags.filter(t => t.entity_type === merging.source.entity_type && t.id !== merging.source.id)
            .sort((a, b) => a.name.localeCompare(b.name))
        : [];
    const mergeTarget = merging ? tags.find(t => t.id === merging.targetId) : undefined;

    return (
        <DashboardLayout>
            <PageShell width="wide">
                {/* Page Header */}
                <PageHeader icon={TagsIcon} title="Tags" actions={<>
                    {!canManage && (
                        <Badge variant="outline" className="bg-amber-500/10 text-amber-400 border-amber-500/20 gap-1.5">
                            <ShieldAlert className="h-3.5 w-3.5" />
                            View Only
                        </Badge>
                    )}
                </>} />

                {/* Tabs */}
                <Tabs value={activeTab} onValueChange={(v) => setActiveTab(v as TabKey)} className="space-y-4">
                    <TabsList className="bg-slate-800/50 border border-slate-700">
                        {TABS.map(({ key, type, label, icon: Icon }) => (
                            <TabsTrigger key={key} value={key} className="data-[state=active]:bg-primary/15 data-[state=active]:text-primary gap-2">
                                <Icon className="h-4 w-4" />
                                {label}
                                <Badge variant="secondary" className="ml-1 h-5 px-1.5 text-xs">{countByType[type]}</Badge>
                            </TabsTrigger>
                        ))}
                    </TabsList>

                    {TABS.map(({ key, label, description }) => (
                        <TabsContent key={key} value={key}>
                            <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                                <CardHeader>
                                    <div className="flex flex-wrap items-center justify-between gap-4">
                                        <div>
                                            <CardTitle className="text-white">{label}</CardTitle>
                                            <CardDescription>{description}</CardDescription>
                                        </div>
                                        <div className="flex flex-wrap items-center gap-3">
                                            <div className="relative">
                                                <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-500" />
                                                <Input
                                                    placeholder="Search tags…"
                                                    value={search}
                                                    onChange={e => setSearch(e.target.value)}
                                                    className="pl-10 w-64 bg-slate-800/50 border-slate-700"
                                                />
                                            </div>
                                            <Button
                                                variant="outline"
                                                size="sm"
                                                aria-pressed={unusedOnly}
                                                onClick={() => setUnusedOnly(v => !v)}
                                                className={unusedOnly ? 'border-primary/50 bg-primary/15 text-primary' : 'border-slate-700 text-slate-400'}
                                            >
                                                Unused only
                                            </Button>
                                            <ResultCount count={filteredTags.length} noun="tag" />
                                            {canManage && (
                                                <Button
                                                    onClick={() => setIsCreateOpen(true)}
                                                    className="bg-primary hover:bg-primary/90 text-white gap-2"
                                                >
                                                    <Plus className="h-4 w-4" />
                                                    New Tag
                                                </Button>
                                            )}
                                        </div>
                                    </div>
                                </CardHeader>
                                <CardContent className="space-y-4">
                                    {duplicateGroups.length > 0 && (
                                        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-sm">
                                            <div className="flex items-center gap-2 font-medium text-amber-400">
                                                <AlertTriangle className="h-4 w-4" />
                                                Possible duplicates: these names differ only in case or separators
                                            </div>
                                            <ul className="mt-2 space-y-1.5">
                                                {duplicateGroups.map(group => {
                                                    // Suggest merging the less-used ones into the most-used.
                                                    const [keep, ...rest] = [...group].sort((a, b) => b.usage.total - a.usage.total);
                                                    return (
                                                        <li key={keep.id} className="flex flex-wrap items-center gap-2 text-slate-300">
                                                            {group.map(t => (
                                                                <span key={t.id} className="font-mono">&quot;{t.name}&quot; <span className="text-muted-foreground">({t.usage.total})</span></span>
                                                            ))}
                                                            {canManage && rest.map(t => (
                                                                <Button key={t.id} size="sm" variant="outline"
                                                                    className="h-7 gap-1.5 border-slate-700 text-xs"
                                                                    onClick={() => openMerge(t, keep.id)}>
                                                                    <Merge className="h-3.5 w-3.5" />
                                                                    Merge &quot;{t.name}&quot; into &quot;{keep.name}&quot;
                                                                </Button>
                                                            ))}
                                                        </li>
                                                    );
                                                })}
                                            </ul>
                                        </div>
                                    )}
                                    {isLoading ? (
                                        <div className="flex items-center justify-center py-12">
                                            <Spinner size="lg" className="text-slate-500" />
                                        </div>
                                    ) : filteredTags.length === 0 ? (
                                        <div className="text-center py-12 text-slate-500">
                                            {search || unusedOnly ? 'No tags match your filters' : 'No tags yet'}
                                        </div>
                                    ) : (
                                        <div className="rounded-lg border border-slate-800 overflow-x-auto">
                                            <Table>
                                                <TableHeader>
                                                    <TableRow className="border-slate-800 hover:bg-transparent">
                                                        <TableHead className="text-slate-400 w-16">Color</TableHead>
                                                        <TableHead className="text-slate-400">Name</TableHead>
                                                        <TableHead className="text-slate-400 w-48">Preview</TableHead>
                                                        <TableHead className="text-slate-400"
                                                            title={seesEverything ? undefined : 'Counts only records in engagements you can view'}>
                                                            Used by
                                                        </TableHead>
                                                        {canManage && (
                                                            <TableHead className="text-slate-400 w-36 text-right">Actions</TableHead>
                                                        )}
                                                    </TableRow>
                                                </TableHeader>
                                                <TableBody>
                                                    {filteredTags.map(tag => (
                                                        <TableRow key={tag.id} className="border-slate-800 hover:bg-slate-800/30">
                                                            <TableCell>
                                                                <div
                                                                    className="h-6 w-6 rounded-full border border-slate-600"
                                                                    style={{ backgroundColor: tag.color || '#64748b' }}
                                                                />
                                                            </TableCell>
                                                            <TableCell className="font-medium text-white">
                                                                <span className="inline-flex items-center gap-1.5">
                                                                    {tag.name}
                                                                    {duplicateIds.has(tag.id) && (
                                                                        <AlertTriangle className="h-3.5 w-3.5 text-amber-400" aria-label="Possible duplicate" />
                                                                    )}
                                                                </span>
                                                            </TableCell>
                                                            <TableCell>
                                                                <Badge
                                                                    variant="outline"
                                                                    className="text-xs border-none"
                                                                    style={{
                                                                        backgroundColor: `${tag.color || '#64748b'}20`,
                                                                        color: tag.color || '#64748b',
                                                                    }}
                                                                >
                                                                    {tag.name}
                                                                </Badge>
                                                            </TableCell>
                                                            <TableCell className="text-sm text-slate-300">
                                                                <UsageCell tag={tag} href={(kind) => usageHref(tag, kind)} />
                                                            </TableCell>
                                                            {canManage && (
                                                                <TableCell className="text-right">
                                                                    <div className="flex items-center justify-end gap-1">
                                                                        <Button aria-label="Edit" title="Edit"
                                                                            size="icon"
                                                                            variant="ghost"
                                                                            className="h-8 w-8 text-slate-400 hover:text-white"
                                                                            onClick={() => openEdit(tag)}
                                                                        >
                                                                            <Pencil className="h-3.5 w-3.5" />
                                                                        </Button>
                                                                        <Button aria-label="Merge into…" title="Merge into…"
                                                                            size="icon"
                                                                            variant="ghost"
                                                                            className="h-8 w-8 text-slate-400 hover:text-white"
                                                                            onClick={() => openMerge(tag)}
                                                                        >
                                                                            <Merge className="h-3.5 w-3.5" />
                                                                        </Button>
                                                                        <Button aria-label="Delete" title="Delete"
                                                                            size="icon"
                                                                            variant="ghost"
                                                                            className="h-8 w-8 text-red-400 hover:text-red-300 hover:bg-red-500/10"
                                                                            onClick={() => handleDelete(tag)}
                                                                        >
                                                                            <Trash2 className="h-3.5 w-3.5" />
                                                                        </Button>
                                                                    </div>
                                                                </TableCell>
                                                            )}
                                                        </TableRow>
                                                    ))}
                                                </TableBody>
                                            </Table>
                                        </div>
                                    )}
                                </CardContent>
                            </Card>
                        </TabsContent>
                    ))}
                </Tabs>
            </PageShell>

            {/* ─── Create Dialog ─── */}
            <Dialog open={isCreateOpen} onOpenChange={setIsCreateOpen}>
                <DialogContent className="bg-slate-900 border-slate-800 max-w-md">
                    <DialogHeader>
                        <DialogTitle className="text-white flex items-center gap-2">
                            <Plus className="h-5 w-5 text-primary" />
                            Create Tag
                        </DialogTitle>
                    </DialogHeader>
                    <div className="space-y-4 py-2">
                        <div className="space-y-2">
                            <Label className="text-slate-300">Name</Label>
                            <Input
                                value={newName}
                                onChange={e => setNewName(e.target.value)}
                                placeholder="e.g. SQL Injection, OWASP Top 10..."
                                className="bg-slate-800 border-slate-700"
                                onKeyDown={e => e.key === 'Enter' && handleCreate()}
                            />
                            {createClash && (
                                <p className="flex items-start gap-1.5 text-xs text-amber-400">
                                    <AlertTriangle className="h-3.5 w-3.5 mt-0.5 shrink-0" />
                                    <span>This is the existing tag &quot;{createClash.name}&quot; (names are compared ignoring case and separators). Use that one.</span>
                                </p>
                            )}
                        </div>
                        <ColorField value={newColor} onChange={setNewColor} preview={newName} />
                    </div>
                    <DialogFooter>
                        <Button variant="ghost" onClick={() => setIsCreateOpen(false)} className="text-slate-400">
                            Cancel
                        </Button>
                        <Button type="submit"
                            onClick={handleCreate}
                            disabled={!newName.trim() || !!createClash || createTag.isPending}
                            className="bg-primary hover:bg-primary/90 text-white"
                        >
                            {createTag.isPending && <Spinner className="mr-2" />}
                            Create Tag
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>

            {/* ─── Edit Dialog ─── */}
            <Dialog open={!!editingTag} onOpenChange={(open) => !open && setEditingTag(null)}>
                <DialogContent className="bg-slate-900 border-slate-800 max-w-md">
                    <DialogHeader>
                        <DialogTitle className="text-white flex items-center gap-2">
                            <Pencil className="h-5 w-5 text-primary" />
                            Edit Tag
                        </DialogTitle>
                    </DialogHeader>
                    <div className="space-y-4 py-2">
                        <div className="space-y-2">
                            <Label className="text-slate-300">Name</Label>
                            <Input
                                value={editName}
                                onChange={e => setEditName(e.target.value)}
                                className="bg-slate-800 border-slate-700"
                                onKeyDown={e => e.key === 'Enter' && handleUpdate()}
                            />
                            {editingTag && editClash && (
                                <div className="flex items-start gap-1.5 text-xs text-amber-400">
                                    <AlertTriangle className="h-3.5 w-3.5 mt-0.5 shrink-0" />
                                    <div className="space-y-1.5">
                                        <p>That is the existing tag &quot;{editClash.name}&quot; (names are compared ignoring case and separators).</p>
                                        <Button size="sm" variant="outline" className="h-7 gap-1.5 border-slate-700 text-xs"
                                            onClick={() => openMerge(editingTag, editClash.id)}>
                                            <Merge className="h-3.5 w-3.5" />
                                            Merge &quot;{editingTag.name}&quot; into &quot;{editClash.name}&quot; instead
                                        </Button>
                                    </div>
                                </div>
                            )}
                        </div>
                        <ColorField value={editColor} onChange={setEditColor} preview={editName} />
                    </div>
                    <DialogFooter>
                        <Button variant="ghost" onClick={() => setEditingTag(null)} className="text-slate-400">
                            Cancel
                        </Button>
                        <Button type="submit"
                            onClick={handleUpdate}
                            disabled={!editName.trim() || !!editClash || updateTag.isPending}
                            className="bg-primary hover:bg-primary/90 text-white"
                        >
                            {updateTag.isPending && <Spinner className="mr-2" />}
                            Save Changes
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>

            {/* ─── Merge Dialog ─── */}
            <Dialog open={!!merging} onOpenChange={(open) => !open && setMerging(null)}>
                <DialogContent className="bg-slate-900 border-slate-800 max-w-md">
                    <DialogHeader>
                        <DialogTitle className="text-white flex items-center gap-2">
                            <Merge className="h-5 w-5 text-primary" />
                            Merge Tag
                        </DialogTitle>
                    </DialogHeader>
                    {merging && (
                        <div className="space-y-4 py-2 text-sm text-slate-300">
                            <p>
                                Every record tagged &quot;{merging.source.name}&quot; is tagged with the tag you pick
                                instead, and &quot;{merging.source.name}&quot; is deleted. This can&apos;t be undone.
                            </p>
                            <div className="space-y-2">
                                <Label className="text-slate-300">Merge into</Label>
                                {mergeTargets.length === 0 ? (
                                    <p className="text-xs text-muted-foreground">No other tag of this kind to merge into.</p>
                                ) : (
                                    <Select value={merging.targetId} onValueChange={(v) => setMerging({ ...merging, targetId: v })}>
                                        <SelectTrigger className="bg-slate-800 border-slate-700"><SelectValue placeholder="Pick a tag…" /></SelectTrigger>
                                        <SelectContent className="bg-slate-900 border-slate-800 text-slate-200">
                                            {mergeTargets.map(t => (
                                                <SelectItem key={t.id} value={t.id}>{t.name}</SelectItem>
                                            ))}
                                        </SelectContent>
                                    </Select>
                                )}
                            </div>
                            <p className="text-xs text-muted-foreground">
                                &quot;{merging.source.name}&quot; is on {usageSummary(merging.source)}
                                {seesEverything ? '.' : ' that you can see. Records in engagements you can\'t view move too.'}
                                {mergeTarget && ` Records that already carry "${mergeTarget.name}" keep it once.`}
                            </p>
                        </div>
                    )}
                    <DialogFooter>
                        <Button variant="ghost" onClick={() => setMerging(null)} className="text-slate-400">
                            Cancel
                        </Button>
                        <Button type="submit"
                            onClick={handleMerge}
                            disabled={!merging?.targetId || mergeTag.isPending}
                            className="bg-primary hover:bg-primary/90 text-white"
                        >
                            {mergeTag.isPending && <Spinner className="mr-2" />}
                            Merge
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>
        </DashboardLayout>
    );
}


// ─── Used-by cell: each count opens its list filtered to the tag ───
function UsageCell({ tag, href }: {
    tag: TagWithUsage;
    href: (kind: 'findings' | 'testcases' | 'engagements') => string;
}) {
    const parts = ([
        ['findings', tag.usage.findings, 'finding', 'findings'],
        ['testcases', tag.usage.testcases, 'test case', 'test cases'],
        ['engagements', tag.usage.engagements, 'engagement', 'engagements'],
    ] as const).filter(([, n]) => n > 0);
    if (parts.length === 0) return <span className="text-muted-foreground">Unused</span>;
    return (
        <span className="flex flex-wrap gap-x-3 gap-y-1">
            {parts.map(([kind, n, one, many]) => (
                <CountLink key={kind} href={href(kind)} title={`Open the ${many} tagged "${tag.name}"`}>
                    {plural(n, one, many)}
                </CountLink>
            ))}
        </span>
    );
}


// ─── Colour picker with presets and a live badge preview ───
function ColorField({ value, onChange, preview }: { value: string; onChange: (v: string) => void; preview: string }) {
    return (
        <div className="space-y-2">
            <Label className="text-slate-300 flex items-center gap-2">
                <Palette className="h-4 w-4" />
                Color
            </Label>
            <div className="flex items-center gap-3">
                <input
                    type="color"
                    value={value}
                    onChange={e => onChange(e.target.value)}
                    className="h-10 w-10 rounded cursor-pointer border border-slate-600 bg-transparent"
                />
                <Input
                    value={value}
                    onChange={e => onChange(e.target.value)}
                    placeholder="#3b82f6"
                    className="bg-slate-800 border-slate-700 font-mono text-sm w-28"
                />
                <Badge
                    variant="outline"
                    className="text-xs border-none ml-auto"
                    style={{
                        backgroundColor: `${value}20`,
                        color: value,
                    }}
                >
                    {preview || 'Preview'}
                </Badge>
            </div>
            <div className="flex flex-wrap gap-1.5 pt-1">
                {COLOR_PRESETS.map(preset => (
                    <button
                        key={preset.value}
                        type="button"
                        onClick={() => onChange(preset.value)}
                        className={`h-6 w-6 rounded-full border-2 transition-all hover:scale-110 ${value === preset.value ? 'border-white scale-110' : 'border-transparent'
                            }`}
                        style={{ backgroundColor: preset.value }}
                        title={preset.name}
                    />
                ))}
            </div>
        </div>
    );
}
