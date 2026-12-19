/**
 * assets/page.tsx — Assets List Page
 *
 * Sortable, searchable table of all assets across engagements.
 * Columns: name, type (colour-coded badge), identifier (monospaced),
 * engagement, client, unresolved discussions, and truncated description.
 * Supports:
 *  - Filters (type, compromised, engagement, client) in the URL
 *    (lib/list-filters), so numbers elsewhere can link here
 *  - Saved views (personal, pinned ones as chips)
 *  - Column-header sort (name, type, identifier) persisted to localStorage
 *  - Relevance-ranked search across name, identifier, and description
 *  - Per-row permission-gated view/edit/delete actions
 *  - Real-time WebSocket updates for asset CRUD events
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
import { useHasPermissionSomewhere } from '@/lib/hooks/use-engagements';
import { useState, useEffect, useMemo, useRef, Suspense } from 'react';
import { useRouter } from 'next/navigation';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { PageShell, PageHeader } from '@/components/layout/page-shell';
import { PageReminder } from '@/components/page-reminder';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Badge } from '@/components/ui/badge';
import {
    Table, TableBody, TableCell, TableHead, TableHeader, TableRow,
} from '@/components/ui/table';
import { CustomFieldListHeads, CustomFieldListCells } from '@/components/custom-fields/custom-field-list-columns';
import { Plus, Search, Eye, Pencil, Trash2, Server, MessageSquare, ArrowUpDown, ArrowUp, ArrowDown } from 'lucide-react';
import { useAssetFacets, useAssetsPage, useDeleteAsset } from '@/lib/hooks/use-assets';
import type { Asset } from '@/lib/types';
import { useListParams } from '@/lib/hooks/use-list-params';
import { useListPaging } from '@/lib/hooks/use-list-paging';
import { LIST_ROW_CAPS } from '@/lib/list-row-caps';
import { type ParamSpec } from '@/lib/list-params';
import {
    ASSET_FILTERS, clearedFilters, filterKeys, filtersToApiParams, hasActiveFilters, pruneFilters, type AssetFilters,
} from '@/lib/list-filters';
import { ListFilterBar, FilterField, useScopeReference } from '@/components/lists/list-filter-bar';
import { ImportFilterChip } from '@/components/lists/import-filter-chip';
import { SavedViewsBar } from '@/components/lists/saved-views-bar';
import { MultiSelectFilter } from '@/components/ui/multi-select-filter';
import { useConfigurableTypes } from '@/lib/hooks/use-configurable-types';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { useDebounce } from '@/lib/hooks/use-debounce';
import { ListPagination } from '@/components/ui/list-pagination';
import { ResultCount } from '@/components/ui/result-count';
import { toast } from 'sonner';
import { useCanEdit, useCanDelete } from '@/lib/hooks/use-permissions';
import { useConfirmDialog, getErrorMessage } from '@/components/ui/confirm-dialog';
import { useLiveInvalidate } from '@/lib/hooks/use-collaboration';
import { typeBadgeStyle } from '@/lib/type-style';
import { useTypeColor } from '@/lib/hooks/use-configurable-types';
import Link from 'next/link';
import { track } from '@/lib/usage-features';
import { TruncatedText, recordDetail } from '@/components/ui/record-label';



type SortField = 'name' | 'asset_type' | 'identifier';
type SortOrder = 'asc' | 'desc';

// Extracted into its own component so hooks are called at the top level
function AssetListRow({ asset, handleView, handleEdit, handleDelete, deleteAsset }: {
    asset: Asset;
    handleView: (id: string) => void;
    handleEdit: (id: string) => void;
    handleDelete: (id: string) => void;
    deleteAsset: Pick<ReturnType<typeof useDeleteAsset>, 'isPending'>;
}) {
    const canEdit = useCanEdit(asset.engagement_id, 'asset', asset.created_by);
    const canDelete = useCanDelete(asset.engagement_id, 'asset', asset.created_by);
    const typeColor = useTypeColor('asset');

    return (
        <TableRow key={asset.id} className="border-slate-800 hover:bg-slate-800/50 cursor-pointer"
            {...activate(() => handleView(asset.id))}>
            <TableCell className="font-medium text-white">
                <Link href={`/assets/${asset.id}`} onClick={(e) => e.stopPropagation()} className="hover:text-primary hover:underline underline-offset-4">{asset.name}</Link>
            </TableCell>
            <TableCell>
                <Badge variant="outline" style={typeBadgeStyle(typeColor(asset.asset_type))}>
                    {asset.asset_type}
                </Badge>
            </TableCell>
            <TableCell className="text-slate-300 font-mono text-sm">
                {asset.identifier}
            </TableCell>
            <TableCell className="text-sm max-w-[12rem]">
                <Link href={`/engagements/${asset.engagement_id}`} onClick={(e) => e.stopPropagation()}
                    className="block min-w-0 text-slate-300 hover:text-primary hover:underline underline-offset-4">
                    <TruncatedText text={asset.engagement_name ?? '—'} detail={asset.engagement_name ? recordDetail('Engagement', asset.client_name) : undefined} />
                </Link>
            </TableCell>
            <TableCell className="text-slate-400 text-sm max-w-[10rem]">
                <TruncatedText text={asset.client_name || '—'} />
            </TableCell>
            <TableCell>
                {asset.unresolved_thread_count && asset.unresolved_thread_count > 0 ? (
                    <div className="flex items-center gap-2 text-amber-400">
                        <MessageSquare className="h-4 w-4" />
                        <span className="text-sm font-medium">{asset.unresolved_thread_count}</span>
                    </div>
                ) : (
                    <span className="text-slate-600 text-sm">—</span>
                )}
            </TableCell>
            <TableCell className="text-slate-400 text-sm truncate max-w-xs">
                {asset.description || '—'}
            </TableCell>
            <CustomFieldListCells entity="asset" value={asset.custom_fields} />
            <TableCell className="text-right">
                <RowActionsMenu actions={[
                    { label: 'Open', icon: Eye, onSelect: () => handleView(asset.id) },
                    { label: 'Edit', icon: Pencil, onSelect: () => handleEdit(asset.id), hidden: !canEdit },
                    { label: 'Delete', icon: Trash2, onSelect: () => handleDelete(asset.id), destructive: true, hidden: !canDelete, disabled: deleteAsset.isPending },
                ]} pin={{ kind: 'asset', id: asset.id, label: asset.name || asset.identifier || 'Asset', engagementId: asset.engagement_id, engagementName: asset.engagement_name ?? null }} />
            </TableCell>
        </TableRow>
    );
}

/** URL keys of the global asset list; the sort default is this browser's
 *  last choice. */
