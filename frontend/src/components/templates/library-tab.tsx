'use client';

/**
 * One template library on /templates (finding templates, test case
 * templates, runbooks): search, filters, sortable table, the Draft →
 * Submitted → Published ↔ Archived workflow actions, the reject dialog and
 * paging. The three libraries differ only in the LibraryConfig handed in;
 * their tables were three hand-kept copies before (fable_review 4.9 #4).
 *
 * List state lives in the URL under the library's prefix (ft_, tc_, rb_).
 */

import { useEffect, useRef, useState, type ComponentType, type ReactNode } from 'react';
import { useRouter } from 'next/navigation';
import { toast } from 'sonner';
import {
    AlertTriangle, Archive, History, ArchiveRestore, ArrowDown, ArrowUp, Check, ChevronsUpDown,
    Pencil, Plus, Search, Send, SlidersHorizontal, Trash2, Undo2, X,
} from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { useConfirmDialog, getErrorMessage } from '@/components/ui/confirm-dialog';
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { ListPagination } from '@/components/ui/list-pagination';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { TableRowsSkeleton } from '@/components/ui/skeletons';
import { LoadSwap } from '@/components/ui/load-swap';
import { useExpectedRows } from '@/lib/hooks/use-expected-rows';
import { Switch } from '@/components/ui/switch';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { Textarea } from '@/components/ui/textarea';
import { TemplateStatusBadge } from '@/components/templates/template-status-badge';
import { TemplateHistoryDialog } from '@/components/templates/template-history-dialog';
import { TemplateUsageDialog } from '@/components/templates/template-usage-dialog';
import { TemplateTransferControls } from '@/components/templates/template-transfer';
import { Checkbox } from '@/components/ui/checkbox';
import { useDebounce } from '@/lib/hooks/use-debounce';
import { useListParams } from '@/lib/hooks/use-list-params';
import { useListPaging } from '@/lib/hooks/use-list-paging';
import { LIST_ROW_CAPS } from '@/lib/list-row-caps';
import { useTemplateWorkflow } from '@/lib/hooks/use-template-workflow';
import { type ParamSpec } from '@/lib/list-params';
import { TEMPLATE_STATUS_ORDER, type TemplateLibrary } from '@/lib/template-status';
import type { TemplateStatus } from '@/lib/types';
import { cn, parseUTCDate } from '@/lib/utils';
import { useAuthStore } from '@/stores/auth-store';
import { formatDate } from '@/lib/dates';
import { typeBadgeStyle } from '@/lib/type-style';
import { QueryError } from '@/components/ui/query-error';

/** What every library row has. */
export interface LibraryItem {
    id: string;
    status: TemplateStatus;
    created_by?: string | null;
    review_note?: string | null;
    usage_count?: number | null;
    updated_at?: string | null;
}

type WorkflowArgs = { id: string; review_note?: string; expected_updated_at?: string };
type WorkflowMutation = { mutateAsync: (a: WorkflowArgs) => Promise<unknown>; isPending: boolean };
type DeleteMutation = { mutateAsync: (id: string) => Promise<unknown> };

/** Query parameters a library's paged hook receives. */
export interface LibraryQuery {
    q: string;
    group: string;
    status: 'ALL' | TemplateStatus;
    mine_only: boolean;
    sort_by: string;
    sort_order: 'asc' | 'desc';
    page: number;      // 1-based, like every paged hook
    pageSize: number;
    /** Never applied and no record made from it. */
    unused: boolean;
    /** Not updated in the last 12 months. */
    stale: boolean;
}

