/**
 * testcases/page.tsx — Test Cases List Page
 *
 * Hierarchical tree-table of all test cases across engagements, with
 * parent/child nesting and expand/collapse controls. Columns: title
 * (indented by depth), category (colour-coded badge), unresolved
 * discussions, execution status (Pending/Executed), and result
 * (Pass/Fail). Supports:
 *  - Full-text search with automatic tree expansion to show matches
 *  - Expand All / Collapse All with localStorage persistence
 *  - Per-row actions: view, add sub-test case, edit, delete
 *  - Real-time WebSocket updates for test case CRUD events
 *  - Deletion warns about children being promoted to root level
 *  - Filters (result, detection, category, created range, tag, engagement,
 *    client) in the URL (lib/list-filters); while filtering the list is
 *    flat, like a search
 *  - Saved views (personal, pinned ones as chips)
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
import { DetectionResultBadge } from '@/components/testcases/detection-result';
import { useState, useEffect, useMemo, useRef, Suspense } from 'react';
import { useRouter } from 'next/navigation';
import { useCanDelete, useCanEdit, usePermission } from '@/lib/hooks/use-permissions';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { PageShell, PageHeader } from '@/components/layout/page-shell';
import { PageReminder } from '@/components/page-reminder';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { ResultCount } from '@/components/ui/result-count';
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
import { Plus, Search, Eye, Pencil, Trash2, CheckSquare, MessageSquare, ChevronRight, ChevronDown, CornerDownRight } from 'lucide-react';
import { useTestCasesPage, useTestCaseFacets, useDeleteTestCase, buildTestCaseTree, flattenTree, TestCaseTreeNode, type TestCase } from '@/lib/hooks/use-testcases';
import { useListParams } from '@/lib/hooks/use-list-params';
import { useListPaging } from '@/lib/hooks/use-list-paging';
import { LIST_ROW_CAPS } from '@/lib/list-row-caps';
import { type ParamSpec } from '@/lib/list-params';
import {
    TESTCASE_FILTERS, TESTCASE_RESULTS, TESTCASE_RESULT_LABELS, clearedFilters, filterKeys, filtersToApiParams,
    hasActiveFilters, pruneFilters, type TestCaseFilters,
} from '@/lib/list-filters';
import { ListFilterBar, FilterField, useScopeReference } from '@/components/lists/list-filter-bar';
import { SavedViewsBar } from '@/components/lists/saved-views-bar';
import { MultiSelectFilter } from '@/components/ui/multi-select-filter';
import { DateRangeFilter } from '@/components/ui/date-range-filter';
import { useTags } from '@/lib/hooks/use-tags';
import { useDetectionResultCatalog, useDetectionResults } from '@/lib/hooks/use-detection-results';
import Link from 'next/link';
import { Tag as TagIcon } from 'lucide-react';
import { useDebounce } from '@/lib/hooks/use-debounce';
import { ListPagination } from '@/components/ui/list-pagination';
import { useHasPermissionSomewhere } from '@/lib/hooks/use-engagements';
import { toast } from 'sonner';
import { useConfirmDialog, getErrorMessage } from '@/components/ui/confirm-dialog';
import { useLiveInvalidate } from '@/lib/hooks/use-collaboration';
import { track } from '@/lib/usage-features';
import { useTypeColor } from '@/lib/hooks/use-configurable-types';
import { testcaseCategoryIcon, typeBadgeStyle } from '@/lib/type-style';
import { pluralize } from '@/lib/utils';
import { TruncatedText, recordDetail } from '@/components/ui/record-label';

const PAGE_SPEC = {
    q: { kind: 'string' },
    page: { kind: 'int', default: 1, min: 1 },
    size: { kind: 'int', default: 50, min: 1, max: 500 },
    ...TESTCASE_FILTERS,
} satisfies ParamSpec;

// useSearchParams (the list's URL state) needs a Suspense boundary for the
// production build's prerender.
/** A row's Add Sub-Test Case / Edit / Delete, each shown only with the
 *  permission its endpoint checks on the row's engagement (the owner rule
 *  for edit and delete). Rows come from many engagements. */