function assetsPageSpec() {
    return {
        q: { kind: 'string' },
        sort: { kind: 'string', default: readPref('redwire_sort_assets_field') || 'name' },
        dir: { kind: 'enum', values: ['asc', 'desc'], default: readPref('redwire_sort_assets_order') === 'desc' ? 'desc' : 'asc' },
        page: { kind: 'int', default: 1, min: 1 },
        size: { kind: 'int', default: 50, min: 1, max: 500 },
        ...ASSET_FILTERS,
    } satisfies ParamSpec;
}

// useSearchParams (the list's URL state) needs a Suspense boundary for the
// production build's prerender.
export default function AssetsPage() {
    return <Suspense fallback={null}><AssetsList /></Suspense>;
}

function AssetsList() {
    const router = useRouter();
    const spec = useMemo(() => assetsPageSpec(), []);
    const [p, setP] = useListParams(spec);
    const paging = useListPaging({ maxRows: LIST_ROW_CAPS.assets.max, page: p.page, size: p.size, setPage: (n) => setP({ page: n }), setSize: (n) => setP({ size: n }), resetKey: p });
    const [searchTerm, setSearchTerm] = useState(p.q);
    const debouncedSearch = useDebounce(searchTerm, 300);
    useEffect(() => { if (debouncedSearch !== p.q) setP({ q: debouncedSearch }); }, [debouncedSearch]); // eslint-disable-line react-hooks/exhaustive-deps
    useEffect(() => { setSearchTerm(p.q); }, [p.q]);
    const sortField = p.sort as SortField;
    const sortOrder = p.dir as SortOrder;

    // Filters from the URL, less any engagement / client the caller can't
    // see (a saved view or shared link may name one); the request waits for
    // the lists an id filter is checked against.
    const scope = useScopeReference();
    const { data: assetTypes } = useConfigurableTypes('asset');
    const filters = useMemo(() => pruneFilters(
        Object.fromEntries(filterKeys('assets').map((k) => [k, p[k]])) as AssetFilters,
        { engagement_id: scope.engagementIds, client_id: scope.clientIds },
    ), [p, scope.engagementIds, scope.clientIds]);
    const referencesReady = (!p.engagement_id.length || !!scope.engagementIds) && (!p.client_id.length || !!scope.clientIds);
    const filtering = hasActiveFilters('assets', filters);

    const { data: page, isLoading, isFetching, error, refetch } = useAssetsPage({
        q: p.q || undefined, sort_by: p.sort, sort_order: sortOrder, ...paging.request,
        ...filtersToApiParams(filters),
    }, referencesReady);
    const assets = page?.rows ?? [];
    const total = page?.total ?? 0;
    const { data: facets } = useAssetFacets();
    const deleteAsset = useDeleteAsset();
    const { confirm, ConfirmDialog } = useConfirmDialog();

    // ── Live updates via WebSocket ───────────────────────────────
    useLiveInvalidate({ types: ['asset'], keys: [['assets']] });

    const handleSort = (field: SortField) => {
        const dir = sortField === field ? (sortOrder === 'asc' ? 'desc' : 'asc') : 'asc';
        setP({ sort: field, dir });
        writePref('redwire_sort_assets_field', field);
        writePref('redwire_sort_assets_order', dir);
    };

    const sortedAssets = assets;
    // No count before the first load: draw the rows (and pager) the list showed last time.
    const bodyRef = useRef<HTMLTableSectionElement>(null);
    const expected = useExpectedRows('assets', {
        cap: paging.request.limit, fallback: 10,
        rendered: isLoading || error ? undefined : sortedAssets.length, total, bodyRef,
    });

    const handleView = (id: string) => {
        router.push(`/assets/${id}`);
    };

    const handleEdit = (id: string) => {
        router.push(`/assets/${id}/edit`);
    };

    const handleDelete = async (id: string) => {
        const confirmed = await confirm({
            title: 'Delete Asset',
            description: 'Are you sure you want to delete this asset?',
        });
        if (!confirmed) return;

        try {
            await deleteAsset.mutateAsync(id);
            toast.success('Asset deleted');
            refetch();
        } catch (error) {
            console.error('Failed to delete asset:', error);
            toast.error(getErrorMessage(error, 'Failed to delete asset'));
        }
    };

    const canCreate = useHasPermissionSomewhere('asset_create');
    const handleCreate = () => {
        router.push('/assets/new');
    };

    const SortIcon = ({ field }: { field: SortField }) => {
        if (sortField !== field) return <ArrowUpDown className="h-3 w-3 ml-1 opacity-50" />;
        return sortOrder === 'asc' ? <ArrowUp className="h-3 w-3 ml-1" /> : <ArrowDown className="h-3 w-3 ml-1" />;
    };

    return (
        <DashboardLayout>
            <PageShell>
                {/* Page Header */}
                <PageHeader icon={Server} title="Assets" actions={<>
                    {canCreate && <Button onClick={handleCreate} className="bg-primary hover:bg-primary/90 text-white" {...track('asset.create')}>
                        <Plus className="h-4 w-4 mr-2" />
                        New Asset
                    </Button>}
                </>} />
                <PageReminder slot="page.assets" />

                <SavedViewsBar resource="assets" explicit={{ sort: p.sort, dir: p.dir }} />

                {/* Search and Filters */}
                <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                    <CardContent className="pt-6 space-y-4">
                        <div className="flex gap-4">
                            <div className="relative flex-1">
                                <Search className="absolute left-3 top-1/2 transform -translate-y-1/2 h-4 w-4 text-slate-400" />
                                <Input
                                    placeholder="Search assets…"
                                    value={searchTerm}
                                    onChange={(e) => setSearchTerm(e.target.value)}
                                    className="pl-10 bg-slate-800/50 border-slate-700 text-white"
                                />
                            </div>
                            {!isLoading && !error && <ResultCount count={total} total={facets?.total} noun="asset" className="self-center" />}
                        </div>
                        <ListFilterBar
                            scope={scope}
                            engagementIds={filters.engagement_id} clientIds={filters.client_id}
                            includeDescendants={filters.include_descendants !== 'false'}
                            active={filtering}
                            onScopeChange={setP}
                            onClear={() => { setSearchTerm(''); setP({ ...clearedFilters('assets'), q: '' }); }}
                        >
                            <FilterField label="Type">
                                <MultiSelectFilter
                                    label="All types" countNoun="type"
                                    options={[...new Set([...(assetTypes ?? []).map((t) => t.name), ...filters.asset_type])].map((t) => ({ value: t, label: t }))}
                                    selected={filters.asset_type} onChange={(v) => setP({ asset_type: v })}
                                    searchPlaceholder="Search types…"
                                />
                            </FilterField>
                            <FilterField label="Compromised">
                                <Select value={filters.is_pwned || 'any'} onValueChange={(v) => setP({ is_pwned: v === 'any' ? '' : v })}>
                                    <SelectTrigger className="h-8 w-40 text-xs border-slate-700 bg-slate-900 text-slate-300" aria-label="Compromised">
                                        <SelectValue />
                                    </SelectTrigger>
                                    <SelectContent>
                                        <SelectItem value="any">Any</SelectItem>
                                        <SelectItem value="true">Compromised</SelectItem>
                                        <SelectItem value="false">Not compromised</SelectItem>
                                    </SelectContent>
                                </Select>
                            </FilterField>
                            <ImportFilterChip importId={filters.import_id} onClear={() => setP({ import_id: '' })} />
                        </ListFilterBar>
                    </CardContent>
                </Card>

                {/* Assets Table */}
                <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs shadow-xl">
                    <CardHeader>
                        <CardTitle className="text-white">
                            All Assets {!isLoading && !error && `(${total})`}
                        </CardTitle>
                        <CardDescription>View and manage your target assets</CardDescription>
                    </CardHeader>
                    <CardContent>
                        <LoadSwap loading={isLoading}>
                            {isLoading ? (
                                <div className="rounded-md border border-transparent">
                                    <TableRowsSkeleton rows={expected.rows} rowHeight={expected.rowHeight ?? 69} emptyHeader emptyHeight={160} label="Loading assets" />
                                    <ListPagination className="px-6" {...paging.pager} total={expected.total ?? 0} placeholder />
                                </div>
                            ) : error ? (
                                <QueryError title="Couldn't load assets" error={error} onRetry={() => { void refetch(); }} />
                            ) : (
                                <div className="rounded-md border border-slate-800">
                                    <Table>
                                        <TableHeader>
                                            <TableRow className="border-slate-800 hover:bg-slate-800/50">
                                                <TableHead
                                                    className="text-slate-300 cursor-pointer hover:text-white transition-colors"
                                                    onClick={() => handleSort('name')}
                                                >
                                                    <div className="flex items-center">
                                                        Name <SortIcon field="name" />
                                                    </div>
                                                </TableHead>
                                                <TableHead
                                                    className="text-slate-300 cursor-pointer hover:text-white transition-colors"
                                                    onClick={() => handleSort('asset_type')}
                                                >
                                                    <div className="flex items-center">
                                                        Type <SortIcon field="asset_type" />
                                                    </div>
                                                </TableHead>
                                                <TableHead
                                                    className="text-slate-300 cursor-pointer hover:text-white transition-colors"
                                                    onClick={() => handleSort('identifier')}
                                                >
                                                    <div className="flex items-center">
                                                        Identifier <SortIcon field="identifier" />
                                                    </div>
                                                </TableHead>
                                                <TableHead className="text-slate-300">Engagement</TableHead>
                                                <TableHead className="text-slate-300">Client</TableHead>
                                                <TableHead className="text-slate-300">Discussions</TableHead>
                                                <TableHead className="text-slate-300">Description</TableHead>
                                                <CustomFieldListHeads entity="asset" />
                                                <TableHead className="text-slate-300 text-right">Actions</TableHead>
                                            </TableRow>
                                        </TableHeader>
                                        <TableBody ref={bodyRef}>
                                            {sortedAssets.length === 0 ? (
                                                <TableRow>
                                                    <TableCell colSpan={8} className="p-0">
                                                        <EmptyState icon={Server} title={filtering ? 'No assets match your filters' : p.q ? 'No assets match your search' : 'No assets yet'} />
                                                    </TableCell>
                                                </TableRow>
                                            ) : (
                                                sortedAssets.map((asset) => (
                                                    <AssetListRow
                                                        key={asset.id}
                                                        asset={asset}
                                                        handleView={handleView}
                                                        handleEdit={handleEdit}
                                                        handleDelete={handleDelete}
                                                        deleteAsset={deleteAsset}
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