/** The fixed part of a library, defined once at module level. */
export interface LibraryConfig<T extends LibraryItem> {
    library: TemplateLibrary;
    /** URL param prefix. */
    prefix: string;
    /** /templates/<segment>/<id>/edit */
    segment: string;
    title: string;
    description: string;
    icon: ComponentType<{ className?: string }>;
    /** "template" / "runbook": confirms and the reject dialog. */
    noun: string;
    /** "Finding template" / "Runbook": delete confirm + toast. */
    kind: string;
    emptyText: string;
    newLabel: string;
    searchPlaceholder: string;
    /** The name column: sort key and value. */
    nameKey: string;
    nameLabel: string;
    name: (item: T) => string;
    /** The grouping column (category / runbook type): sort key, label, value. */
    groupKey: string;
    groupLabel: string;
    groupValue: (item: T) => string | null | undefined;
    /** Group filter value meaning "all" ('all' for categories, '' for types). */
    groupAll: string;
    rowIcon?: ReactNode;
    extraColumn?: { header: string; className?: string; cell: (item: T) => ReactNode };
    usePaged: (q: LibraryQuery) => {
        data?: { items: T[]; total: number }; isLoading: boolean; isFetching: boolean;
        isError: boolean; error: unknown; refetch: () => unknown;
    };
    useSubmit: () => WorkflowMutation;
    useWithdraw: () => WorkflowMutation;
    useApprove: () => WorkflowMutation;
    useReject: () => WorkflowMutation;
    useUnpublish: () => WorkflowMutation;
    useArchive: () => WorkflowMutation;
    useUnarchive: () => WorkflowMutation;
    useDelete: () => DeleteMutation;
}

const STATUS_FILTERS = ['ALL', ...TEMPLATE_STATUS_ORDER] as const;

export const libraryListSpec = <S extends readonly string[]>(sorts: S, groupDefault: string) => ({
    q: { kind: 'string' },
    mine: { kind: 'enum', values: ['0', '1'], default: '0' },
    unused: { kind: 'enum', values: ['0', '1'], default: '0' },
    stale: { kind: 'enum', values: ['0', '1'], default: '0' },
    status: { kind: 'enum', values: STATUS_FILTERS, default: 'ALL' },
    cat: { kind: 'string', default: groupDefault },
    sort: { kind: 'enum', values: sorts, default: sorts[0] },
    dir: { kind: 'enum', values: ['asc', 'desc'], default: 'asc' },
    page: { kind: 'int', default: 1, min: 1 },
    size: { kind: 'int', default: 25, min: 1, max: 500 },
}) satisfies ParamSpec;

/** One library list's URL state plus its search box (typed locally, written
 *  to the URL after a pause). */
function useLibraryList<S extends ReturnType<typeof libraryListSpec>>(prefix: string, spec: S) {
    const [p, set] = useListParams(spec, prefix);
    const [search, setSearch] = useState(p.q);
    const debounced = useDebounce(search, 300);
    useEffect(() => { if (debounced !== p.q) set({ q: debounced } as never); }, [debounced]); // eslint-disable-line react-hooks/exhaustive-deps
    useEffect(() => { setSearch(p.q); }, [p.q]);
    return { p, set, search: [search, setSearch] as const };
}

const iconButton = 'h-8 w-8 text-slate-400';

// Measured heights (px) of the loaded table, for its skeleton: a row, the
// header row, and the empty state (no rows).
const LIB_ROW_H = 65;
const LIB_HEAD_H = 48;
const LIB_EMPTY_H = 208;

