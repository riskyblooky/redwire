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
 */
'use client';

import { readPref, writePref } from '@/lib/prefs';
import { DetectionResultBadge } from '@/components/testcases/detection-result';
import { useState, useEffect, useMemo, useRef, Suspense } from 'react';
import { useRouter } from 'next/navigation';
import { useCanDelete, useCanEdit, usePermission } from '@/lib/hooks/use-permissions';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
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
import {
    Plus, Search, Eye, Edit, Trash2, CheckSquare, MessageSquare,
    ChevronRight, ChevronDown, CornerDownRight
} from 'lucide-react';
import { useTestCasesPage, useTestCaseFacets, useDeleteTestCase, buildTestCaseTree, flattenTree, TestCaseTreeNode } from '@/lib/hooks/use-testcases';
import { useListParams } from '@/lib/hooks/use-list-params';
import { toSkipLimit, type ParamSpec } from '@/lib/list-params';
import { useDebounce } from '@/lib/hooks/use-debounce';
import { ListPagination } from '@/components/ui/list-pagination';
import { useEngagements, useHasPermissionSomewhere } from '@/lib/hooks/use-engagements';
import { toast } from 'sonner';
import { useConfirmDialog, getErrorMessage } from '@/components/ui/confirm-dialog';
import { useLiveInvalidate } from '@/lib/hooks/use-collaboration';
import { Spinner } from '@/components/ui/spinner';

const categoryLabels: Record<string, string> = {
    RECONNAISSANCE: 'Reconnaissance',
    SCANNING: 'Scanning',
    EXPLOITATION: 'Exploitation',
    POST_EXPLOITATION: 'Post Exploitation',
    PRIVILEGE_ESCALATION: 'Privilege Escalation',
    PERSISTENCE: 'Persistence',
    LATERAL_MOVEMENT: 'Lateral Movement',
    WEB_APPLICATION: 'Web App',
    SOCIAL_ENGINEERING: 'Social Engineering',
    PHYSICAL: 'Physical',
    OTHER: 'Other',
};

const categoryColors: Record<string, string> = {
    RECONNAISSANCE: 'bg-blue-500/10 text-blue-400 border-blue-500/20',
    SCANNING: 'bg-cyan-500/10 text-cyan-400 border-cyan-500/20',
    EXPLOITATION: 'bg-red-500/10 text-red-400 border-red-500/20',
    POST_EXPLOITATION: 'bg-orange-500/10 text-orange-400 border-orange-500/20',
    PRIVILEGE_ESCALATION: 'bg-purple-500/10 text-purple-400 border-purple-500/20',
    WEB_APPLICATION: 'bg-green-500/10 text-green-400 border-green-500/20',
    OTHER: 'bg-slate-500/10 text-slate-400 border-slate-500/20',
};

const PAGE_SPEC = {
    q: { kind: 'string' },
    page: { kind: 'int', default: 1, min: 1 },
    size: { kind: 'int', default: 50, min: 1, max: 500 },
} satisfies ParamSpec;

// useSearchParams (the list's URL state) needs a Suspense boundary for the
// production build's prerender.
/** A row's Add Sub-Test Case / Edit / Delete, each shown only with the
 *  permission its endpoint checks on the row's engagement (the owner rule
 *  for edit and delete). Rows come from many engagements. */
function TestCaseRowActions({ tc, onDelete, deleting }: { tc: any; onDelete: () => void; deleting: boolean }) {
    const router = useRouter();
    const canCreate = usePermission(tc.engagement_id, 'testcase_create');
    const canEdit = useCanEdit(tc.engagement_id, 'testcase', tc.created_by);
    const canDelete = useCanDelete(tc.engagement_id, 'testcase', tc.created_by);
    return (
        <>
            {canCreate && (
                <Button
                    variant="ghost" size="icon"
                    onClick={() => router.push(`/testcases/new?parentId=${tc.id}&engagementId=${tc.engagement_id}`)}
                    className="text-slate-400 hover:text-primary"
                    title="Add Sub-Test Case" aria-label="Add sub-test case"
                >
                    <Plus className="h-4 w-4" />
                </Button>
            )}
            {canEdit && (
                <Button
                    variant="ghost" size="icon"
                    onClick={() => router.push(`/testcases/${tc.id}/edit`)}
                    className="text-slate-400 hover:text-white"
                    title="Edit" aria-label="Edit test case"
                >
                    <Edit className="h-4 w-4" />
                </Button>
            )}
            {canDelete && (
                <Button
                    variant="ghost" size="icon"
                    onClick={onDelete}
                    disabled={deleting}
                    className="text-slate-400 hover:text-red-400"
                    title="Delete" aria-label="Delete test case"
                >
                    <Trash2 className="h-4 w-4" />
                </Button>
            )}
        </>
    );
}

export default function TestCasesPage() {
    return <Suspense fallback={null}><TestCasesList /></Suspense>;
}

