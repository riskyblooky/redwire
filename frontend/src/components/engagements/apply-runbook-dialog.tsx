'use client';

/**
 * ApplyRunbookDialog — browse runbooks, preview their template tree, pick
 * which items to apply and (optionally) an existing test case to nest them
 * under, then apply.
 *
 * Selection is tree-aware: ticking or unticking an item does the same to
 * everything under it, and a child can still be picked on its own. An item
 * left out is skipped by the server and its chosen descendants attach to the
 * nearest chosen ancestor (else the chosen parent test case, else the top
 * level) — the tree flattens rather than pulling ancestors back in.
 */

import { useEffect, useMemo, useState } from 'react';
import { ChevronRight, GitBranch, Search } from 'lucide-react';
import { toast } from 'sonner';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Spinner } from '@/components/ui/spinner';
import { apiErrorMessage } from '@/lib/api';
import { useConfigurableTypes } from '@/lib/hooks/use-configurable-types';
import { useApplyRunbook, useRunbooks, type Runbook, type RunbookItem } from '@/lib/hooks/use-runbooks';
import { buildItemTree, toggleSubtree, type ItemNode } from '@/lib/runbook-tree';
import { useTestCases } from '@/lib/hooks/use-testcases';
import { cn, pluralize } from '@/lib/utils';

interface ApplyRunbookDialogProps {
    open: boolean;
    onOpenChange: (open: boolean) => void;
    engagementId: string;
    /** Preselect this test case as the parent (the row's "Apply runbook here"). */
    initialParentId?: string | null;
}

const TOP_LEVEL = '__top__';