export function LibraryTab<T extends LibraryItem>({
    config: c, spec, canManage, canDelete, groupOptions, groupColor, onView,
}: {
    config: LibraryConfig<T>;
    spec: ReturnType<typeof libraryListSpec>;
    /** The library's manage permission (review, publish, archive, edit published). */
    canManage: boolean;
    /** Delete beyond one's own drafts (runbooks have their own permission). */
    canDelete: boolean;
    groupOptions: string[];
    /** Configured colour for a group value (`useTypeColor`); unmatched values fall back to slate. */
    groupColor: (name: string | null | undefined) => string | undefined;
    onView: (item: T) => void;
}) {
    const router = useRouter();
    const { user } = useAuthStore();
    const workflow = useTemplateWorkflow();
    const reviewed = workflow.require_review[c.library];
    const { confirm, ConfirmDialog } = useConfirmDialog();

    const list = useLibraryList(c.prefix, spec);
    const { p, set } = list;
    const [search, setSearch] = list.search;
    const status = p.status as 'ALL' | TemplateStatus;
    const unusedOnly = p.unused === '1';
    const staleOnly = p.stale === '1';
    const [filtersOpen, setFiltersOpen] = useState(() => status !== 'ALL' || p.cat !== c.groupAll || unusedOnly || staleOnly);
    const activeFilters = (status !== 'ALL' ? 1 : 0) + (p.cat !== c.groupAll ? 1 : 0) + (unusedOnly ? 1 : 0) + (staleOnly ? 1 : 0);
    // "Where used" (finding / test case templates) and revision history dialogs.
    const [usageOf, setUsageOf] = useState<T | null>(null);
    const [historyOf, setHistoryOf] = useState<T | null>(null);
    // Where used: findings / test cases from a template, test cases from a runbook.
    const usageKind = c.library;
    const mineOnly = p.mine === '1';

    const paging = useListPaging({
        maxRows: LIST_ROW_CAPS.templateLibrary.max,
        page: p.page, size: p.size, setPage: (n) => set({ page: n } as never), setSize: (n) => set({ size: n } as never), resetKey: p,
    });
    const paged = c.usePaged({
        q: p.q, group: p.cat, status, mine_only: mineOnly, sort_by: p.sort, sort_order: p.dir as 'asc' | 'desc',
        // Infinite mode: the window from the top, as one "page".
        page: paging.infinite ? 1 : p.page, pageSize: paging.request.limit, unused: unusedOnly, stale: staleOnly,
    });
    const items = paged.data?.items ?? [];
    // Skeleton rows: the count / total / row height this list showed last time.
    const bodyRef = useRef<HTMLTableSectionElement>(null);
    const expected = useExpectedRows(`templates_${c.library}`, {
        cap: paging.request.limit, fallback: 10,
        rendered: paged.isLoading || paged.isError ? undefined : items.length, total: paged.data?.total, bodyRef,
    });
    // Rows ticked for "Export selected" (kept across pages and filters).
    const [selected, setSelected] = useState<Set<string>>(() => new Set());
    const toggleSelected = (ids: string[], on: boolean) => setSelected(prev => {
        const next = new Set(prev);
        ids.forEach(id => (on ? next.add(id) : next.delete(id)));
        return next;
    });
    const allOnPage = items.length > 0 && items.every(i => selected.has(i.id));

    const submit = c.useSubmit();
    const withdraw = c.useWithdraw();
    const approve = c.useApprove();
    const reject = c.useReject();
    const unpublish = c.useUnpublish();
    const archive = c.useArchive();
    const unarchive = c.useUnarchive();
    const remove = c.useDelete();
    const [rejecting, setRejecting] = useState<T | null>(null);
    const [rejectNote, setRejectNote] = useState('');

    const Noun = c.noun[0].toUpperCase() + c.noun.slice(1);

    /** Confirm (when asked), run, toast. */
    const act = async (opts: {
        confirm?: { title: string; description: string; confirmLabel: string; variant: 'warning' | 'destructive' };
        run: () => Promise<unknown>;
        ok: string;
        failed: string;
    }) => {
        if (opts.confirm && !(await confirm(opts.confirm))) return;
        try {
            await opts.run();
            toast.success(opts.ok);
        } catch (err) {
            toast.error(getErrorMessage(err, opts.failed));
        }
    };

    const onSubmit = (item: T) => act({
        confirm: {
            title: reviewed ? 'Submit for Review' : 'Publish',
            description: reviewed
                ? `Submit "${c.name(item)}" for review? Once submitted you will not be able to edit it until a reviewer rejects it back to draft.`
                : `Publish "${c.name(item)}"? Review is off for this library, so it goes live for everyone straight away.`,
            confirmLabel: reviewed ? 'Submit' : 'Publish',
            variant: 'warning',
        },
        run: () => submit.mutateAsync({ id: item.id }),
        ok: reviewed ? 'Submitted for review' : 'Published',
        failed: 'Failed to submit',
    });
    const onWithdraw = (item: T) => act({
        run: () => withdraw.mutateAsync({ id: item.id }), ok: 'Submission withdrawn', failed: 'Failed to withdraw',
    });
    const onApprove = (item: T) => act({
        confirm: {
            title: `Publish ${Noun}`,
            description: `Publish "${c.name(item)}" to the shared library? It will become visible to all users.`,
            confirmLabel: 'Publish',
            variant: 'warning',
        },
        run: () => approve.mutateAsync({ id: item.id, expected_updated_at: item.updated_at ?? undefined }),
        ok: `${Noun} published`,
        failed: 'Failed to publish',
    });
    const onUnpublish = (item: T) => act({
        confirm: {
            title: `Unpublish ${Noun}`,
            description: `Unpublish "${c.name(item)}"? Other users will no longer see it. If you didn't create it, it goes back to the review queue (its author and managers can see it there).`,
            confirmLabel: 'Unpublish',
            variant: 'warning',
        },
        run: () => unpublish.mutateAsync({ id: item.id }),
        ok: `${Noun} unpublished`,
        failed: 'Failed to unpublish',
    });
    const onArchive = (item: T, archived: boolean) => act({
        confirm: archived ? {
            title: `Archive ${Noun}`,
            description: `Archive "${c.name(item)}"? It disappears from pickers and the default list; anything already made from it keeps working. You can unarchive it later.`,
            confirmLabel: 'Archive',
            variant: 'warning',
        } : undefined,
        run: () => (archived ? archive : unarchive).mutateAsync({ id: item.id }),
        ok: archived ? `${Noun} archived` : `${Noun} restored`,
        failed: archived ? 'Failed to archive' : 'Failed to unarchive',
    });
    const onDelete = (item: T) => act({
        confirm: {
            title: `Delete ${c.kind.replace(/\b\w/g, ch => ch.toUpperCase())}`,
            description: `Are you sure you want to delete "${c.name(item)}"? This action cannot be undone.`,
            confirmLabel: 'Delete',
            variant: 'destructive',
        },
        run: () => remove.mutateAsync(item.id),
        ok: `${c.kind} deleted`,
        failed: `Failed to delete ${c.noun}`,
    });
    const closeReject = () => { setRejecting(null); setRejectNote(''); };
    const onConfirmReject = async () => {
        const note = rejectNote.trim();
        if (!rejecting || !note) return;
        try {
            await reject.mutateAsync({ id: rejecting.id, review_note: note });
            toast.success('Submission rejected');
            closeReject();
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to reject'));
        }
    };

    const columns = [
        { key: c.nameKey, label: c.nameLabel, className: '' },
        { key: 'status', label: 'Status', className: 'w-28' },
        { key: c.groupKey, label: c.groupLabel, className: '' },
        { key: 'usage_count', label: 'Used', className: 'w-20' },
        { key: 'updated_at', label: 'Updated', className: 'hidden lg:table-cell w-32' },
    ];
    const toggleSort = (key: string) => set({ sort: key, dir: p.sort === key && p.dir === 'asc' ? 'desc' : 'asc' } as never);
    const hasFilters = !!search || mineOnly || activeFilters > 0;
    const Icon = c.icon;

    return (
        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
            <CardHeader>
                <div className="flex items-center justify-between gap-4">
                    <div>
                        <CardTitle className="text-white">{c.title}</CardTitle>
                        <CardDescription>{c.description}</CardDescription>
                    </div>
                    <div className="flex items-center gap-3 flex-wrap justify-end">
                        <div className="relative">
                            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-500" />
                            <Input placeholder={c.searchPlaceholder} value={search} onChange={e => setSearch(e.target.value)}
                                aria-label={`Search ${c.title.toLowerCase()}`}
                                className="pl-9 w-72 bg-slate-800/50 border-slate-700" />
                        </div>
                        <label className="flex items-center gap-2 text-sm text-slate-300 select-none cursor-pointer">
                            <Switch checked={mineOnly} onCheckedChange={v => set({ mine: v ? '1' : '0' } as never)} />
                            Mine only
                        </label>
                        <Button variant="outline"
                            className="border-slate-700 bg-slate-800/50 text-slate-300 hover:bg-slate-800 hover:text-white gap-2 relative"
                            onClick={() => setFiltersOpen(o => !o)}>
                            <SlidersHorizontal className="h-4 w-4" />
                            Filters
                            {activeFilters > 0 && (
                                <Badge variant="secondary" className="h-5 px-1.5 text-[10px] bg-purple-500/20 text-purple-400 border-purple-500/30">
                                    {activeFilters}
                                </Badge>
                            )}
                        </Button>
                        <TemplateTransferControls type={c.library} selectedIds={[...selected]}
                            onExported={() => setSelected(new Set())}
                            filters={{
                                q: p.q || undefined,
                                status: status === 'ALL' ? undefined : status,
                                mine: mineOnly,
                                unused: unusedOnly || undefined,
                                stale: staleOnly || undefined,
                                ...(c.library === 'runbook'
                                    ? { runbook_type: p.cat || undefined }
                                    : { category: p.cat && p.cat !== c.groupAll ? [p.cat] : undefined }),
                            }} />
                        <Button className="bg-primary hover:bg-primary/90 text-white gap-2"
                            onClick={() => router.push(`/templates/${c.segment}/new/edit`)}>
                            <Plus className="h-4 w-4" /> {c.newLabel}
                        </Button>
                    </div>
                </div>
                {filtersOpen && (
                    <div className="mt-4 pt-4 border-t border-slate-800 flex flex-wrap items-center gap-x-6 gap-y-3">
                        <div className="flex items-center gap-2">
                            <span className="text-[10px] text-slate-500 uppercase tracking-wider font-medium">Status</span>
                            <div className="flex items-center gap-1">
                                {STATUS_FILTERS.map(s => {
                                    const active = status === s;
                                    return (
                                        <button key={s} type="button" aria-pressed={active}
                                            onClick={() => set({ status: s } as never)}
                                            className={cn(
                                                'h-7 px-2.5 rounded-md text-xs border transition-colors flex items-center gap-1.5',
                                                active
                                                    ? 'bg-primary/15 border-primary/40 text-primary'
                                                    : 'bg-slate-800/40 border-slate-700 text-slate-400 hover:text-slate-200 hover:bg-slate-800',
                                            )}>
                                            {s === 'ALL' ? 'All' : workflow.statuses[s].label}
                                        </button>
                                    );
                                })}
                            </div>
                        </div>
                        {groupOptions.length > 0 && (
                            <div className="flex items-center gap-2">
                                <span className="text-[10px] text-slate-500 uppercase tracking-wider font-medium">{c.groupLabel}</span>
                                <Select value={p.cat || 'all'} onValueChange={v => set({ cat: v === 'all' ? c.groupAll : v } as never)}>
                                    <SelectTrigger className="h-8 w-48 bg-slate-800/50 border-slate-700 text-sm">
                                        <SelectValue placeholder={`All ${c.groupLabel.toLowerCase()}s`} />
                                    </SelectTrigger>
                                    <SelectContent>
                                        <SelectItem value="all">All {c.groupLabel.toLowerCase()}s</SelectItem>
                                        {groupOptions.map(g => <SelectItem key={g} value={g}>{g}</SelectItem>)}
                                    </SelectContent>
                                </Select>
                            </div>
                        )}
                        <div className="flex items-center gap-2">
                            <span className="text-[10px] text-slate-500 uppercase tracking-wider font-medium">Usage</span>
                            {([['unused', unusedOnly, 'Never used'], ['stale', staleOnly, 'Not updated in 12 months']] as const).map(([key, on, label]) => (
                                <button key={key} type="button" aria-pressed={on}
                                    onClick={() => set({ [key]: on ? '0' : '1' } as never)}
                                    className={cn(
                                        'h-7 px-2.5 rounded-md text-xs border transition-colors',
                                        on
                                            ? 'bg-primary/15 border-primary/40 text-primary'
                                            : 'bg-slate-800/40 border-slate-700 text-slate-400 hover:text-slate-200 hover:bg-slate-800',
                                    )}>
                                    {label}
                                </button>
                            ))}
                        </div>
                        {activeFilters > 0 && (
                            <Button variant="ghost" size="sm" className="h-7 text-xs text-slate-400 hover:text-white"
                                onClick={() => set({ status: 'ALL', cat: c.groupAll, unused: '0', stale: '0' } as never)}>
                                Clear filters
                            </Button>
                        )}
                    </div>
                )}
            </CardHeader>
            <CardContent>
                <LoadSwap loading={paged.isLoading}>
                {paged.isError ? (
                    <QueryError title={`Couldn't load the ${c.noun}s`} error={paged.error} onRetry={() => { void paged.refetch(); }} />
                ) : paged.isLoading ? (
                    // The loaded table's border, header and row heights (measured), so the pager stays put.
                    <div className={cn(expected.rows > 0 && 'rounded-lg border border-transparent')}>
                        <TableRowsSkeleton rows={expected.rows} rowHeight={expected.rowHeight ?? LIB_ROW_H} headerHeight={LIB_HEAD_H}
                            emptyHeight={LIB_EMPTY_H} label={`Loading ${c.noun}s`} />
                    </div>
                ) : items.length === 0 ? (
                    <div className="text-center py-16 text-slate-500">
                        <Icon className="h-12 w-12 mx-auto mb-3 opacity-20" />
                        <p className="text-sm font-medium">
                            {hasFilters ? `No ${c.noun}s match your filters` : c.emptyText}
                        </p>
                        {!hasFilters && (
                            <p className="text-xs text-slate-600 mt-1">Click &ldquo;{c.newLabel}&rdquo; to create one</p>
                        )}
                    </div>
                ) : (
                    <div className="rounded-lg border border-slate-800 overflow-hidden">
                        <Table>
                            <TableHeader>
                                <TableRow className="border-slate-800 hover:bg-transparent">
                                    <TableHead className="w-10">
                                        <Checkbox checked={allOnPage} aria-label={paging.infinite ? 'Select all loaded' : 'Select all on this page'}
                                            onCheckedChange={v => toggleSelected(items.map(i => i.id), v === true)} />
                                    </TableHead>
                                    {columns.map(col => {
                                        const active = p.sort === col.key;
                                        const SortIcon = active ? (p.dir === 'asc' ? ArrowUp : ArrowDown) : ChevronsUpDown;
                                        return (
                                            <TableHead key={col.key} className={cn('text-slate-400', col.className)}
                                                aria-sort={active ? (p.dir === 'asc' ? 'ascending' : 'descending') : undefined}>
                                                <button type="button" onClick={() => toggleSort(col.key)}
                                                    className={cn('inline-flex items-center gap-1 hover:text-white transition-colors', active && 'text-white')}>
                                                    {col.label}
                                                    <SortIcon className={cn('h-3.5 w-3.5', !active && 'opacity-40')} />
                                                </button>
                                            </TableHead>
                                        );
                                    })}
                                    {c.extraColumn && (
                                        <TableHead className={cn('text-slate-400', c.extraColumn.className)}>{c.extraColumn.header}</TableHead>
                                    )}
                                    <TableHead className="text-slate-400 w-44 text-right">Actions</TableHead>
                                </TableRow>
                            </TableHeader>
                            <TableBody ref={bodyRef}>
                                {items.map(item => {
                                    const isOwner = item.created_by === user?.id;
                                    const isDraft = item.status === 'DRAFT';
                                    const isSubmitted = item.status === 'SUBMITTED';
                                    const isPublished = item.status === 'PUBLISHED';
                                    const isArchived = item.status === 'ARCHIVED';
                                    const canEdit = (isDraft && (isOwner || canManage)) || (isPublished && canManage);
                                    const canDeleteRow = (isDraft && isOwner) || ((isDraft || isPublished || isArchived) && canDelete);
                                    const group = c.groupValue(item);
                                    const button = (label: string, hover: string, icon: ReactNode, onClick: () => void) => (
                                        <Button aria-label={label} title={label} variant="ghost" size="icon" className={cn(iconButton, hover)}
                                            onClick={e => { e.stopPropagation(); onClick(); }}>
                                            {icon}
                                        </Button>
                                    );
                                    return (
                                        <TableRow key={item.id} tabIndex={0} aria-label={`View ${c.name(item)}`}
                                            className="border-slate-800 hover:bg-slate-800/50 cursor-pointer focus-visible:outline-hidden focus-visible:bg-slate-800/50"
                                            onClick={() => onView(item)}
                                            onKeyDown={e => { if ((e.key === 'Enter' || e.key === ' ') && e.target === e.currentTarget) { e.preventDefault(); onView(item); } }}>
                                            <TableCell className="w-10" onClick={e => e.stopPropagation()} onKeyDown={e => e.stopPropagation()}>
                                                <Checkbox checked={selected.has(item.id)} aria-label={`Select ${c.name(item)}`}
                                                    onCheckedChange={v => toggleSelected([item.id], v === true)} />
                                            </TableCell>
                                            <TableCell className="font-medium text-white">
                                                <div className="flex items-center gap-2">
                                                    {c.rowIcon}
                                                    <span>{c.name(item)}</span>
                                                    {isDraft && item.review_note && isOwner && (
                                                        <AlertTriangle className="h-3.5 w-3.5 text-yellow-400" aria-label="Has reviewer feedback" />
                                                    )}
                                                </div>
                                            </TableCell>
                                            <TableCell><TemplateStatusBadge status={item.status} /></TableCell>
                                            <TableCell>
                                                {group ? (
                                                    <Badge variant="outline" style={typeBadgeStyle(groupColor(group))}>
                                                        {group}
                                                    </Badge>
                                                ) : <span className="text-slate-600">—</span>}
                                            </TableCell>
                                            <TableCell className="text-slate-400 text-xs tabular-nums">
                                                {usageKind ? (
                                                    <button type="button" title="Where used"
                                                        aria-label={`Where ${c.name(item)} is used`}
                                                        className="underline decoration-dotted underline-offset-2 hover:text-white"
                                                        onClick={e => { e.stopPropagation(); setUsageOf(item); }}
                                                        onKeyDown={e => e.stopPropagation()}>
                                                        {item.usage_count ?? 0}
                                                    </button>
                                                ) : (item.usage_count ?? 0)}
                                            </TableCell>
                                            <TableCell className="hidden lg:table-cell text-slate-400 text-xs whitespace-nowrap">
                                                {item.updated_at
                                                    ? formatDate(parseUTCDate(item.updated_at))
                                                    : '—'}
                                            </TableCell>
                                            {c.extraColumn && <TableCell className={c.extraColumn.className}>{c.extraColumn.cell(item)}</TableCell>}
                                            <TableCell className="text-right">
                                                <div className="flex items-center justify-end gap-1">
                                                    {isDraft && isOwner && button(reviewed ? 'Submit for review' : 'Publish', 'hover:text-primary',
                                                        <Send className="h-4 w-4" />, () => onSubmit(item))}
                                                    {isSubmitted && isOwner && button('Withdraw submission', 'hover:text-white',
                                                        <Undo2 className="h-4 w-4" />, () => onWithdraw(item))}
                                                    {canManage && (isSubmitted || (isDraft && isOwner)) && button('Publish', 'hover:text-green-400',
                                                        <Check className="h-4 w-4" />, () => onApprove(item))}
                                                    {canManage && isSubmitted && button('Reject', 'hover:text-red-400',
                                                        <X className="h-4 w-4" />, () => { setRejecting(item); setRejectNote(''); })}
                                                    {canManage && isPublished && button('Unpublish', 'hover:text-yellow-400',
                                                        <Undo2 className="h-4 w-4" />, () => onUnpublish(item))}
                                                    {canManage && isPublished && button('Archive', 'hover:text-slate-200',
                                                        <Archive className="h-4 w-4" />, () => onArchive(item, true))}
                                                    {canManage && isArchived && button('Unarchive', 'hover:text-green-400',
                                                        <ArchiveRestore className="h-4 w-4" />, () => onArchive(item, false))}
                                                    {(isPublished || isArchived) && button('Revision history', 'hover:text-white',
                                                        <History className="h-4 w-4" />, () => setHistoryOf(item))}
                                                    {canEdit && button('Edit', 'hover:text-white',
                                                        <Pencil className="h-4 w-4" />, () => router.push(`/templates/${c.segment}/${item.id}/edit`))}
                                                    {canDeleteRow && button('Delete', 'hover:text-red-400',
                                                        <Trash2 className="h-4 w-4" />, () => onDelete(item))}
                                                </div>
                                            </TableCell>
                                        </TableRow>
                                    );
                                })}
                            </TableBody>
                        </Table>
                    </div>
                )}
                {paged.isLoading
                    ? <ListPagination {...paging.pager} total={expected.total ?? 0} placeholder />
                    : <ListPagination {...paging.pager} total={paged.data?.total ?? 0} isFetching={paged.isFetching} />}
                </LoadSwap>
            </CardContent>

            <Dialog open={!!rejecting} onOpenChange={open => { if (!open) closeReject(); }}>
                <DialogContent className="max-w-lg">
                    <DialogHeader>
                        <DialogTitle className="text-white">Reject Submission</DialogTitle>
                    </DialogHeader>
                    {rejecting && (
                        <div className="space-y-3">
                            <p className="text-sm text-slate-400">
                                Reject {c.noun} &ldquo;<span className="text-white">{c.name(rejecting)}</span>&rdquo; back to draft. The author will see your feedback and can revise and resubmit.
                            </p>
                            <div>
                                <Label htmlFor={`${c.prefix}reject-note`} className="text-slate-300 text-xs uppercase tracking-wide">Feedback</Label>
                                <Textarea id={`${c.prefix}reject-note`} value={rejectNote} onChange={e => setRejectNote(e.target.value)}
                                    placeholder="What needs to change before this can be published?" rows={5}
                                    className="mt-1 bg-slate-800/50 border-slate-700" />
                            </div>
                        </div>
                    )}
                    <DialogFooter>
                        <Button variant="ghost" onClick={closeReject}>Cancel</Button>
                        <Button className="bg-red-600 hover:bg-red-700 text-white" disabled={!rejectNote.trim() || reject.isPending}
                            onClick={onConfirmReject}>
                            <X className="h-4 w-4 mr-2" /> Reject
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>
            {usageKind && (
                <TemplateUsageDialog kind={usageKind} templateId={usageOf?.id ?? null}
                    templateName={usageOf ? c.name(usageOf) : undefined} usageCount={usageOf?.usage_count}
                    open={!!usageOf} onOpenChange={o => { if (!o) setUsageOf(null); }} />
            )}
            <TemplateHistoryDialog kind={c.library} templateId={historyOf?.id}
                templateName={historyOf ? c.name(historyOf) : undefined}
                open={!!historyOf} onOpenChange={o => { if (!o) setHistoryOf(null); }} />
            <ConfirmDialog />
        </Card>
    );
}