function TestCaseRowActions({ tc, onDelete, deleting }: { tc: Pick<TestCase, 'id' | 'title' | 'engagement_id' | 'engagement_name' | 'created_by'>; onDelete: () => void; deleting: boolean }) {
    const router = useRouter();
    const canCreate = usePermission(tc.engagement_id, 'testcase_create');
    const canEdit = useCanEdit(tc.engagement_id, 'testcase', tc.created_by);
    const canDelete = useCanDelete(tc.engagement_id, 'testcase', tc.created_by);
    return (
        <RowActionsMenu actions={[
            { label: 'Open', icon: Eye, onSelect: () => router.push(`/testcases/${tc.id}`) },
            { label: 'Add sub-test case', icon: Plus, onSelect: () => router.push(`/testcases/new?parentId=${tc.id}&engagementId=${tc.engagement_id}`), hidden: !canCreate },
            { label: 'Edit', icon: Pencil, onSelect: () => router.push(`/testcases/${tc.id}/edit`), hidden: !canEdit },
            { label: 'Delete', icon: Trash2, onSelect: onDelete, destructive: true, hidden: !canDelete, disabled: deleting },
        ]} pin={{ kind: 'testcase', id: tc.id, label: tc.title, engagementId: tc.engagement_id, engagementName: tc.engagement_name ?? null }} />
    );
}

export default function TestCasesPage() {
    return <Suspense fallback={null}><TestCasesList /></Suspense>;
}

