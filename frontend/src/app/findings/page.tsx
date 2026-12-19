/**
 * findings/page.tsx — Findings List Page
 *
 * Sortable, searchable table of all findings across every engagement.
 * Columns: title, severity (with icon), status, engagement, client,
 * unresolved discussions, primary asset, and created date. Supports:
 *  - Filters (severity, status, category, created range, tag, engagement,
 *    client, and creator from a Stats link, shown as a removable chip) in
 *    the URL (lib/list-filters), so numbers elsewhere can link here
 *  - Saved views (personal, pinned ones as chips)
 *  - Column-header sort (title, severity, status, date) with localStorage persistence
 *  - Relevance-ranked search across title, description, and asset names
 *  - Per-row action buttons (view, edit, delete) permission-gated per engagement
 *  - Real-time WebSocket updates for finding CRUD events
 */
'use client';

import { EmptyState } from '@/components/ui/empty-state';
import { TableRowsSkeleton } from '@/components/ui/skeletons';
import { LoadSwap } from '@/components/ui/load-swap';
import { useExpectedRows } from '@/lib/hooks/use-expected-rows';
import { QueryError } from '@/components/ui/query-error';
import { RowActionsMenu } from '@/components/ui/row-actions-menu';
import { activate } from '@/lib/a11y';
import { readPref, writePref } from '@/lib/prefs';
import { useState, useEffect, useMemo, useRef, Suspense, type ReactNode } from 'react';
import { useRouter } from 'next/navigation';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { PageShell, PageHeader } from '@/components/layout/page-shell';
import { PageReminder } from '@/components/page-reminder';
import { parseUTCDate } from '@/lib/utils';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Badge } from '@/components/ui/badge';
import {
    Table,
    TableBody,
    TableCell,
    TableHead,
    TableHeader,
    TableRow,
} from '@/components/ui/table';
import { CustomFieldListHeads, CustomFieldListCells } from '@/components/custom-fields/custom-field-list-columns';
import { Plus, Search, Eye, Pencil, Trash2, Bug, AlertTriangle, AlertCircle, Info, ShieldAlert, MessageSquare, ArrowUpDown, ArrowUp, ArrowDown } from 'lucide-react';
import { useFindingsPage, useFindingFacets, useDeleteFinding, type FindingListItem } from '@/lib/hooks/use-findings';
import { useListParams } from '@/lib/hooks/use-list-params';
import { useListPaging } from '@/lib/hooks/use-list-paging';
import { LIST_ROW_CAPS } from '@/lib/list-row-caps';
import { type ParamSpec } from '@/lib/list-params';
import {
    FINDING_FILTERS, SEVERITIES, clearedFilters, filterKeys, filtersToApiParams, hasActiveFilters, pruneFilters,
    type FindingFilters,
} from '@/lib/list-filters';
import { ListFilterBar, FilterField, useScopeReference } from '@/components/lists/list-filter-bar';
import { SavedViewsBar } from '@/components/lists/saved-views-bar';
import { ImportFilterChip } from '@/components/lists/import-filter-chip';
import { MultiSelectFilter } from '@/components/ui/multi-select-filter';
import { DateRangeFilter } from '@/components/ui/date-range-filter';
import { useFindingStatuses, useFindingStatusCatalog } from '@/lib/hooks/use-finding-statuses';
import { useTags } from '@/lib/hooks/use-tags';
import { Tag as TagIcon, User as UserIcon, X } from 'lucide-react';
import { useUsers } from '@/lib/hooks/use-users';
import { useDebounce } from '@/lib/hooks/use-debounce';
import { ListPagination } from '@/components/ui/list-pagination';
import { ResultCount } from '@/components/ui/result-count';
import { useHasPermissionSomewhere } from '@/lib/hooks/use-engagements';
import { useQueryClient } from '@tanstack/react-query';
import { useCanEdit, useCanDelete } from '@/lib/hooks/use-permissions';
import { useConfirmDialog, getErrorMessage } from '@/components/ui/confirm-dialog';
import { useLiveInvalidate } from '@/lib/hooks/use-collaboration';
import Link from 'next/link';