function TestCasesList() {
    const router = useRouter();
    const [p, setP] = useListParams(PAGE_SPEC);
    const [searchTerm, setSearchTerm] = useState(p.q);
    const debouncedSearch = useDebounce(searchTerm, 300);
    useEffect(() => { if (debouncedSearch !== p.q) setP({ q: debouncedSearch }); }, [debouncedSearch]); // eslint-disable-line react-hooks/exhaustive-deps
    useEffect(() => { setSearchTerm(p.q); }, [p.q]);
    const [expandedIds, setExpandedIds] = useState<Set<string>>(new Set());
    const tcInitialized = useRef(false);

    // Not searching: a page of top-level test cases with their descendants
    // (the tree). Searching: a flat page of matches, best first.
    const { data: page, isLoading, isFetching, error, refetch } = useTestCasesPage({
        q: p.q || undefined, tree: !p.q || undefined, sort_by: 'title', sort_order: 'asc',
        ...toSkipLimit(p.page, p.size),
    });
    const testcases = useMemo(() => page?.rows ?? [], [page]);
    const total = page?.total ?? 0;
    const { data: facets } = useTestCaseFacets();
    const deleteTestCase = useDeleteTestCase();
    const { confirm, ConfirmDialog } = useConfirmDialog();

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
        if (p.q) return testcases.map((tc) => ({ ...tc, children: [], depth: 0 }) as TestCaseTreeNode);
        return flattenTree(tree, expandedIds);
    }, [tree, expandedIds, p.q, testcases]);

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
                description: `This test case has ${childCount} direct sub-test case${childCount !== 1 ? 's' : ''}. What would you like to do?`,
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
            } catch (error: any) {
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
                refetch();
            } catch (error: any) {
                toast.error(getErrorMessage(error, 'Failed to delete test case'));
            }
        }
    };

    const canCreateAny = useHasPermissionSomewhere('testcase_create');

    return (
        <DashboardLayout>
            <div className="p-6 space-y-6">
                {/* Page Header */}
                <div className="flex items-center justify-between">
                    <div>
                        <h1 className="text-3xl font-bold text-white flex items-center gap-3">
                            <CheckSquare className="h-8 w-8 text-primary" />
                            Test Cases
                        </h1>
                    </div>
                    {canCreateAny && <Button onClick={() => router.push('/testcases/new')} className="bg-primary hover:bg-primary/90 text-white shadow-lg shadow-primary/20">
                        <Plus className="h-4 w-4 mr-2" />
                        New Test Case
                    </Button>}
                </div>

                {/* Search & Tree Controls */}
                <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                    <CardContent className="pt-6">
                        <div className="flex gap-3">
                            <div className="relative flex-1">
                                <Search className="absolute left-3 top-1/2 transform -translate-y-1/2 h-4 w-4 text-slate-400" />
                                <Input
                                    placeholder="Search test cases..."
                                    value={searchTerm}
                                    onChange={(e) => setSearchTerm(e.target.value)}
                                    className="pl-10 bg-slate-800/50 border-slate-700 text-white focus:ring-primary focus:border-primary"
                                />
                            </div>
                            {p.q && <ResultCount count={total} total={facets?.total} noun="test case" className="self-center" />}
                            <Button variant="outline" size="sm" onClick={expandAll} className="text-slate-300 border-slate-700 hover:bg-slate-800">
                                Expand All
                            </Button>
                            <Button variant="outline" size="sm" onClick={collapseAll} className="text-slate-300 border-slate-700 hover:bg-slate-800">
                                Collapse All
                            </Button>
                        </div>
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
                        {isLoading ? (
                            <div className="flex items-center justify-center py-10">
                                <Spinner size="xl" className="text-primary" />
                            </div>
                        ) : error ? (
                            <div className="text-center py-10 text-red-400">
                                Failed to load test cases.
                            </div>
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
                                    <TableBody>
                                        {displayRows.length === 0 ? (
                                            <TableRow>
                                                <TableCell colSpan={7} className="text-center text-slate-400 py-10">
                                                    No test cases found.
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
                                                        className="border-slate-800 hover:bg-slate-800/50 group"
                                                    >
                                                        <TableCell
                                                            className="font-medium text-white max-w-xs"
                                                            style={{ paddingLeft: `${depthPadding}px` }}
                                                        >
                                                            <div className="flex items-center gap-2">
                                                                {hasChildren ? (
                                                                    <button
                                                                        onClick={() => toggleExpand(tc.id)}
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
                                                                <span className="truncate">{tc.title}</span>
                                                            </div>
                                                        </TableCell>
                                                        <TableCell>
                                                            <Badge className={categoryColors[tc.category] || categoryColors.OTHER}>
                                                                {categoryLabels[tc.category] || tc.category}
                                                            </Badge>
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
                                                                <Button aria-label="View"
                                                                    variant="ghost" size="icon"
                                                                    onClick={() => router.push(`/testcases/${tc.id}`)}
                                                                    className="text-slate-400 hover:text-white"
                                                                    title="View"
                                                                >
                                                                    <Eye className="h-4 w-4" />
                                                                </Button>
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
                                    page={p.page} pageSize={p.size} total={total} isFetching={isFetching}
                                    onPageChange={(n) => setP({ page: n })} onPageSizeChange={(n) => setP({ size: n })}
                                />
                            </div>
                        )}
                    </CardContent>
                </Card>
            </div>
            <ConfirmDialog />
        </DashboardLayout>
    );
}