function TestCasesList() {
    const router = useRouter();
    const [p, setP] = useListParams(PAGE_SPEC);
    const paging = useListPaging({ maxRows: LIST_ROW_CAPS.testcases.max, page: p.page, size: p.size, setPage: (n) => setP({ page: n }), setSize: (n) => setP({ size: n }), resetKey: p });
    const [searchTerm, setSearchTerm] = useState(p.q);
    const debouncedSearch = useDebounce(searchTerm, 300);
    useEffect(() => { if (debouncedSearch !== p.q) setP({ q: debouncedSearch }); }, [debouncedSearch]); // eslint-disable-line react-hooks/exhaustive-deps
    useEffect(() => { setSearchTerm(p.q); }, [p.q]);
    const [expandedIds, setExpandedIds] = useState<Set<string>>(new Set());
    const tcInitialized = useRef(false);

    // Filters from the URL, less any value that no longer resolves (a
    // deleted tag or detection result, an engagement / client the caller
    // can't see). The request waits for the lists an id filter is checked
    // against.
    const scope = useScopeReference();
    const { data: tags } = useTags('testcase');
    const { data: detectionCatalog } = useDetectionResultCatalog();
    const detection = useDetectionResults();
    const filters = useMemo(() => pruneFilters(
        Object.fromEntries(filterKeys('testcases').map((k) => [k, p[k]])) as TestCaseFilters,
        {
            engagement_id: scope.engagementIds, client_id: scope.clientIds,
            tag: tags?.map((t) => t.id), detection: detectionCatalog?.results.map((r) => r.key),
        },
    ), [p, scope.engagementIds, scope.clientIds, tags, detectionCatalog]);
    const referencesReady = (!p.engagement_id.length || !!scope.engagementIds)
        && (!p.client_id.length || !!scope.clientIds) && (!p.tag.length || !!tags);
    const filtering = hasActiveFilters('testcases', filters);
    const flat = !!p.q || filtering;

    // Not searching or filtering: a page of top-level test cases with their
    // descendants (the tree). Otherwise a flat page of matches (a filtered
    // tree would show unmatched descendants).
    const { data: page, isLoading, isFetching, error, refetch } = useTestCasesPage({
        q: p.q || undefined, tree: !flat || undefined, sort_by: 'title', sort_order: 'asc',
        ...paging.request,
        ...filtersToApiParams(filters),
    }, referencesReady);
    const testcases = useMemo(() => page?.rows ?? [], [page]);
    const total = page?.total ?? 0;
    const { data: facets } = useTestCaseFacets();
    const deleteTestCase = useDeleteTestCase();
    const { confirm, ConfirmDialog } = useConfirmDialog();
    const categoryColor = useTypeColor('testcase');

    // ── Live updates via WebSocket ───────────────────────────────
    useLiveInvalidate({ types: ['testcase'], keys: [['testcases']] });

    // Build tree from flat list
    const tree = useMemo(() => buildTestCaseTree(testcases), [testcases]);

    // Load saved state from localStorage on mount, or auto-expand if no saved state
    useEffect(() => {
        if (tcInitialized.current || testcases.length === 0) return;
        tcInitialized.current = true;

        const saved = readPref('redwire_tc_expanded');
        if (saved) {
            try {
                const parsed = JSON.parse(saved);
                if (Array.isArray(parsed)) {
                    setExpandedIds(new Set(parsed));
                    return;
                }
            } catch { /* ignore */ }
        }
        // No saved state — auto-expand all parents
        const allParentIds = new Set(
            testcases
                .filter(tc => testcases.some(child => child.parent_id === tc.id))
                .map(tc => tc.id)
        );
        setExpandedIds(allParentIds);
    }, [testcases]);

    // Persist expanded state (only after initialization)
    useEffect(() => {
        if (!tcInitialized.current) return;
        writePref('redwire_tc_expanded', JSON.stringify([...expandedIds]));
    }, [expandedIds]);

    // Flatten for rendering
    const displayRows = useMemo(() => {
        if (flat) return testcases.map((tc) => ({ ...tc, children: [], depth: 0 }) as TestCaseTreeNode);
        return flattenTree(tree, expandedIds);
    }, [tree, expandedIds, flat, testcases]);

    // No count before the first load: draw the rows (and pager) the list
    // showed last time, per view (a tree page also holds its descendants).
    const bodyRef = useRef<HTMLTableSectionElement>(null);
    const expected = useExpectedRows(flat ? 'testcases:flat' : 'testcases:tree', {
        cap: flat ? paging.request.limit : LIST_ROW_CAPS.testcases.max, fallback: 10,
        rendered: isLoading || error ? undefined : displayRows.length, total, bodyRef,
    });

    const toggleExpand = (id: string) => {
        setExpandedIds(prev => {
            const next = new Set(prev);
            if (next.has(id)) {
                next.delete(id);
            } else {
                next.add(id);
            }
            return next;
        });
    };

    const expandAll = () => {
        const allParentIds = new Set(
            testcases
                .filter(tc => testcases.some(child => child.parent_id === tc.id))
                .map(tc => tc.id)
        );
        setExpandedIds(allParentIds);
    };

    const collapseAll = () => {
        setExpandedIds(new Set());
    };

    const handleDelete = async (id: string) => {
        const hasChildren = testcases.some(tc => tc.parent_id === id);
        if (hasChildren) {
            const childCount = testcases.filter(tc => tc.parent_id === id).length;
            const result = await confirm({
                title: 'Delete Test Case with Children',
                description: `This test case has ${childCount} direct ${pluralize(childCount, 'sub-test case')}. What would you like to do?`,
                confirmLabel: 'Delete All (with children)',
                variant: 'destructive',
                extraAction: {
                    label: 'Delete Only This',
                    variant: 'outline' as const,
                },
            });
            if (result === false) return;
            const cascade = result === true;
            try {
                await deleteTestCase.mutateAsync({ id, cascade });
                toast.success(cascade ? 'Test case and all children deleted' : 'Test case deleted (children moved to root)');
                refetch();
            } catch (error) {
                toast.error(getErrorMessage(error, 'Failed to delete test case'));
            }
        } else {
            const confirmed = await confirm({
                title: 'Delete Test Case',
                description: 'Are you sure you want to delete this test case?',
            });
            if (!confirmed) return;
            try {
                await deleteTestCase.mutateAsync({ id });
                toast.success('Test case deleted');
                refetch();
            } catch (error) {
                toast.error(getErrorMessage(error, 'Failed to delete test case'));
            }
        }
    };

    const canCreateAny = useHasPermissionSomewhere('testcase_create');

    return (
        <DashboardLayout>
            <PageShell>
                {/* Page Header */}
                <PageHeader icon={CheckSquare} title="Test Cases" actions={<>
                    {canCreateAny && <Button {...track('testcase.create')} onClick={() => router.push('/testcases/new')} className="bg-primary hover:bg-primary/90 text-white shadow-lg shadow-primary/20">
                        <Plus className="h-4 w-4 mr-2" />
                        New Test Case
                    </Button>}
                </>} />
                <PageReminder slot="page.testcases" />

                <SavedViewsBar resource="testcases" />

                {/* Search, Filters & Tree Controls */}
                <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                    <CardContent className="pt-6 space-y-4">
                        <div className="flex gap-3">
                            <div className="relative flex-1">
                                <Search className="absolute left-3 top-1/2 transform -translate-y-1/2 h-4 w-4 text-slate-400" />
                                <Input
                                    placeholder="Search test cases…"
                                    value={searchTerm}
                                    onChange={(e) => setSearchTerm(e.target.value)}
                                    className="pl-10 bg-slate-800/50 border-slate-700 text-white focus:ring-primary focus:border-primary"
                                />
                            </div>
                            {flat && <ResultCount count={total} total={facets?.total} noun="test case" className="self-center" />}
                            <Button variant="outline" size="sm" onClick={expandAll} className="text-slate-300 border-slate-700 hover:bg-slate-800">
                                Expand All
                            </Button>
                            <Button variant="outline" size="sm" onClick={collapseAll} className="text-slate-300 border-slate-700 hover:bg-slate-800">
                                Collapse All
                            </Button>
                        </div>
                        <ListFilterBar
                            scope={scope}
                            engagementIds={filters.engagement_id} clientIds={filters.client_id}
                            includeDescendants={filters.include_descendants !== 'false'}
                            active={filtering}
                            onScopeChange={setP}
                            onClear={() => { setSearchTerm(''); setP({ ...clearedFilters('testcases'), q: '' }); }}
                        >
                            <FilterField label="Result">
                                <MultiSelectFilter
                                    label="Any result" countNoun="result" searchable={false}
                                    options={TESTCASE_RESULTS.map((r) => ({ value: r, label: TESTCASE_RESULT_LABELS[r] }))}
                                    selected={filters.result} onChange={(v) => setP({ result: v })}
                                />
                            </FilterField>
                            <FilterField label="Detection">
                                <MultiSelectFilter
                                    label="Any detection" countNoun="detection result"
                                    options={detection.list.map((r) => ({ value: r.key, label: r.label, color: r.color }))}
                                    selected={filters.detection} onChange={(v) => setP({ detection: v })}
                                    searchPlaceholder="Search detection results…"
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
                        </ListFilterBar>
                    </CardContent>
                </Card>

                {/* Test Cases Tree Table */}
                <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs shadow-xl overflow-hidden">
                    <CardHeader>
                        <CardTitle className="text-white">
                            All Test Cases {facets && `(${facets.total})`}
                        </CardTitle>
                    </CardHeader>
                    <CardContent className="px-0 pt-0">
                        <LoadSwap loading={isLoading}>
                            {isLoading ? (
                                <div className="border-t border-slate-800">
                                    <TableRowsSkeleton rows={expected.rows} rowHeight={expected.rowHeight ?? 65} emptyHeader emptyHeight={160}
                                        className="px-4" label="Loading test cases" />
                                    <ListPagination className="px-6" {...paging.pager} total={expected.total ?? 0} placeholder />
                                </div>
                            ) : error ? (
                                <QueryError title="Couldn't load test cases" error={error} onRetry={() => { void refetch(); }} />
                            ) : (
                                <div className="border-t border-slate-800">
                                    <Table>
                                        <TableHeader className="bg-slate-800/30">
                                            <TableRow className="border-slate-800 hover:bg-transparent">
                                                <TableHead className="text-slate-300 font-semibold pl-6">
                                                    Title
                                                </TableHead>
                                                <TableHead className="text-slate-300 font-semibold">
                                                    Category
                                                </TableHead>
                                                <TableHead className="text-slate-300 font-semibold">Engagement</TableHead>
                                                <TableHead className="text-slate-300 font-semibold">Client</TableHead>
                                                <TableHead className="text-slate-300 font-semibold">Discussions</TableHead>
                                                <TableHead className="text-slate-300 font-semibold">
                                                    Status
                                                </TableHead>
                                                <TableHead className="text-slate-300 font-semibold">Result</TableHead>
                                                <TableHead className="text-slate-300 font-semibold">Detection</TableHead>
                                                <CustomFieldListHeads entity="testcase" />
                                                <TableHead className="text-right text-slate-300 font-semibold pr-6">Actions</TableHead>
                                            </TableRow>
                                        </TableHeader>
                                        <TableBody ref={bodyRef}>
                                            {displayRows.length === 0 ? (
                                                <TableRow>
                                                    <TableCell colSpan={9} className="p-0">
                                                        <EmptyState icon={CheckSquare} title={filtering ? 'No test cases match your filters' : p.q ? 'No test cases match your search' : 'No test cases yet'} />
                                                    </TableCell>
                                                </TableRow>
                                            ) : (
                                                displayRows.map((tc) => {
                                                    const hasChildren = tc.children.length > 0;
                                                    const isExpanded = expandedIds.has(tc.id);
                                                    const depthPadding = 24 + tc.depth * 28; // base 24px + 28px per level

                                                    return (
                                                        <TableRow
                                                            key={tc.id}
                                                            className="border-slate-800 hover:bg-slate-800/50 group cursor-pointer"
                                                            {...activate(() => router.push(`/testcases/${tc.id}`))}
                                                        >
                                                            <TableCell
                                                                className="font-medium text-white max-w-xs"
                                                                style={{ paddingLeft: `${depthPadding}px` }}
                                                            >
                                                                <div className="flex items-center gap-2">
                                                                    {hasChildren ? (
                                                                        <button
                                                                            onClick={(e) => { e.stopPropagation(); toggleExpand(tc.id); }}
                                                                            className="p-0.5 rounded hover:bg-slate-700/50 transition-colors shrink-0"
                                                                        >
                                                                            {isExpanded ? (
                                                                                <ChevronDown className="h-4 w-4 text-slate-400" />
                                                                            ) : (
                                                                                <ChevronRight className="h-4 w-4 text-slate-400" />
                                                                            )}
                                                                        </button>
                                                                    ) : (
                                                                        <span className="w-5 shrink-0">
                                                                            {tc.depth > 0 && (
                                                                                <CornerDownRight className="h-3.5 w-3.5 text-slate-600" />
                                                                            )}
                                                                        </span>
                                                                    )}
                                                                    <TruncatedText text={tc.title} />
                                                                </div>
                                                            </TableCell>
                                                            <TableCell>
                                                                {(() => { const Icon = testcaseCategoryIcon(tc.category); return (
                                                                    <Badge className="gap-1.5 border" style={typeBadgeStyle(categoryColor(tc.category))}>
                                                                        <Icon className="h-3 w-3" />{tc.category}
                                                                    </Badge>
                                                                ); })()}
                                                            </TableCell>
                                                            <TableCell className="text-sm max-w-[12rem]">
                                                                <Link href={`/engagements/${tc.engagement_id}`} onClick={(e) => e.stopPropagation()}
                                                                    className="block min-w-0 text-slate-300 hover:text-primary hover:underline underline-offset-4">
                                                                    <TruncatedText text={tc.engagement_name ?? '—'} detail={tc.engagement_name ? recordDetail('Engagement', tc.client_name) : undefined} />
                                                                </Link>
                                                            </TableCell>
                                                            <TableCell className="text-slate-400 text-sm max-w-[10rem]">
                                                                <TruncatedText text={tc.client_name || '—'} />
                                                            </TableCell>
                                                            <TableCell>
                                                                {tc.unresolved_thread_count && tc.unresolved_thread_count > 0 ? (
                                                                    <div className="flex items-center gap-2 text-amber-400">
                                                                        <MessageSquare className="h-4 w-4" />
                                                                        <span className="text-sm font-medium">{tc.unresolved_thread_count}</span>
                                                                    </div>
                                                                ) : (
                                                                    <span className="text-slate-600 text-sm">—</span>
                                                                )}
                                                            </TableCell>
                                                            <TableCell>
                                                                {tc.is_executed ? (
                                                                    <Badge className="bg-green-500/10 text-green-400 border-green-500/20">Executed</Badge>
                                                                ) : (
                                                                    <Badge variant="outline" className="text-slate-400">Pending</Badge>
                                                                )}
                                                            </TableCell>
                                                            <TableCell>
                                                                {tc.is_executed ? (
                                                                    tc.is_successful ? (
                                                                        <Badge className="bg-green-500/10 text-green-400 border-green-500/20">Pass</Badge>
                                                                    ) : (
                                                                        <Badge className="bg-red-500/10 text-red-400 border-red-500/20">Fail</Badge>
                                                                    )
                                                                ) : '—'}
                                                            </TableCell>
                                                            <TableCell><DetectionResultBadge value={tc.detection_result} /></TableCell>
                                                            <CustomFieldListCells entity="testcase" value={tc.custom_fields} />
                                                            <TableCell className="text-right pr-6">
                                                                <div className="flex justify-end gap-1">
                                                                    <TestCaseRowActions
                                                                        tc={tc}
                                                                        onDelete={() => handleDelete(tc.id)}
                                                                        deleting={deleteTestCase.isPending}
                                                                    />
                                                                </div>
                                                            </TableCell>
                                                        </TableRow>
                                                    );
                                                })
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