const FindingRow = ({ finding, router, severityColors, getSeverityIcon, handleDelete, isDeleting }: {
    finding: FindingListItem;
    router: ReturnType<typeof useRouter>;
    severityColors: Record<string, string>;
    getSeverityIcon: (severity: string) => ReactNode;
    handleDelete: (id: string) => void;
    isDeleting: boolean;
}) => {
    const statuses = useFindingStatuses();
    const canEdit = useCanEdit(finding.engagement_id, 'finding', finding.created_by);
    const canDelete = useCanDelete(finding.engagement_id, 'finding', finding.created_by);

    return (
        <TableRow key={finding.id} className="border-slate-800 hover:bg-slate-800/50 group cursor-pointer"
            {...activate(() => router.push(`/findings/${finding.id}`))}>
            <TableCell className="font-medium text-white pl-6 max-w-sm">
                <div className="flex flex-col">
                    <span className="flex items-center gap-2">
                        <Link href={`/findings/${finding.id}`} onClick={(e) => e.stopPropagation()} className="hover:text-primary hover:underline underline-offset-4">{finding.title}</Link>
                        <ScoreModelPolicyBadge finding={finding} className="shrink-0" />
                    </span>
                    <span className="text-xs text-slate-500 truncate">{finding.description}</span>
                </div>
            </TableCell>
            <TableCell>
                <Badge className={`${severityColors[finding.severity]} border flex items-center gap-1.5 w-fit`}>
                    {getSeverityIcon(finding.severity)}
                    {finding.severity}
                </Badge>
            </TableCell>
            <TableCell>
                <Badge variant="outline" style={statuses.badgeStyle(finding.status)}>
                    {statuses.label(finding.status)}
                </Badge>
            </TableCell>
            <TableCell className="text-sm max-w-[12rem]">
                <Link href={`/engagements/${finding.engagement_id}`} onClick={(e) => e.stopPropagation()}
                    className="block min-w-0 text-slate-300 hover:text-primary hover:underline underline-offset-4">
                    <TruncatedText text={finding.engagement_name ?? '—'} detail={finding.engagement_name ? recordDetail('Engagement', finding.client_name) : undefined} />
                </Link>
            </TableCell>
            <TableCell className="text-slate-400 text-sm max-w-[10rem]">
                <TruncatedText text={finding.client_name || '—'} />
            </TableCell>
            <TableCell>
                {finding.unresolved_thread_count && finding.unresolved_thread_count > 0 ? (
                    <div className="flex items-center gap-2 text-amber-400">
                        <MessageSquare className="h-4 w-4" />
                        <span className="text-sm font-medium">{finding.unresolved_thread_count}</span>
                    </div>
                ) : (
                    <span className="text-slate-600 text-sm">—</span>
                )}
            </TableCell>
            <TableCell className="text-slate-400 text-sm font-mono">
                {finding.assets && finding.assets.length > 0 ? finding.assets[0].name : '—'}
            </TableCell>
            <TableCell className="text-slate-400 text-sm">
                {formatDate(parseUTCDate(finding.created_at))}
            </TableCell>
            <CustomFieldListCells entity="finding" value={finding.custom_fields} />
            <TableCell className="text-right pr-6">
                <RowActionsMenu actions={[
                    { label: 'Open', icon: Eye, onSelect: () => router.push(`/findings/${finding.id}`) },
                    { label: 'Edit', icon: Pencil, onSelect: () => router.push(`/findings/${finding.id}/edit`), hidden: !canEdit },
                    { label: 'Delete', icon: Trash2, onSelect: () => handleDelete(finding.id), destructive: true, hidden: !canDelete, disabled: isDeleting },
                ]} pin={{ kind: 'finding', id: finding.id, label: finding.title, engagementId: finding.engagement_id, engagementName: finding.engagement_name ?? null }} />
            </TableCell>
        </TableRow>
    );
};
import { toast } from 'sonner';
import { SEVERITY_BADGE as severityColors } from '@/lib/severity';
import { ScoreModelPolicyBadge } from '@/components/findings/score-model-policy-badge';
import { formatDate } from '@/lib/dates';
import { track } from '@/lib/usage-features';
import { TruncatedText, recordDetail } from '@/components/ui/record-label';