export function ApplyRunbookDialog({ open, onOpenChange, engagementId, initialParentId }: ApplyRunbookDialogProps) {
    const applyRunbook = useApplyRunbook();
    // Only load the runbook catalogue and the parent candidates while open.
    const { data: runbooksList = [] } = useRunbooks(open);
    const { data: testcases = [] } = useTestCases(engagementId, open);
    const { data: runbookTypeConfigs = [] } = useConfigurableTypes('runbook');
    const [search, setSearch] = useState('');
    const [typeFilter, setTypeFilter] = useState('');
    const [preview, setPreview] = useState<Runbook | null>(null);
    const [selected, setSelected] = useState<Set<string>>(new Set());
    const [parentId, setParentId] = useState<string>(TOP_LEVEL);

    useEffect(() => {
        if (open) setParentId(initialParentId || TOP_LEVEL);
    }, [open, initialParentId]);
    // A newly previewed runbook starts with every item chosen.
    useEffect(() => {
        setSelected(new Set(preview?.items.map(i => i.id) ?? []));
    }, [preview]);

    const typeColors = useMemo(() => {
        const map: Record<string, string> = {};
        runbookTypeConfigs.forEach(t => { map[t.name] = t.color; });
        return map;
    }, [runbookTypeConfigs]);

    const filtered = useMemo(() => {
        const q = search.toLowerCase();
        return runbooksList.filter(r => {
            const matchesSearch = r.name.toLowerCase().includes(q) ||
                (r.description || '').toLowerCase().includes(q) ||
                (r.runbook_type || '').toLowerCase().includes(q);
            return matchesSearch && (!typeFilter || r.runbook_type === typeFilter);
        });
    }, [runbooksList, search, typeFilter]);

    // Parent candidates: the engagement's test cases in tree order, indented.
    const parentOptions = useMemo(() => {
        const ids = new Set(testcases.map(tc => tc.id));
        const byParent = new Map<string, typeof testcases>();
        for (const tc of testcases) {
            const key = tc.parent_id && ids.has(tc.parent_id) ? tc.parent_id : '';
            byParent.set(key, [...(byParent.get(key) ?? []), tc]);
        }
        const out: { id: string; label: string; depth: number }[] = [];
        const walk = (key: string, depth: number, seen: Set<string>) => {
            const kids = [...(byParent.get(key) ?? [])].sort((a, b) => a.title.localeCompare(b.title));
            for (const tc of kids) {
                if (seen.has(tc.id)) continue;
                seen.add(tc.id);
                out.push({ id: tc.id, label: tc.title, depth });
                walk(tc.id, depth + 1, seen);
            }
        };
        walk('', 0, new Set());
        return out;
    }, [testcases]);

    const close = (next: boolean) => {
        onOpenChange(next);
        if (!next) { setPreview(null); setSearch(''); setTypeFilter(''); }
    };

    const total = preview?.items.length ?? 0;
    const chosen = selected.size;
    const partial = chosen > 0 && chosen < total;

    const apply = async () => {
        if (!preview || chosen === 0) return;
        try {
            await applyRunbook.mutateAsync({
                runbookId: preview.id,
                engagementId,
                parentTestcaseId: parentId === TOP_LEVEL ? undefined : parentId,
                itemIds: partial ? [...selected] : undefined,
            });
            toast.success(`Runbook "${preview.name}" applied — ${chosen} ${pluralize(chosen, 'test case')} created`);
            close(false);
        } catch (err) {
            toast.error(apiErrorMessage(err, 'Failed to apply runbook'));
        }
    };

    return (
        <Dialog open={open} onOpenChange={close}>
            <DialogContent className="max-w-4xl">
                <DialogHeader>
                    <DialogTitle className="text-white flex items-center gap-2"><GitBranch className="h-5 w-5 text-primary" />Import Runbook</DialogTitle>
                    <DialogDescription>Browse runbooks, pick the items you want, then apply them as test cases.</DialogDescription>
                </DialogHeader>
                <div className="grid grid-cols-5 gap-4 min-h-[400px] max-h-[65vh]">
                    {/* Left panel: search + list */}
                    <div className="col-span-2 flex flex-col gap-3 overflow-hidden">
                        <div className="relative">
                            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-500" />
                            <Input placeholder="Search runbooks…" value={search} onChange={e => setSearch(e.target.value)}
                                className="pl-9 bg-slate-800/50 border-slate-700 text-sm" />
                        </div>
                        {runbookTypeConfigs.length > 0 && (
                            <Select value={typeFilter || 'all'} onValueChange={val => setTypeFilter(val === 'all' ? '' : val)}>
                                <SelectTrigger className="h-9 bg-slate-800/50 border-slate-700 text-sm">
                                    <SelectValue placeholder="All Types" />
                                </SelectTrigger>
                                <SelectContent>
                                    <SelectItem value="all">All Types</SelectItem>
                                    {runbookTypeConfigs.map(t => <SelectItem key={t.id} value={t.name}>{t.name}</SelectItem>)}
                                </SelectContent>
                            </Select>
                        )}
                        <div className="flex-1 overflow-y-auto space-y-1.5 pr-1">
                            {filtered.length === 0 ? (
                                <div className="text-center py-8 text-slate-500"><GitBranch className="h-10 w-10 mx-auto mb-2 opacity-20" /><p className="text-sm">{runbooksList.length === 0 ? 'No runbooks available' : 'No runbooks match'}</p></div>
                            ) : filtered.map(rb => {
                                const isSelected = preview?.id === rb.id;
                                const typeColor = rb.runbook_type ? (typeColors[rb.runbook_type] || '#a855f7') : null;
                                return (
                                    <button key={rb.id} onClick={() => setPreview(rb)}
                                        className={cn('w-full text-left px-3 py-2.5 rounded-lg border transition-all',
                                            isSelected ? 'border-primary/50 bg-primary/10' : 'border-slate-800 hover:border-slate-700 hover:bg-slate-800/40')}>
                                        <div className="flex items-center gap-2">
                                            <GitBranch className="h-3.5 w-3.5 text-primary shrink-0" />
                                            <span className="text-sm font-medium text-white truncate flex-1">{rb.name}</span>
                                            <Badge variant="secondary" className="text-[10px] shrink-0">{rb.items.length}</Badge>
                                        </div>
                                        <div className="flex items-center gap-2 mt-1">
                                            {rb.runbook_type && typeColor && (
                                                <Badge variant="outline" className="text-[10px] py-0 px-1.5" style={{ backgroundColor: `${typeColor}15`, color: typeColor, borderColor: `${typeColor}33` }}>
                                                    {rb.runbook_type}
                                                </Badge>
                                            )}
                                            {rb.description && <span className="text-[11px] text-slate-500 truncate">{rb.description}</span>}
                                        </div>
                                    </button>
                                );
                            })}
                        </div>
                    </div>

                    {/* Right panel: preview + selection */}
                    <div className="col-span-3 border-l border-slate-800 pl-4 flex flex-col overflow-hidden">
                        {!preview ? (
                            <div className="flex-1 flex items-center justify-center text-slate-500">
                                <div className="text-center">
                                    <GitBranch className="h-10 w-10 mx-auto mb-3 opacity-20" />
                                    <p className="text-sm">Select a runbook to preview</p>
                                </div>
                            </div>
                        ) : (
                            <>
                                <div className="mb-3">
                                    <h3 className="text-base font-semibold text-white">{preview.name}</h3>
                                    <div className="flex items-center gap-2 mt-1">
                                        {preview.runbook_type && (() => {
                                            const c = typeColors[preview.runbook_type] || '#a855f7';
                                            return <Badge variant="outline" className="text-[10px]" style={{ backgroundColor: `${c}15`, color: c, borderColor: `${c}33` }}>{preview.runbook_type}</Badge>;
                                        })()}
                                        <Badge variant="secondary" className="text-[10px]">{chosen} of {total} {pluralize(total, 'item')}</Badge>
                                        <div className="ml-auto flex gap-1">
                                            <Button size="sm" variant="ghost" className="h-6 px-2 text-[11px] text-slate-400 hover:text-white"
                                                onClick={() => setSelected(new Set(preview.items.map(i => i.id)))}>All</Button>
                                            <Button size="sm" variant="ghost" className="h-6 px-2 text-[11px] text-slate-400 hover:text-white"
                                                onClick={() => setSelected(new Set())}>None</Button>
                                        </div>
                                    </div>
                                    {preview.description && <p className="text-xs text-slate-400 mt-1.5">{preview.description}</p>}
                                </div>
                                <div className="flex-1 overflow-y-auto border border-slate-800 rounded-lg p-3 space-y-0.5">
                                    <RunbookItemChecklist items={preview.items} typeColors={typeColors} selected={selected}
                                        onToggle={id => setSelected(prev => toggleSubtree(preview.items, prev, id))} />
                                </div>
                                {partial && (
                                    <p className="text-[11px] text-muted-foreground mt-2">
                                        Items whose parent is left out move up to the nearest ticked item above them.
                                    </p>
                                )}
                                <div className="mt-3 flex items-end gap-3">
                                    <div className="flex-1 min-w-0">
                                        <span className="text-[10px] uppercase tracking-wider text-slate-500 font-medium">Add under</span>
                                        <Select value={parentId} onValueChange={setParentId}>
                                            <SelectTrigger className="h-9 mt-1 bg-slate-800/50 border-slate-700 text-sm" aria-label="Parent test case">
                                                <SelectValue />
                                            </SelectTrigger>
                                            <SelectContent className="max-h-72">
                                                <SelectItem value={TOP_LEVEL}>Top level</SelectItem>
                                                {parentOptions.map(o => (
                                                    <SelectItem key={o.id} value={o.id}>
                                                        <span style={{ paddingLeft: `${o.depth * 12}px` }}>{o.label}</span>
                                                    </SelectItem>
                                                ))}
                                            </SelectContent>
                                        </Select>
                                    </div>
                                    <Button className="bg-primary hover:bg-primary/90 text-white gap-2"
                                        disabled={applyRunbook.isPending || chosen === 0} onClick={apply}>
                                        {applyRunbook.isPending ? <Spinner /> : <GitBranch className="h-4 w-4" />}
                                        {partial ? `Apply ${chosen} ${pluralize(chosen, 'item')}` : 'Apply Runbook'}
                                    </Button>
                                </div>
                            </>
                        )}
                    </div>
                </div>
                <DialogFooter><Button variant="ghost" onClick={() => close(false)}>Cancel</Button></DialogFooter>
            </DialogContent>
        </Dialog>
    );
}