type SortField = 'title' | 'severity' | 'status' | 'created_at';
type SortOrder = 'asc' | 'desc';

/** URL keys of the global findings list; the sort default is this
 *  browser's last choice. */
function findingsPageSpec() {
    return {
        q: { kind: 'string' },
        sort: { kind: 'enum', values: ['title', 'severity', 'status', 'created_at'], default: readPref('redwire_sort_findings_field') || 'created_at' },
        dir: { kind: 'enum', values: ['asc', 'desc'], default: readPref('redwire_sort_findings_order') === 'asc' ? 'asc' : 'desc' },
        page: { kind: 'int', default: 1, min: 1 },
        size: { kind: 'int', default: 50, min: 1, max: 500 },
        ...FINDING_FILTERS,
    } satisfies ParamSpec;
}

// useSearchParams (the list's URL state) needs a Suspense boundary for the
// production build's prerender.
export default function FindingsPage() {
    return <Suspense fallback={null}><FindingsList /></Suspense>;
}

function FindingsList() {
    const router = useRouter();
    const spec = useMemo(() => findingsPageSpec(), []);
    const [p, setP] = useListParams(spec);
    const paging = useListPaging({ maxRows: LIST_ROW_CAPS.findings.max, page: p.page, size: p.size, setPage: (n) => setP({ page: n }), setSize: (n) => setP({ size: n }), resetKey: p });
    const [searchTerm, setSearchTerm] = useState(p.q);
    const debouncedSearch = useDebounce(searchTerm, 300);
    useEffect(() => { if (debouncedSearch !== p.q) setP({ q: debouncedSearch }); }, [debouncedSearch]); // eslint-disable-line react-hooks/exhaustive-deps
    useEffect(() => { setSearchTerm(p.q); }, [p.q]);
    const sortField = p.sort as SortField;
    const sortOrder = p.dir as SortOrder;

    // Filters from the URL, less any value that no longer resolves (a
    // deleted tag or status, an engagement / client the caller can't see).
    // The request waits for the lists an id filter is checked against.
    const scope = useScopeReference();
    const { data: tags } = useTags('finding');
    const { data: statusCatalog } = useFindingStatusCatalog();
    const { data: facets } = useFindingFacets();
    const statuses = useFindingStatuses();
    const filters = useMemo(() => pruneFilters(
        Object.fromEntries(filterKeys('findings').map((k) => [k, p[k]])) as FindingFilters,
        {
            engagement_id: scope.engagementIds, client_id: scope.clientIds,
            tag: tags?.map((t) => t.id), status: statusCatalog?.statuses.map((st) => st.key),
        },
    ), [p, scope.engagementIds, scope.clientIds, tags, statusCatalog]);
    const referencesReady = (!p.engagement_id.length || !!scope.engagementIds)
        && (!p.client_id.length || !!scope.clientIds) && (!p.tag.length || !!tags);
    const filtering = hasActiveFilters('findings', filters);
    // The creator filter has no picker (it comes from a Stats link): a chip
    // per user, named from the team list.
    const { data: users } = useUsers(filters.created_by_id.length > 0);
    const userName = (id: string) => {
        const u = users?.find((x) => x.id === id);
        return u ? (u.full_name || u.username) : users ? 'Unknown user' : '…';
    };

    const { data: page, isLoading, isFetching, error, refetch } = useFindingsPage({
        q: p.q || undefined, sort_by: p.sort, sort_order: sortOrder, ...paging.request,
        ...filtersToApiParams(filters),
    }, referencesReady);
    const findings = page?.rows ?? [];
    const total = page?.total ?? 0;
    const deleteFinding = useDeleteFinding();
    const queryClient = useQueryClient();
    const { confirm, ConfirmDialog } = useConfirmDialog();

    // ── Live updates via WebSocket ───────────────────────────────
    useLiveInvalidate({ types: ['finding'], keys: [['findings']] });

    // Note: For global findings list, we can't check engagement-specific permissions
    // since findings may belong to different engagements. Permission checks are done
    // per-finding based on their engagement_id.

    const handleSort = (field: SortField) => {
        const next = sortField === field ? { sort: field, dir: sortOrder === 'asc' ? 'desc' : 'asc' } : { sort: field, dir: 'asc' };
        setP(next);
        writePref('redwire_sort_findings_field', next.sort);
        writePref('redwire_sort_findings_order', next.dir);
    };

    const sortedFindings = findings;
    // No count before the first load: draw the rows (and pager) the list showed last time.
    const bodyRef = useRef<HTMLTableSectionElement>(null);
    const expected = useExpectedRows('findings', {
        cap: paging.request.limit, fallback: 10,
        rendered: isLoading || error ? undefined : sortedFindings.length, total, bodyRef,
    });

    const handleDelete = async (id: string) => {
        const confirmed = await confirm({
            title: 'Delete Finding',
            description: 'Are you sure you want to delete this finding?',
        });
        if (!confirmed) return;

        try {
            await deleteFinding.mutateAsync(id, {
                onSuccess: () => {
                    queryClient.invalidateQueries({ queryKey: ['threads'] });
                    queryClient.invalidateQueries({ queryKey: ['findings'], refetchType: 'all' });
                    queryClient.invalidateQueries({ queryKey: ['assets'], refetchType: 'all' });
                    queryClient.invalidateQueries({ queryKey: ['testcases'], refetchType: 'all' });
                },
            });
            toast.success('Finding deleted');
            refetch();
        } catch (error) {
            console.error('Failed to delete finding:', error);
            toast.error(getErrorMessage(error, 'Failed to delete finding'));
        }
    };

    const getSeverityIcon = (severity: string) => {
        switch (severity) {
            case 'CRITICAL': return <ShieldAlert className="h-4 w-4" />;
            case 'HIGH': return <AlertTriangle className="h-4 w-4" />;
            case 'MEDIUM': return <AlertCircle className="h-4 w-4" />;
            case 'LOW': return <Info className="h-4 w-4" />;
            default: return <Info className="h-4 w-4" />;
        }
    };

    const SortIcon = ({ field }: { field: SortField }) => {
        if (sortField !== field) return <ArrowUpDown className="h-3 w-3 ml-1 opacity-50" />;
        return sortOrder === 'asc' ? <ArrowUp className="h-3 w-3 ml-1" /> : <ArrowDown className="h-3 w-3 ml-1" />;
    };

    const canCreate = useHasPermissionSomewhere('finding_create');

    return (
        <DashboardLayout>
            <PageShell>
                {/* Page Header */}
                <PageHeader icon={Bug} title="Findings" actions={<>
                    {/* Shown when the caller may create a finding on some engagement (picked on the create page). */}
                    {canCreate && <Button onClick={() => router.push('/findings/new')} className="shadow-lg" {...track('finding.create')}>
                        <Plus className="h-4 w-4 mr-2" />
                        New Finding
                    </Button>}
                </>} />
                <PageReminder slot="page.findings" />

                <SavedViewsBar resource="findings" explicit={{ sort: p.sort, dir: p.dir }} />

                {/* Search and Filters */}
                <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                    <CardContent className="pt-6 space-y-4">
                        <div className="flex gap-4">
                            <div className="relative flex-1">
                                <Search className="absolute left-3 top-1/2 transform -translate-y-1/2 h-4 w-4 text-slate-400" />
                                <Input
                                    placeholder="Search by title or description…"
                                    value={searchTerm}
                                    onChange={(e) => setSearchTerm(e.target.value)}
                                    className="pl-10 bg-slate-800/50 border-slate-700 text-white focus:ring-red-500 focus:border-red-500"
                                />
                            </div>
                            {!isLoading && !error && <ResultCount count={total} total={facets?.total} noun="finding" className="self-center" />}
                        </div>
                        <ListFilterBar
                            scope={scope}
                            engagementIds={filters.engagement_id} clientIds={filters.client_id}
                            includeDescendants={filters.include_descendants !== 'false'}
                            active={filtering}
                            onScopeChange={setP}
                            onClear={() => { setSearchTerm(''); setP({ ...clearedFilters('findings'), q: '' }); }}
                        >
                            <FilterField label="Severity">
                                <MultiSelectFilter
                                    label="All severities" countNoun="severity" countNounPlural="severities" searchable={false}
                                    options={SEVERITIES.map((sv) => ({ value: sv, label: sv, badgeClass: severityColors[sv] }))}
                                    selected={filters.severity} onChange={(v) => setP({ severity: v })}
                                />
                            </FilterField>
                            <FilterField label="Status">
                                <MultiSelectFilter
                                    label="All statuses" countNoun="status" countNounPlural="statuses"
                                    options={statuses.list.map((st) => ({ value: st.key, label: st.label, color: st.color }))}
                                    selected={filters.status} onChange={(v) => setP({ status: v })}
                                    searchPlaceholder="Search statuses…"
                                />
                            </FilterField>
                            <FilterField label="Category">
                                <MultiSelectFilter
                                    label="All categories" countNoun="category" countNounPlural="categories"
                                    options={[...new Set([...(facets?.categories ?? []), ...filters.category])].map((c) => ({ value: c, label: c }))}
                                    selected={filters.category} onChange={(v) => setP({ category: v })}
                                    searchPlaceholder="Search categories…"
                                />
                            </FilterField>
                            <FilterField label="Created">
                                <DateRangeFilter from={filters.created_after} to={filters.created_before}
                                    onChange={(from, to) => setP({ created_after: from, created_before: to })} />
                            </FilterField>
                            <FilterField label="Tags">
                                <MultiSelectFilter
                                    label="All tags" icon={TagIcon} countNoun="tag"
                                    options={(tags ?? []).map((t) => ({ value: t.id, label: t.name, color: t.color }))}
                                    selected={filters.tag} onChange={(v) => setP({ tag: v })}
                                    searchPlaceholder="Search tags…"
                                />
                            </FilterField>
                            {filters.created_by_id.length > 0 && (
                                <FilterField label="Created by">
                                    <div className="flex h-8 flex-wrap items-center gap-1.5">
                                        {filters.created_by_id.map((id) => (
                                            <span key={id} className="inline-flex h-7 items-center gap-1.5 rounded-full border border-border bg-secondary pl-2.5 pr-1 text-xs text-foreground">
                                                <UserIcon className="h-3 w-3 text-muted-foreground" />
                                                {userName(id)}
                                                <button type="button" aria-label={`Remove the ${userName(id)} filter`}
                                                    onClick={() => setP({ created_by_id: filters.created_by_id.filter((x) => x !== id) })}
                                                    className="rounded-full p-0.5 text-muted-foreground hover:bg-accent hover:text-foreground focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring">
                                                    <X className="h-3 w-3" />
                                                </button>
                                            </span>
                                        ))}
                                    </div>
                                </FilterField>
                            )}
                            <ImportFilterChip importId={filters.import_id} onClear={() => setP({ import_id: '' })} />
                        </ListFilterBar>
                    </CardContent>
                </Card>

                {/* Findings Table */}
                <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs overflow-hidden">
                    <CardHeader>
                        <CardTitle className="text-white">
                            All Findings {!isLoading && !error && `(${total})`}
                        </CardTitle>
                    </CardHeader>
                    <CardContent className="px-0">
                        <LoadSwap loading={isLoading}>
                            {isLoading ? (
                                <div className="border-t border-slate-800">
                                    <TableRowsSkeleton rows={expected.rows} rowHeight={expected.rowHeight ?? 73} emptyHeader emptyHeight={160}
                                        className="px-4" label="Loading findings" />
                                    <ListPagination className="px-6" {...paging.pager} total={expected.total ?? 0} placeholder />
                                </div>
                            ) : error ? (
                                <QueryError title="Couldn't load findings" error={error} onRetry={() => { void refetch(); }} />
                            ) : (
                                <div className="border-t border-slate-800">
                                    <Table>
                                        <TableHeader className="bg-slate-800/30">
                                            <TableRow className="border-slate-800 hover:bg-transparent">
                                                <TableHead
                                                    className="text-slate-300 font-semibold pl-6 cursor-pointer hover:text-white transition-colors"
                                                    onClick={() => handleSort('title')}
                                                >
                                                    <div className="flex items-center">
                                                        Finding Title <SortIcon field="title" />
                                                    </div>
                                                </TableHead>
                                                <TableHead
                                                    className="text-slate-300 font-semibold cursor-pointer hover:text-white transition-colors"
                                                    onClick={() => handleSort('severity')}
                                                >
                                                    <div className="flex items-center">
                                                        Severity <SortIcon field="severity" />
                                                    </div>
                                                </TableHead>
                                                <TableHead
                                                    className="text-slate-300 font-semibold cursor-pointer hover:text-white transition-colors"
                                                    onClick={() => handleSort('status')}
                                                >
                                                    <div className="flex items-center">
                                                        Status <SortIcon field="status" />
                                                    </div>
                                                </TableHead>
                                                <TableHead className="text-slate-300 font-semibold">Engagement</TableHead>
                                                <TableHead className="text-slate-300 font-semibold">Client</TableHead>
                                                <TableHead className="text-slate-300 font-semibold">Discussions</TableHead>
                                                <TableHead className="text-slate-300 font-semibold">Asset</TableHead>
                                                <TableHead
                                                    className="text-slate-300 font-semibold cursor-pointer hover:text-white transition-colors"
                                                    onClick={() => handleSort('created_at')}
                                                >
                                                    <div className="flex items-center">
                                                        Created <SortIcon field="created_at" />
                                                    </div>
                                                </TableHead>
                                                <CustomFieldListHeads entity="finding" />
                                                <TableHead className="text-right text-slate-300 font-semibold pr-6">Actions</TableHead>
                                            </TableRow>
                                        </TableHeader>
                                        <TableBody ref={bodyRef}>
                                            {sortedFindings.length === 0 ? (
                                                <TableRow>
                                                    <TableCell colSpan={10} className="p-0">
                                                        <EmptyState icon={Bug} title={filtering ? 'No findings match your filters' : p.q ? 'No findings match your search' : 'No findings yet'} />
                                                    </TableCell>
                                                </TableRow>
                                            ) : (
                                                sortedFindings.map((f) => (
                                                    <FindingRow
                                                        key={f.id}
                                                        finding={f}
                                                        router={router}
                                                        severityColors={severityColors}
                                                        getSeverityIcon={getSeverityIcon}
                                                        handleDelete={handleDelete}
                                                        isDeleting={deleteFinding.isPending}
                                                    />
                                                ))
                                            )}
                                        </TableBody>
                                    </Table>
                                    <ListPagination
                                        className="px-6"
                                        {...paging.pager} total={total} isFetching={isFetching}
                                    />
                                </div>
                            )}
                        </LoadSwap>
                    </CardContent>
                </Card>
            </PageShell>
            <ConfirmDialog />
        </DashboardLayout>
    );
}