function RunbookItemChecklist({ items, typeColors, selected, onToggle }: {
    items: RunbookItem[];
    typeColors: Record<string, string>;
    selected: Set<string>;
    onToggle: (id: string) => void;
}) {
    const tree = useMemo(() => buildItemTree(items), [items]);

    const renderNodes = (nodes: ItemNode[], d: number) => (
        <div className="space-y-0.5">
            {nodes.map(item => {
                const catColor = typeColors[item.template?.category || ''] || '#06b6d4';
                const title = item.template?.title || 'Unknown template';
                return (
                    <div key={item.id}>
                        <label className="flex items-center gap-2 py-1.5 px-2 rounded-md hover:bg-slate-800/40 cursor-pointer"
                            style={{ paddingLeft: `${d * 20 + 8}px` }}>
                            <Checkbox checked={selected.has(item.id)} onCheckedChange={() => onToggle(item.id)}
                                aria-label={`Apply ${title}`} />
                            {item.children.length > 0 ? <ChevronRight className="h-3.5 w-3.5 text-slate-500" /> : <div className="w-3.5" />}
                            <span className={cn('text-sm', selected.has(item.id) ? 'text-white' : 'text-slate-500')}>{title}</span>
                            <Badge variant="outline" className="ml-auto text-[10px]" style={{ backgroundColor: `${catColor}15`, color: catColor, borderColor: `${catColor}33` }}>
                                {item.template?.category || '—'}
                            </Badge>
                        </label>
                        {item.children.length > 0 && renderNodes(item.children, d + 1)}
                    </div>
                );
            })}
        </div>
    );

    return <>{renderNodes(tree, 0)}</>;
}
