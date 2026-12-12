/**
 * testcases-tab.tsx — Engagement Test Cases Tab
 *
 * Hierarchical (tree) view of test cases with drag-and-drop reordering
 * (via @dnd-kit). Supports two modes:
 *  - Tree view (default: sort=title, order=asc) — shows parent/child
 *    nesting with expand/collapse, indent guides, and DnD handles
 *  - Flat table — activates when searching or sorting by non-title field
 *
 * Features include:
 *  - Runbook import dialog (applies a template tree as test cases)
 *  - Move-in-tree dialog for reparenting test cases
 *  - Per-row action menu: add sub-test case, link finding/asset/intel/
 *    infra, create vault item, quick-add cleanup, edit, delete
 *  - Expand/collapse all toggle, search with child-match propagation
 *  - Sort preferences and expanded-node state persisted to localStorage
 */
'use client';

import { EmptyState } from '@/components/ui/empty-state';
import { QueryError } from '@/components/ui/query-error';
import { readPref, writePref } from '@/lib/prefs';
import { DetectionResultBadge } from '@/components/testcases/detection-result';
import { useDetectionResults } from '@/lib/hooks/use-detection-results';
import { useState, useMemo, useEffect, useRef, useCallback } from 'react';
import { useColumnVisibility, ColumnDef } from '@/lib/hooks/use-column-visibility';
import { CustomFieldListHeads, CustomFieldListCells, useCustomFieldListDefs, customFieldColumnDefs } from '@/components/custom-fields/custom-field-list-columns';
import { ColumnToggle } from '@/components/ui/column-toggle';
import { useRouter } from 'next/navigation';
import { Search, Plus, Bug, ArrowUpDown, ArrowUp, ArrowDown, Lock, Sparkles, Server, MoreVertical, Trash2, Pencil, MessageSquare, StickyNote, Radar, Paperclip, CheckSquare, ChevronDown, ChevronRight, CornerDownRight, GripVertical, FolderTree, TreePine, Table2, ArrowUpCircle, GitBranch, Settings, Filter, X } from 'lucide-react';
import { cn, pluralize } from '@/lib/utils';
import { toast } from 'sonner';
import { ResultCount } from '@/components/ui/result-count';
import {
    useTestCases, useTestCasesPage, useTestCaseFacets, useDeleteTestCase, useUpdateTestCase, buildTestCaseTree, flattenTree, TestCaseTreeNode,
} from '@/lib/hooks/use-testcases';
import { useTags } from '@/lib/hooks/use-findings';
import { MultiSelectFilter } from '@/components/ui/multi-select-filter';
import { Tag as TagIcon } from 'lucide-react';
import {
    useLinkTestCaseToFinding, useUnlinkTestCaseFromFinding, useLinkTestCaseToAsset, useUnlinkTestCaseFromAsset, useLinkTestCaseToVaultItem, useUnlinkTestCaseFromVaultItem, useLinkTestCaseToCleanup, useUnlinkTestCaseFromCleanup,
} from '@/lib/hooks/use-entity-links';
import { LinkEntityDialog, LinkedIdMap, LinkResourceType } from '@/components/ui/link-entity-dialog';
import { EvidenceQuickAddDialog } from '@/components/ui/evidence-quick-add-dialog';
import { useEngagementNoteLinks, type NoteLinkRef } from '@/lib/hooks/use-notes';
import type { QuickLinkTarget } from './quick-create-dialogs';
import { usePermission, useCanEdit, useCanDelete, useEngagementAccess } from '@/lib/hooks/use-permissions';
import { useConfirmDialog, getErrorMessage } from '@/components/ui/confirm-dialog';
import { useEngagementIntelInfraLinks } from '@/lib/hooks/use-intel';
import { useRunbooks, useApplyRunbook, Runbook, RunbookItem } from '@/lib/hooks/use-runbooks';
import { useConfigurableTypes, useTypeColor } from '@/lib/hooks/use-configurable-types';
import { IntelDetailDialog } from '@/components/intel/intel-detail-dialog';
import { MoveTestCaseDialog } from '@/components/ui/move-testcase-dialog';
import { LinkTooltip } from '@/components/ui/link-tooltip';
import { TagList } from '@/components/ui/tag-list';
import { UserAvatar } from '@/components/ui/user-avatar';
import { displayNameFrom } from '@/lib/display-name';
import { formatDistanceToNow } from 'date-fns';
import { parseUTCDate } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Badge } from '@/components/ui/badge';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import {
    Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from '@/components/ui/dialog';
import {
    DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuSub, DropdownMenuSubContent, DropdownMenuSubTrigger, DropdownMenuPortal, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { Link2 } from 'lucide-react';
import {
    Tooltip as RadixTooltip, TooltipContent as RadixTooltipContent, TooltipProvider as RadixTooltipProvider, TooltipTrigger as RadixTooltipTrigger,
} from '@/components/ui/tooltip';
import {
    Popover, PopoverContent, PopoverTrigger,
} from '@/components/ui/popover';
import {
    Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from '@/components/ui/select';
import { Checkbox } from '@/components/ui/checkbox';
import { TestCaseDetailSheet } from '@/components/engagements/testcase-detail-sheet';
import { ChainLinksDialog } from '@/components/engagements/chain-links-section';
import { useListParams } from '@/lib/hooks/use-list-params';
import { toSkipLimit, type ParamSpec } from '@/lib/list-params';
import { useDebounce } from '@/lib/hooks/use-debounce';
import { ListPagination } from '@/components/ui/list-pagination';
import {
    DndContext, closestCenter, DragOverlay, DragStartEvent, DragEndEvent, PointerSensor, useSensor, useSensors, useDroppable,
} from '@dnd-kit/core';
import {
    SortableContext, useSortable, verticalListSortingStrategy,
} from '@dnd-kit/sortable';
import { CSS } from '@dnd-kit/utilities';
import { apiErrorMessage } from '@/lib/api';
import { Spinner, PageLoader } from '@/components/ui/spinner';
import { testcaseCategoryIcon, typeBadgeStyle } from '@/lib/type-style';
import { formatDateTime } from '@/lib/dates';
import { track } from '@/lib/usage-features';
import { activate } from '@/lib/a11y';

// ── Constants ────────────────────────────────────────────────────────

const SortIcon = ({ field, currentField, order }: { field: string; currentField: string; order: 'asc' | 'desc' }) => {
    if (currentField !== field) return <ArrowUpDown className="h-3 w-3 ml-1 opacity-50" />;
    return order === 'asc' ? <ArrowUp className="h-3 w-3 ml-1" /> : <ArrowDown className="h-3 w-3 ml-1" />;
};

// Dropping a test case here un-nests it (parent_id → null). Dropping onto a row
// still re-parents under that row; this zone is the only target that means
// "top level", so it's the way to move a child back out of its parent.
const ROOT_DROP_ID = '__tc_root__';
const RootDropZone = () => {
    const { setNodeRef, isOver } = useDroppable({ id: ROOT_DROP_ID });
    return (
        <div
            ref={setNodeRef}
            className={cn(
                "mb-2 flex items-center justify-center gap-2 rounded-lg border border-dashed py-2.5 text-xs font-medium transition-colors",
                isOver
                    ? "border-primary bg-primary/10 text-primary"
                    : "border-slate-700 bg-slate-800/30 text-slate-400"
            )}
        >
            <ArrowUpCircle className="h-3.5 w-3.5" />
            Drop here to move to the top level
        </div>
    );
};

/** Single test case table row with tree-indent, DnD handle, category badge, status, and action menu. */
interface TestCaseRowProps {
    testcase: TestCaseTreeNode;
    engagementId: string;
    depth?: number;
    hasChildren?: boolean;
    isExpanded?: boolean;
    onToggleExpand?: (id: string) => void;
    onAddVaultItem: (target: QuickLinkTarget) => void;
    onAddCleanup: (target: QuickLinkTarget) => void;
    onMove?: (target: { id: string; title: string; parent_id: string | null }) => void;
    noteItems?: NoteLinkRef[];
    isDraggable?: boolean;
    col?: (key: string) => boolean;
    onViewDetail?: (testcaseId: string) => void;
}

const TestCaseRow = ({ testcase, engagementId, depth = 0, hasChildren = false, isExpanded = false, onToggleExpand, onAddVaultItem, onAddCleanup, onMove, noteItems = [], isDraggable = false, col = () => true, onViewDetail }: TestCaseRowProps) => {
    const router = useRouter();
    const canEdit = useCanEdit(engagementId, 'testcase', testcase.created_by);
    const categoryColor = useTypeColor('testcase');
    const canDelete = useCanDelete(engagementId, 'testcase', testcase.created_by);
    // Each row action shows only with what its endpoint checks: links follow
    // the owner rule (canEdit), chain links need engagement_edit, quick-adds
    // their own create permission.
    const { can } = useEngagementAccess(engagementId);
    const canEditChain = can('engagement_edit');
    const canAddSub = can('testcase_create');
    const quick = { finding: can('finding_create'), vault: can('vault_create'), cleanup: can('cleanup_create'),
                    attachment: can('evidence_create') };
    const deleteTestCase = useDeleteTestCase();
    const { confirm, ConfirmDialog } = useConfirmDialog();
    // Linked intel/infra come from the shared per-engagement batch (one request
    // for the whole table) rather than a by-entity fetch per row.
    const { data: eLinks } = useEngagementIntelInfraLinks(engagementId);
    const testcaseIntelItems = eLinks?.intel?.testcase?.[testcase.id] || [];
    const testcaseInfraItems = eLinks?.infra?.testcase?.[testcase.id] || [];
    const [intelDetailId, setIntelDetailId] = useState<string | null>(null);
    const [linkDialogOpen, setLinkDialogOpen] = useState(false);
    const [evidenceDialogOpen, setEvidenceDialogOpen] = useState(false);
    const [chainDialogOpen, setChainDialogOpen] = useState(false);

    // Unified link/unlink wiring (matches the testcase detail sheet pattern)
    const linkFinding = useLinkTestCaseToFinding();
    const unlinkFinding = useUnlinkTestCaseFromFinding();
    const linkAsset = useLinkTestCaseToAsset();
    const unlinkAsset = useUnlinkTestCaseFromAsset();
    const linkVault = useLinkTestCaseToVaultItem();
    const unlinkVault = useUnlinkTestCaseFromVaultItem();
    const linkCleanup = useLinkTestCaseToCleanup();
    const unlinkCleanup = useUnlinkTestCaseFromCleanup();

    const handleEntityLink = async (type: LinkResourceType, resourceId: string) => {
        if (type === 'findings') await linkFinding.mutateAsync({ entityId: testcase.id, resourceId });
        if (type === 'assets') await linkAsset.mutateAsync({ entityId: testcase.id, resourceId });
        if (type === 'vault_items') await linkVault.mutateAsync({ entityId: testcase.id, resourceId });
        if (type === 'cleanup_artifacts') await linkCleanup.mutateAsync({ entityId: testcase.id, resourceId });
    };
    const handleEntityUnlink = async (type: LinkResourceType, resourceId: string) => {
        if (type === 'findings') await unlinkFinding.mutateAsync({ entityId: testcase.id, resourceId });
        if (type === 'assets') await unlinkAsset.mutateAsync({ entityId: testcase.id, resourceId });
        if (type === 'vault_items') await unlinkVault.mutateAsync({ entityId: testcase.id, resourceId });
        if (type === 'cleanup_artifacts') await unlinkCleanup.mutateAsync({ entityId: testcase.id, resourceId });
    };

    const linkedIds: LinkedIdMap = {
        findings: new Set((testcase.findings ?? []).map((f) => f.id)),
        testcases: new Set(),
        assets: new Set((testcase.assets ?? []).map((a) => a.id)),
        vault_items: new Set((testcase.vault_items ?? []).map((v) => v.id)),
        cleanup_artifacts: new Set((testcase.cleanup_artifacts ?? []).map((c) => c.id)),
        intel: new Set(testcaseIntelItems.map((i) => i.id)),
        infra: new Set(testcaseInfraItems.map((i) => i.id)),
    };

    const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({
        id: testcase.id,
        disabled: !isDraggable,
    });
    const sortableStyle = isDraggable ? {
        transform: CSS.Transform.toString(transform),
        transition,
        opacity: isDragging ? 0.4 : 1,
        position: 'relative' as const,
        zIndex: isDragging ? 50 : undefined,
    } : {};

    const handleDelete = async (e: React.MouseEvent) => {
        e.stopPropagation();
        if (hasChildren) {
            // Count descendants for the prompt
            const childCount = testcase.children?.length || 0;
            const result = await confirm({
                title: 'Delete Test Case with Children',
                description: `"${testcase.title}" has ${childCount} direct ${pluralize(childCount, 'sub-test case')}. What would you like to do?`,
                confirmLabel: 'Delete All (with children)',
                variant: 'destructive',
                extraAction: {
                    label: 'Delete Only This',
                    variant: 'outline' as const,
                },
            });
            if (result === false) return; // cancelled
            const cascade = result === true; // true = Delete All, 'extra' = Delete Only This
            try {
                await deleteTestCase.mutateAsync({ id: testcase.id, cascade });
                toast.success(cascade ? 'Test case and all children deleted' : 'Test case deleted (children moved to root)');
            } catch (error) {
                console.error('Failed to delete test case:', error);
                toast.error(getErrorMessage(error, 'Failed to delete test case'));
            }
        } else {
            const confirmed = await confirm({
                title: 'Delete Test Case',
                description: 'Are you sure you want to delete this test case? This action cannot be undone.',
            });
            if (!confirmed) return;
            try {
                await deleteTestCase.mutateAsync({ id: testcase.id });
                toast.success('Test case deleted');
            } catch (error) {
                console.error('Failed to delete test case:', error);
                toast.error(getErrorMessage(error, 'Failed to delete test case'));
            }
        }
    };

    const depthPadding = 16 + depth * 24;

    return (
        <>
            <ConfirmDialog />
            <TableRow
                ref={isDraggable ? setNodeRef : undefined}
                style={sortableStyle}
                className={cn("border-slate-800 hover:bg-slate-800/50 cursor-pointer group", isDragging && "bg-slate-800/80 shadow-lg shadow-primary/10")}
                {...activate(() => onViewDetail ? onViewDetail(testcase.id) : router.push(`/testcases/${testcase.id}?engagementId=${engagementId}&tab=testcases`))}
            >
                <TableCell className="font-medium text-white" style={{ paddingLeft: `${depthPadding}px` }}>
                    <div className="flex items-center gap-1.5">
                        {isDraggable && (
                            <button aria-label="Drag to reorder" {...attributes} {...listeners} className="p-0.5 rounded hover:bg-slate-700/50 cursor-grab active:cursor-grabbing text-slate-600 hover:text-slate-300 transition-colors shrink-0 touch-none opacity-0 group-hover:opacity-100" onClick={(e) => e.stopPropagation()} style={{ opacity: isDragging ? 1 : undefined }}>
                                <GripVertical className="h-3.5 w-3.5" />
                            </button>
                        )}
                        {hasChildren ? (
                            <button aria-label={isExpanded ? 'Collapse' : 'Expand'} aria-expanded={isExpanded} onClick={(e) => { e.stopPropagation(); onToggleExpand?.(testcase.id); }} className="p-0.5 rounded hover:bg-slate-700/50 transition-colors shrink-0">
                                {isExpanded ? <ChevronDown className="h-4 w-4 text-slate-400" /> : <ChevronRight className="h-4 w-4 text-slate-400" />}
                            </button>
                        ) : (
                            <span className="w-5 shrink-0">{depth > 0 && <CornerDownRight className="h-3.5 w-3.5 text-slate-600" />}</span>
                        )}
                        <span className="truncate max-w-[200px] md:max-w-[300px] lg:max-w-[420px] xl:max-w-[560px] 2xl:max-w-[760px]" title={testcase.title}>{testcase.title}</span>
                    </div>
                </TableCell>
                {col('category') && (() => { const Icon = testcaseCategoryIcon(testcase.category); return (<TableCell><Badge className="gap-1.5 py-1 px-2.5 font-bold text-[10px] uppercase tracking-wider border" style={typeBadgeStyle(categoryColor(testcase.category))}><Icon className="h-3 w-3" />{testcase.category}</Badge></TableCell>); })()}
                {col('status') && <TableCell>{testcase.is_executed ? <Badge className="bg-blue-500/20 text-blue-400">Executed</Badge> : <Badge className="bg-slate-500/20 text-slate-400">Pending</Badge>}</TableCell>}
                {col('result') && <TableCell>{testcase.is_executed ? (testcase.is_successful === true ? <Badge className="bg-green-500/20 text-green-400">Passed</Badge> : testcase.is_successful === false ? <Badge className="bg-red-500/20 text-red-400">Failed</Badge> : <Badge className="bg-slate-500/20 text-slate-300">No verdict</Badge>) : <span className="text-slate-500">-</span>}</TableCell>}
                {col('detection') && <TableCell><DetectionResultBadge value={testcase.detection_result} /></TableCell>}
                {col('discussions') && <TableCell>
                    {testcase.unresolved_thread_count && testcase.unresolved_thread_count > 0 ? (
                        <div className="flex items-center gap-2 text-amber-400"><MessageSquare className="h-4 w-4" /><span className="text-sm font-medium">{testcase.unresolved_thread_count}</span></div>
                    ) : <span className="text-slate-600 text-sm">—</span>}
                </TableCell>}
                {col('createdBy') && <TableCell className="text-slate-300 text-sm">
                    <RadixTooltipProvider delayDuration={200}><RadixTooltip><RadixTooltipTrigger asChild><div className="w-fit"><UserAvatar user={{ id: testcase.created_by, full_name: testcase.created_by_full_name, username: testcase.created_by_username || 'System', profile_photo: testcase.created_by_profile_photo }} className="h-7 w-7" /></div></RadixTooltipTrigger><RadixTooltipContent side="top"><span className="text-xs">{displayNameFrom(testcase.created_by_full_name, testcase.created_by_username, 'System')}</span></RadixTooltipContent></RadixTooltip></RadixTooltipProvider>
                </TableCell>}
                {col('created') && <TableCell className="text-slate-400">
                    <RadixTooltipProvider delayDuration={200}>
                        <RadixTooltip>
                            <RadixTooltipTrigger asChild>
                                <span className="cursor-default">{formatDistanceToNow(parseUTCDate(testcase.created_at), { addSuffix: true })}</span>
                            </RadixTooltipTrigger>
                            <RadixTooltipContent side="top"><span className="text-xs">{formatDateTime(parseUTCDate(testcase.created_at))}</span></RadixTooltipContent>
                        </RadixTooltip>
                    </RadixTooltipProvider>
                </TableCell>}
                {col('tags') && <TableCell>
                    {(testcase.tags && testcase.tags.length > 0)
                        ? <TagList tags={testcase.tags} max={3} />
                        : <span className="text-slate-600 text-sm">—</span>}
                </TableCell>}
                {col('links') && <TableCell>
                    <div className="flex items-center gap-3">
                        <LinkTooltip icon={<Bug className="h-3.5 w-3.5" />} count={testcase.findings?.length || 0} items={(testcase.findings || []).map((f) => ({ name: f.title, href: `/findings/${f.id}?engagementId=${engagementId}&tab=testcases` }))} label="Findings" colorClass="text-primary" />
                        <LinkTooltip icon={<Server className="h-3.5 w-3.5" />} count={testcase.assets?.length || 0} items={(testcase.assets || []).map((a) => ({ name: a.name, href: `/assets/${a.id}?engagementId=${engagementId}&tab=testcases` }))} label="Assets" colorClass="text-cyan-400" />
                        <LinkTooltip icon={<Lock className="h-3.5 w-3.5" />} count={testcase.vault_items?.length || 0} items={(testcase.vault_items || []).map((v) => ({ name: v.name }))} label="Vault Items" colorClass="text-amber-400" />
                        <LinkTooltip icon={<Sparkles className="h-3.5 w-3.5" />} count={testcase.cleanup_artifacts?.length || 0} items={(testcase.cleanup_artifacts || []).map((c) => ({ name: c.title }))} label="Cleanup Artifacts" colorClass="text-lime-400" />
                        <LinkTooltip icon={<Paperclip className="h-3.5 w-3.5" />} count={testcase.evidence?.length || 0} items={(testcase.evidence || []).map((e) => ({ name: e.original_filename, href: `/engagements/${engagementId}/evidence/${e.id}` }))} label="Evidence" colorClass="text-pink-400" />
                        <LinkTooltip icon={<StickyNote className="h-3.5 w-3.5" />} count={noteItems.length} items={noteItems.map((n) => ({ name: n.title, href: `/engagements/${engagementId}?tab=notes&noteId=${n.id}` }))} label="Notes" colorClass="text-teal-400" />
                        <LinkTooltip icon={<Radar className="h-3.5 w-3.5" />} count={testcaseIntelItems.length} items={testcaseIntelItems.map((i) => ({ name: i.title, onClick: () => setIntelDetailId(i.id) }))} label="Intel" colorClass="text-cyan-400" />
                        <LinkTooltip icon={<Server className="h-3.5 w-3.5" />} count={testcaseInfraItems.length} items={testcaseInfraItems.map((i) => ({ name: i.name }))} label="Infrastructure" colorClass="text-teal-400" />
                        {(!testcase.findings || testcase.findings.length === 0) && (!testcase.assets || testcase.assets.length === 0) && (!testcase.vault_items || testcase.vault_items.length === 0) && (!testcase.cleanup_artifacts || testcase.cleanup_artifacts.length === 0) && (!testcase.evidence || testcase.evidence.length === 0) && noteItems.length === 0 && testcaseIntelItems.length === 0 && testcaseInfraItems.length === 0 && (
                            <span className="text-slate-600 text-sm">—</span>
                        )}
                    </div>
                </TableCell>}
                <CustomFieldListCells entity="testcase" value={testcase.custom_fields} isVisible={col} />
                <TableCell className="text-right">
                    <DropdownMenu>
                        <DropdownMenuTrigger asChild><Button aria-label="More actions" variant="ghost" size="icon" className="h-8 w-8 text-slate-500 hover:text-white" onClick={(e) => e.stopPropagation()}><MoreVertical className="h-4 w-4" /></Button></DropdownMenuTrigger>
                        <DropdownMenuContent className="bg-slate-900 border-slate-800 text-white" align="end">
                            {canAddSub && <DropdownMenuItem className="text-emerald-400 focus:bg-emerald-500/10 focus:text-emerald-400" {...track('testcase.create')} onClick={(e) => { e.stopPropagation(); router.push(`/testcases/new?parentId=${testcase.id}&engagementId=${engagementId}`); }}><Plus className="h-4 w-4 mr-2" />Add Sub-Test Case</DropdownMenuItem>}

                            {canEdit && <DropdownMenuItem className="text-slate-300 focus:bg-slate-800/50 focus:text-white" onClick={(e) => { e.stopPropagation(); setLinkDialogOpen(true); }}><Link2 className="h-4 w-4 mr-2" />Link…</DropdownMenuItem>}
                            <DropdownMenuItem className="text-slate-300 focus:bg-slate-800/50 focus:text-white" onClick={(e) => { e.stopPropagation(); setChainDialogOpen(true); }}><GitBranch className="h-4 w-4 mr-2" />Attack Chain</DropdownMenuItem>

                            {(quick.finding || quick.vault || quick.cleanup || quick.attachment) && (
                            <DropdownMenuSub>
                                <DropdownMenuSubTrigger className="text-slate-300 focus:bg-slate-800/50 focus:text-white data-[state=open]:bg-slate-800/50 data-[state=open]:text-white">
                                    <Plus className="h-4 w-4 mr-2" />Quick Add
                                </DropdownMenuSubTrigger>
                                <DropdownMenuPortal>
                                    <DropdownMenuSubContent className="bg-slate-900 border-slate-800 text-white">
                                        {quick.finding && <DropdownMenuItem className="text-red-400 focus:bg-red-500/10 focus:text-red-400" {...track('finding.create')} onClick={(e) => { e.stopPropagation(); router.push(`/findings/new?engagementId=${engagementId}&testCaseId=${testcase.id}&tab=testcases`); }}><Bug className="h-4 w-4 mr-2" />Finding</DropdownMenuItem>}
                                        {quick.cleanup && <DropdownMenuItem className="text-lime-400 focus:bg-lime-500/10 focus:text-lime-400" {...track('cleanup.create')} onClick={(e) => { e.stopPropagation(); onAddCleanup({ type: 'testcase', id: testcase.id, name: testcase.title }); }}><Sparkles className="h-4 w-4 mr-2" />Cleanup Artifact</DropdownMenuItem>}
                                        {quick.vault && <DropdownMenuItem className="text-amber-400 focus:bg-amber-500/10 focus:text-amber-400" {...track('vault.create')} onClick={(e) => { e.stopPropagation(); onAddVaultItem({ type: 'testcase', id: testcase.id, name: testcase.title }); }}><Lock className="h-4 w-4 mr-2" />Vault Item</DropdownMenuItem>}
                                        {quick.attachment && <DropdownMenuItem className="text-pink-400 focus:bg-pink-500/10 focus:text-pink-400" onClick={(e) => { e.stopPropagation(); setEvidenceDialogOpen(true); }}><Paperclip className="h-4 w-4 mr-2" />Evidence</DropdownMenuItem>}
                                    </DropdownMenuSubContent>
                                </DropdownMenuPortal>
                            </DropdownMenuSub>
                            )}

                            <DropdownMenuSeparator className="bg-slate-800" />
                            {canEdit && <DropdownMenuItem className="text-slate-300 focus:bg-slate-800/50 focus:text-white" onClick={(e) => { e.stopPropagation(); onMove?.({ id: testcase.id, title: testcase.title, parent_id: testcase.parent_id }); }}><FolderTree className="h-4 w-4 mr-2" />Move in Tree</DropdownMenuItem>}
                            {canEdit && <DropdownMenuItem className="text-slate-300 focus:bg-slate-800/50 focus:text-white" onClick={(e) => { e.stopPropagation(); router.push(`/testcases/${testcase.id}/edit?engagementId=${engagementId}&tab=testcases`); }}><Pencil className="h-4 w-4 mr-2" />Edit</DropdownMenuItem>}
                            {canDelete && <DropdownMenuItem className="text-red-400 focus:bg-red-500/10 focus:text-red-400" onClick={handleDelete}><Trash2 className="h-4 w-4 mr-2" />Delete</DropdownMenuItem>}
                        </DropdownMenuContent>
                    </DropdownMenu>
                </TableCell>
            </TableRow>
            {intelDetailId && <IntelDetailDialog itemId={intelDetailId} onClose={() => setIntelDetailId(null)} />}
            <LinkEntityDialog
                open={linkDialogOpen}
                onOpenChange={setLinkDialogOpen}
                engagementId={engagementId}
                entityType="testcase"
                entityId={testcase.id}
                entityName={testcase.title}
                linkedIds={linkedIds}
                onLink={handleEntityLink}
                onUnlink={handleEntityUnlink}
            />
            <ChainLinksDialog
                open={chainDialogOpen}
                onOpenChange={setChainDialogOpen}
                engagementId={engagementId}
                entityType="testcase"
                entityId={testcase.id}
                entityName={testcase.title}
                canEdit={canEditChain}
            />
            <EvidenceQuickAddDialog
                open={evidenceDialogOpen}
                onOpenChange={setEvidenceDialogOpen}
                testcaseId={testcase.id}
                entityName={testcase.title}
            />
        </>
    );
};

/**
 * TestCasesTab — Tree/table view of test cases with DnD reordering.
 *
 * Manages tree expansion state, search filtering (propagates matches
 * to parent nodes), sort persistence, DnD sensors, runbook import,
 * and move-in-tree dialog. Automatically switches between tree and
 * flat-table mode based on the active sort field.
 */
interface TestCasesTabProps {
    engagementId: string;
    onAddVaultItem: (target: QuickLinkTarget) => void;
    onAddCleanup: (target: QuickLinkTarget) => void;
}

const TESTCASES_COLUMNS: ColumnDef[] = [
    { key: 'title',       label: 'Title',       required: true },
    { key: 'category',    label: 'Category' },
    { key: 'status',      label: 'Status' },
    { key: 'result',      label: 'Result' },
    { key: 'detection',   label: 'Detection' },
    { key: 'discussions', label: 'Discussions' },
    { key: 'createdBy',   label: 'Created By' },
    { key: 'created',     label: 'Created' },
    { key: 'tags',        label: 'Tags',        defaultHidden: true },
    { key: 'links',       label: 'Links' },
    { key: 'actions',     label: 'Actions',     required: true },
];

/** URL keys of the test-case list (prefixed t_ on the engagement page). */
function testcaseListSpec() {
    return {
        q: { kind: 'string' },
        cat: { kind: 'array' },
        tag: { kind: 'array' },
        status: { kind: 'enum', values: ['', 'pending', 'executed'], default: '' },
        result: { kind: 'enum', values: ['', 'passed', 'failed'], default: '' },
        det: { kind: 'array' },
        by: { kind: 'string' },
        after: { kind: 'string' },
        sort: { kind: 'string', default: readPref('redwire_sort_engagement_testcases_field') || 'title' },
        dir: { kind: 'enum', values: ['asc', 'desc'], default: readPref('redwire_sort_engagement_testcases_order') === 'desc' ? 'desc' : 'asc' },
        page: { kind: 'int', default: 1, min: 1 },
        size: { kind: 'int', default: 50, min: 1, max: 500 },
    } satisfies ParamSpec;
}

/** ?testcase=<id> opens the detail sheet. */
const SHEET_SPEC = { testcase: { kind: 'string' } } satisfies ParamSpec;

export function TestCasesTab({ engagementId, onAddVaultItem, onAddCleanup }: TestCasesTabProps) {
    const router = useRouter();
    const canCreateTestCase = usePermission(engagementId, 'testcase_create');
    const updateTestCase = useUpdateTestCase();
    const cfListDefs = useCustomFieldListDefs('testcase');
    const testcaseColumns = useMemo(() => [...TESTCASES_COLUMNS, ...customFieldColumnDefs(cfListDefs)], [cfListDefs]);
    const [visibleCols, toggleCol] = useColumnVisibility('redwire_col_testcases', testcaseColumns);
    const col = (key: string) => visibleCols.has(key);

    // View state lives in the URL (t_-prefixed: the engagement page hosts
    // several lists); the sort default is the last one this browser used.
    const listSpec = useMemo(() => testcaseListSpec(), []);
    const detection = useDetectionResults();
    const [p, setP] = useListParams(listSpec, 't_');
    const [sheet, setSheet] = useListParams(SHEET_SPEC);

    // Typed inputs commit to the URL after a pause.
    const [searchText, setSearchText] = useState(p.q);
    const [createdByText, setCreatedByText] = useState(p.by);
    const debouncedSearch = useDebounce(searchText, 300);
    const debouncedCreatedBy = useDebounce(createdByText, 300);
    useEffect(() => { if (debouncedSearch !== p.q) setP({ q: debouncedSearch }); }, [debouncedSearch]); // eslint-disable-line react-hooks/exhaustive-deps
    useEffect(() => { if (debouncedCreatedBy !== p.by) setP({ by: debouncedCreatedBy }); }, [debouncedCreatedBy]); // eslint-disable-line react-hooks/exhaustive-deps
    useEffect(() => { setSearchText(p.q); }, [p.q]);
    useEffect(() => { setCreatedByText(p.by); }, [p.by]);
    const search = searchText;
    const setSearch = setSearchText;

    const filters = {
        categories: p.cat, tags: p.tag,
        status: p.status as '' | 'pending' | 'executed',
        result: p.result as '' | 'passed' | 'failed',
        detection: p.det,
        createdBy: createdByText, dateAfter: p.after,
    };
    type Filters = typeof filters;
    const setFilters = (next: Filters | ((prev: Filters) => Filters)) => {
        const f = typeof next === 'function' ? next(filters) : next;
        if (f.createdBy !== createdByText) setCreatedByText(f.createdBy);
        setP({ cat: f.categories, tag: f.tags, status: f.status, result: f.result, det: f.detection, after: f.dateAfter });
    };
    const hasActiveFilters = filters.categories.length > 0 || filters.tags.length > 0 || !!filters.status || !!filters.result || filters.detection.length > 0 || !!filters.createdBy || !!filters.dateAfter;
    const clearFilters = () => setFilters({ categories: [], tags: [], status: '', result: '', detection: [], createdBy: '', dateAfter: '' });
    const toggleCategory = (cat: string) => setFilters(prev => ({
        ...prev,
        categories: prev.categories.includes(cat) ? prev.categories.filter(c => c !== cat) : [...prev.categories, cat],
    }));

    const sortField = p.sort;
    const sortOrder = p.dir as 'asc' | 'desc';
    const setSort = (field: string, order: 'asc' | 'desc') => {
        setP({ sort: field, dir: order });
        writePref('redwire_sort_engagement_testcases_field', field);
        writePref('redwire_sort_engagement_testcases_order', order);
    };
    // The tree shows when nothing narrows or reorders the list; a page is
    // then top-level test cases with all their descendants.
    const isTreeView = !p.q && !hasActiveFilters && sortField === 'title' && sortOrder === 'asc';

    // Data: one server page plus the facets (unfiltered total, categories).
    const { data: page, isLoading, isFetching, isError: loadFailed, error: loadError, refetch: refetchList } = useTestCasesPage({
        engagement_id: engagementId,
        q: p.q || undefined,
        category: p.cat,
        tag: p.tag,
        executed: p.status ? p.status === 'executed' : undefined,
        result: (p.result || undefined) as 'passed' | 'failed' | undefined,
        detection: p.det,
        created_by: p.by || undefined,
        created_after: p.after || undefined,
        tree: isTreeView || undefined,
        sort_by: sortField,
        sort_order: sortOrder,
        ...toSkipLimit(p.page, p.size),
    });
    const testcases = useMemo(() => page?.rows ?? [], [page]);
    const total = page?.total ?? 0;
    const { data: facets } = useTestCaseFacets(engagementId);
    const { data: noteLinks } = useEngagementNoteLinks(engagementId);
    const notesByTestCase = noteLinks?.testcase || {};

    // Detail sheet: ?testcase=<id>, so a link or reload reopens it.
    const selectedTestcaseId = sheet.testcase || null;

    // View mode toggle: 'panel' = side sheet, 'page' = full page nav
    const [viewMode, setViewMode] = useState<'panel' | 'page'>(() => {
        if (typeof window !== 'undefined') return (readPref('redwire_testcase_view_mode') as 'panel' | 'page') || 'panel';
        return 'panel';
    });
    useEffect(() => { writePref('redwire_testcase_view_mode', viewMode); }, [viewMode]);

    const handleTestcaseClick = (testcaseId: string) => {
        if (viewMode === 'page') {
            router.push(`/testcases/${testcaseId}?engagementId=${engagementId}&tab=testcases`);
        } else {
            setSheet({ testcase: testcaseId });
        }
    };

    const [showFilters, setShowFilters] = useState(false);
    const { data: allTags = [] } = useTags('testcase');
    // Category options are the categories in use (free-form), colour-matched
    // to configurable types by name where available.
    const categoryColor = useTypeColor('testcase');
    const categoryOptions = (facets?.categories ?? [])
        .map((c) => ({ value: c, label: c, color: categoryColor(c) || null }));

    // Tree view
    const testCaseTree = useMemo(() => buildTestCaseTree(testcases), [testcases]);
    const tcStorageKey = `redwire_tc_expanded_${engagementId}`;
    const [tcExpandedIds, setTcExpandedIds] = useState<Set<string>>(new Set());
    const tcInitialized = useRef(false);

    useEffect(() => {
        if (tcInitialized.current || testcases.length === 0) return;
        tcInitialized.current = true;
        const saved = readPref(tcStorageKey);
        if (saved) { try { const parsed = JSON.parse(saved); if (Array.isArray(parsed)) { setTcExpandedIds(new Set(parsed)); return; } } catch { /* ignore */ } }
        const parentIds = new Set(testcases.filter(tc => testcases.some(child => child.parent_id === tc.id)).map(tc => tc.id));
        setTcExpandedIds(parentIds);
    }, [testcases, tcStorageKey]);

    useEffect(() => { if (!tcInitialized.current) return; writePref(tcStorageKey, JSON.stringify([...tcExpandedIds])); }, [tcExpandedIds, tcStorageKey]);

    const displayTestCases = useMemo(() => {
        // Table view: the server's order, flat.
        if (!isTreeView) return testcases.map((tc) => ({ ...tc, children: [], depth: 0 }) as TestCaseTreeNode);
        function sortNodes(nodes: TestCaseTreeNode[]): TestCaseTreeNode[] {
            return [...nodes].sort((a, b) => a.title.localeCompare(b.title))
                .map(node => ({ ...node, children: sortNodes(node.children) }));
        }
        return flattenTree(sortNodes(testCaseTree), tcExpandedIds);
    }, [isTreeView, testcases, testCaseTree, tcExpandedIds]);

    const toggleTcExpand = (id: string) => { setTcExpandedIds(prev => { const next = new Set(prev); if (next.has(id)) next.delete(id); else next.add(id); return next; }); };
    const expandAllTc = () => { setTcExpandedIds(new Set(testcases.filter(tc => testcases.some(child => child.parent_id === tc.id)).map(tc => tc.id))); };
    const collapseAllTc = () => { setTcExpandedIds(new Set()); };

    const visibleTestCases = displayTestCases;

    // DnD
    const tcDndSensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 8 } }));
    const [activeDragId, setActiveDragId] = useState<string | null>(null);
    const handleTcDragStart = useCallback((event: DragStartEvent) => { setActiveDragId(event.active.id as string); }, []);
    const handleTcDragEnd = useCallback(async (event: DragEndEvent) => {
        setActiveDragId(null);
        const { active, over } = event;
        if (!over || active.id === over.id) return;
        const draggedId = active.id as string;
        const targetId = over.id as string;
        const draggedTc = testcases.find(tc => tc.id === draggedId);
        if (!draggedTc) return;
        // Drop onto the root zone → un-nest to the top level.
        if (targetId === ROOT_DROP_ID) {
            if (!draggedTc.parent_id) return; // already top-level, nothing to do
            try { await updateTestCase.mutateAsync({ id: draggedId, parent_id: null }); toast.success('Test case moved to top level'); } catch (error) { toast.error(getErrorMessage(error, 'Failed to move test case')); }
            return;
        }
        function isDescendant(parentId: string, targetId: string): boolean {
            const children = testcases.filter(tc => tc.parent_id === parentId);
            for (const child of children) { if (child.id === targetId || isDescendant(child.id, targetId)) return true; }
            return false;
        }
        if (isDescendant(draggedId, targetId)) { toast.error('Cannot move a test case into its own child'); return; }
        if (draggedTc.parent_id === targetId) return; // already a child of the target
        try { await updateTestCase.mutateAsync({ id: draggedId, parent_id: targetId }); toast.success('Test case moved'); } catch (error) { toast.error(getErrorMessage(error, 'Failed to move test case')); }
    }, [testcases, updateTestCase]);

    // Move dialog
    const [isMoveDialogOpen, setIsMoveDialogOpen] = useState(false);
    // The move dialog picks any test case of the engagement as the new
    // parent, not just this page's: load them all while it's open.
    const { data: moveCandidates = [] } = useTestCases(engagementId, isMoveDialogOpen);
    const [moveTarget, setMoveTarget] = useState<{ id: string; title: string; parent_id: string | null } | null>(null);
    const handleOpenMove = (target: { id: string; title: string; parent_id: string | null }) => { setMoveTarget(target); setIsMoveDialogOpen(true); };
    const handleMove = async (testcaseId: string, newParentId: string | null) => {
        try { await updateTestCase.mutateAsync({ id: testcaseId, parent_id: newParentId }); toast.success('Test case moved'); setIsMoveDialogOpen(false); setMoveTarget(null); } catch (error) { toast.error(getErrorMessage(error, 'Failed to move test case')); }
    };

    // Runbook import
    const applyRunbook = useApplyRunbook();
    const [isImportRunbookOpen, setIsImportRunbookOpen] = useState(false);
    // Only load the runbook catalogue when the import dialog is actually opened.
    const { data: runbooksList = [] } = useRunbooks(isImportRunbookOpen);
    const [importingRunbookId, setImportingRunbookId] = useState<string | null>(null);
    const [rbImportSearch, setRbImportSearch] = useState('');
    const [rbImportTypeFilter, setRbImportTypeFilter] = useState('');
    const [previewRunbook, setPreviewRunbook] = useState<Runbook | null>(null);
    const { data: runbookTypeConfigs = [] } = useConfigurableTypes('runbook');
    const runbookTypeColors = useMemo(() => {
        const map: Record<string, string> = {};
        runbookTypeConfigs.forEach(t => { map[t.name] = t.color; });
        return map;
    }, [runbookTypeConfigs]);
    const filteredImportRunbooks = useMemo(() => {
        return runbooksList.filter(r => {
            const matchesSearch = r.name.toLowerCase().includes(rbImportSearch.toLowerCase()) ||
                (r.description || '').toLowerCase().includes(rbImportSearch.toLowerCase()) ||
                (r.runbook_type || '').toLowerCase().includes(rbImportSearch.toLowerCase());
            const matchesType = !rbImportTypeFilter || r.runbook_type === rbImportTypeFilter;
            return matchesSearch && matchesType;
        });
    }, [runbooksList, rbImportSearch, rbImportTypeFilter]);

    const handleSort = (field: string) => {
        if (sortField === field) setSort(field, sortOrder === 'asc' ? 'desc' : 'asc');
        else setSort(field, 'asc');
    };

    return (
        <>
        <Card className="border-slate-800 bg-slate-900/50">
            <CardHeader className="flex flex-row items-center justify-between">
                <div className="flex items-center gap-3">
                    <div>
                        <CardTitle className="text-white">Test Cases</CardTitle>
                        <CardDescription>Security testing procedures and results</CardDescription>
                    </div>
                    <Badge variant="outline" className={cn("text-[10px] gap-1 h-5 px-1.5 transition-all", isTreeView ? "border-emerald-500/30 text-emerald-400 bg-emerald-500/10" : "border-blue-500/30 text-blue-400 bg-blue-500/10")}>
                        {isTreeView ? <TreePine className="h-3 w-3" /> : <Table2 className="h-3 w-3" />}
                        {isTreeView ? 'Tree' : 'Table'}
                    </Badge>
                </div>
                <div className="flex items-center gap-2">
                    <div className="relative w-64 mr-2">
                        <Search className="absolute left-2 top-2.5 h-4 w-4 text-slate-400" />
                        <Input placeholder="Search test cases…" className="pl-8 bg-slate-900/50 border-slate-700 text-xs h-9" value={search} onChange={(e) => setSearch(e.target.value)} />
                    </div>
                    <span className="w-36 shrink-0 flex justify-end overflow-hidden mr-1">
                        {!isLoading && !isTreeView && <ResultCount count={total} total={facets?.total} noun="test case" />}
                    </span>
                    <Button aria-label="Advanced Filters"
                        size="icon" variant="ghost"
                        className={cn("h-9 w-9", hasActiveFilters ? "text-primary bg-primary/10" : "text-slate-400 hover:text-white")}
                        title="Advanced Filters"
                        onClick={() => setShowFilters(!showFilters)}
                    >
                        <Filter className="h-4 w-4" />
                    </Button>
                    {isTreeView && (
                        <>
                            <Button variant="outline" size="sm" onClick={expandAllTc} className="text-slate-300 border-slate-700 hover:bg-slate-800 h-9 text-xs">Expand All</Button>
                            <Button variant="outline" size="sm" onClick={collapseAllTc} className="text-slate-300 border-slate-700 hover:bg-slate-800 h-9 text-xs">Collapse All</Button>
                        </>
                    )}
                    {!isTreeView && (
                        <Button variant="outline" size="sm" onClick={() => { setSearchText(''); clearFilters(); setP({ q: '', sort: 'title', dir: 'asc' }); }} className="text-slate-300 border-slate-700 hover:bg-slate-800 h-9 text-xs gap-1.5">
                            <TreePine className="h-3.5 w-3.5" />Back to Tree
                        </Button>
                    )}
                    <ColumnToggle columns={testcaseColumns} visible={visibleCols} onToggle={toggleCol} />
                    <Popover>
                        <PopoverTrigger asChild>
                            <Button aria-label="View Settings" size="icon" variant="ghost" className="h-9 w-9 text-slate-400 hover:text-white" title="View Settings">
                                <Settings className="h-4 w-4" />
                            </Button>
                        </PopoverTrigger>
                        <PopoverContent className="w-56 p-3 bg-slate-900 border-slate-700" align="end">
                            <div className="space-y-2">
                                <span className="text-[10px] uppercase tracking-wider text-slate-500 font-medium">View Settings</span>
                                <label className="flex items-center gap-2.5 cursor-pointer py-1">
                                    <Checkbox
                                        checked={viewMode === 'panel'}
                                        onCheckedChange={(checked) => setViewMode(checked ? 'panel' : 'page')}
                                    />
                                    <span className="text-sm text-slate-200">Open in side panel</span>
                                </label>
                            </div>
                        </PopoverContent>
                    </Popover>
                    {canCreateTestCase && (
                        <>
                            <Button variant="outline" size="sm" onClick={() => setIsImportRunbookOpen(true)} className="text-slate-300 border-slate-700 hover:bg-slate-800 h-9 text-xs gap-1.5">
                                <GitBranch className="h-4 w-4" />Import Runbook
                            </Button>
                            <Button onClick={() => router.push(`/testcases/new?engagementId=${engagementId}`)} size="sm" {...track('testcase.create')} className="bg-primary hover:bg-primary/90">
                                <Plus className="h-4 w-4 mr-2" />Add Test Case
                            </Button>
                        </>
                    )}
                </div>
            </CardHeader>

            {/* Active filter chips */}
            {hasActiveFilters && (
                <div className="px-6 pb-2 flex flex-wrap gap-1.5">
                    {filters.categories.map(c => (
                        <Badge key={c} className="bg-primary/10 text-primary border border-primary/20 text-[10px] gap-1 pr-1 cursor-pointer hover:bg-primary/20" onClick={() => toggleCategory(c)}>
                            {c}<X className="h-3 w-3" />
                        </Badge>
                    ))}
                    {filters.status && (
                        <Badge className="bg-blue-500/10 text-blue-400 border border-blue-500/20 text-[10px] gap-1 pr-1 cursor-pointer hover:bg-blue-500/20" onClick={() => setFilters(p => ({ ...p, status: '' }))}>
                            {filters.status}<X className="h-3 w-3" />
                        </Badge>
                    )}
                    {filters.result && (
                        <Badge className="bg-emerald-500/10 text-emerald-400 border border-emerald-500/20 text-[10px] gap-1 pr-1 cursor-pointer hover:bg-emerald-500/20" onClick={() => setFilters(p => ({ ...p, result: '' }))}>
                            {filters.result}<X className="h-3 w-3" />
                        </Badge>
                    )}
                    {filters.detection.map(k => (
                        <Badge key={k} className="border text-[10px] gap-1 pr-1 cursor-pointer" style={detection.badgeStyle(k)} onClick={() => setFilters(p => ({ ...p, detection: p.detection.filter(x => x !== k) }))}>
                            {detection.label(k)}<X className="h-3 w-3" />
                        </Badge>
                    ))}
                    {filters.createdBy && (
                        <Badge className="bg-indigo-500/10 text-indigo-400 border border-indigo-500/20 text-[10px] gap-1 pr-1 cursor-pointer hover:bg-primary/20" onClick={() => setFilters(p => ({ ...p, createdBy: '' }))}>
                            By: {filters.createdBy}<X className="h-3 w-3" />
                        </Badge>
                    )}
                    {filters.dateAfter && (
                        <Badge className="bg-amber-500/10 text-amber-400 border border-amber-500/20 text-[10px] gap-1 pr-1 cursor-pointer hover:bg-amber-500/20" onClick={() => setFilters(p => ({ ...p, dateAfter: '' }))}>
                            After: {filters.dateAfter}<X className="h-3 w-3" />
                        </Badge>
                    )}
                    <button className="text-[10px] text-slate-500 hover:text-slate-300 ml-1 underline" onClick={clearFilters}>Clear all</button>
                </div>
            )}

            {/* Advanced filter panel */}
            {showFilters && (
                <div className="px-6 pb-4 border-b border-slate-800">
                    <div className="flex flex-wrap gap-6">
                        {/* Category */}
                        <div className="flex flex-col gap-1.5">
                            <span className="text-[10px] uppercase tracking-wider text-slate-500 font-medium">Category</span>
                            <MultiSelectFilter
                                label="All categories" countNoun="category" countNounPlural="categories"
                                options={categoryOptions}
                                selected={filters.categories}
                                onChange={(vals) => setFilters(p => ({ ...p, categories: vals }))}
                                searchPlaceholder="Search categories…"
                                triggerClassName="h-7"
                            />
                        </div>
                        {/* Tags */}
                        <div className="flex flex-col gap-1.5">
                            <span className="text-[10px] uppercase tracking-wider text-slate-500 font-medium">Tags</span>
                            <MultiSelectFilter
                                label="All tags" icon={TagIcon} countNoun="tag"
                                options={allTags.map((t) => ({ value: t.id, label: t.name, color: t.color }))}
                                selected={filters.tags}
                                onChange={(ids) => setFilters(p => ({ ...p, tags: ids }))}
                                searchPlaceholder="Search tags…"
                                triggerClassName="h-7"
                            />
                        </div>
                        {/* Status */}
                        <div className="flex flex-col gap-1.5">
                            <span className="text-[10px] uppercase tracking-wider text-slate-500 font-medium">Status</span>
                            <div className="flex gap-1">
                                {(['', 'pending', 'executed'] as const).map(v => (
                                    <button key={v} onClick={() => setFilters(p => ({ ...p, status: v }))} className={cn('px-2.5 py-1 rounded text-xs font-medium transition-colors', filters.status === v ? 'bg-primary/20 text-primary border border-primary/30' : 'bg-slate-800 text-slate-400 border border-slate-700 hover:text-white')}>
                                        {v === '' ? 'All' : v.charAt(0).toUpperCase() + v.slice(1)}
                                    </button>
                                ))}
                            </div>
                        </div>
                        {/* Result */}
                        <div className="flex flex-col gap-1.5">
                            <span className="text-[10px] uppercase tracking-wider text-slate-500 font-medium">Result</span>
                            <div className="flex gap-1">
                                {(['', 'passed', 'failed'] as const).map(v => (
                                    <button key={v} onClick={() => setFilters(p => ({ ...p, result: v }))} className={cn('px-2.5 py-1 rounded text-xs font-medium transition-colors', filters.result === v ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/30' : 'bg-slate-800 text-slate-400 border border-slate-700 hover:text-white')}>
                                        {v === '' ? 'All' : v.charAt(0).toUpperCase() + v.slice(1)}
                                    </button>
                                ))}
                            </div>
                        </div>
                        {/* Detection */}
                        <div className="flex flex-col gap-1.5">
                            <span className="text-[10px] uppercase tracking-wider text-slate-500 font-medium">Detection</span>
                            <MultiSelectFilter
                                label="Any detection" countNoun="result"
                                options={detection.list.map(r => ({ value: r.key, label: r.label, color: r.color }))}
                                selected={filters.detection}
                                onChange={(keys) => setFilters(p => ({ ...p, detection: keys }))}
                                searchPlaceholder="Search results…"
                                triggerClassName="h-7"
                            />
                        </div>
                        {/* Created By */}
                        <div className="flex flex-col gap-1.5">
                            <span className="text-[10px] uppercase tracking-wider text-slate-500 font-medium">Created By</span>
                            <input type="text" placeholder="username..." value={filters.createdBy} onChange={e => setFilters(p => ({ ...p, createdBy: e.target.value }))} className="h-7 text-xs bg-slate-800/50 border border-slate-700 rounded px-2 text-white placeholder:text-slate-600 focus:outline-none focus:border-primary w-32" />
                        </div>
                        {/* Date After */}
                        <div className="flex flex-col gap-1.5">
                            <span className="text-[10px] uppercase tracking-wider text-slate-500 font-medium">Created After</span>
                            <input type="date" value={filters.dateAfter} onChange={e => setFilters(p => ({ ...p, dateAfter: e.target.value }))} className="h-7 text-xs bg-slate-800/50 border border-slate-700 rounded px-2 text-white focus:outline-none focus:border-primary w-36 [color-scheme:dark]" />
                        </div>
                        {hasActiveFilters && (
                            <div className="flex items-end pb-0.5">
                                <Button size="sm" variant="ghost" className="text-slate-400 hover:text-white text-xs h-7" onClick={clearFilters}>Clear all</Button>
                            </div>
                        )}
                    </div>
                </div>
            )}

            <CardContent>
                {isLoading ? (
                    <PageLoader size="lg" className="py-8" />
                ) : loadFailed ? (
                    <QueryError title="Couldn't load test cases" error={loadError} onRetry={() => { void refetchList(); }} />
                ) : displayTestCases.length === 0 ? (
                    <EmptyState icon={CheckSquare} title={search || hasActiveFilters ? 'No test cases match your search or filters' : 'No test cases yet'} />
                ) : (
                    <DndContext sensors={tcDndSensors} collisionDetection={closestCenter} onDragStart={handleTcDragStart} onDragEnd={handleTcDragEnd}>
                        {isTreeView && activeDragId && <RootDropZone />}
                        <SortableContext items={visibleTestCases.map(tc => tc.id)} strategy={verticalListSortingStrategy}>
                            <Table>
                                <TableHeader>
                                    <TableRow className="border-slate-800">
                                        <TableHead className="text-slate-300 cursor-pointer select-none hover:text-white transition-colors" onClick={() => handleSort('title')}><span className="flex items-center">Title <SortIcon field="title" currentField={sortField} order={sortOrder} /></span></TableHead>
                                        {col('category') && <TableHead className="text-slate-300 cursor-pointer select-none hover:text-white transition-colors" onClick={() => handleSort('category')}><span className="flex items-center">Category <SortIcon field="category" currentField={sortField} order={sortOrder} /></span></TableHead>}
                                        {col('status') && <TableHead className="text-slate-400 cursor-pointer select-none hover:text-white transition-colors" onClick={() => handleSort('is_executed')}><span className="flex items-center">Status <SortIcon field="is_executed" currentField={sortField} order={sortOrder} /></span></TableHead>}
                                        {col('result') && <TableHead className="text-slate-400 cursor-pointer select-none hover:text-white transition-colors" onClick={() => handleSort('result')}><span className="flex items-center">Result <SortIcon field="result" currentField={sortField} order={sortOrder} /></span></TableHead>}
                                        {col('detection') && <TableHead className="text-slate-400 cursor-pointer select-none hover:text-white transition-colors" onClick={() => handleSort('detection_result')}><span className="flex items-center">Detection <SortIcon field="detection_result" currentField={sortField} order={sortOrder} /></span></TableHead>}
                                        {col('discussions') && <TableHead className="text-slate-400 cursor-pointer select-none hover:text-white transition-colors" onClick={() => handleSort('unresolved_thread_count')}><span className="flex items-center">Discussions <SortIcon field="unresolved_thread_count" currentField={sortField} order={sortOrder} /></span></TableHead>}
                                        {col('createdBy') && <TableHead className="text-slate-400 cursor-pointer select-none hover:text-white transition-colors" onClick={() => handleSort('created_by_username')}><span className="flex items-center">Created By <SortIcon field="created_by_username" currentField={sortField} order={sortOrder} /></span></TableHead>}
                                        {col('created') && <TableHead className="text-slate-400 cursor-pointer select-none hover:text-white transition-colors" onClick={() => handleSort('created_at')}><span className="flex items-center">Created <SortIcon field="created_at" currentField={sortField} order={sortOrder} /></span></TableHead>}
                                        {col('tags') && <TableHead className="text-slate-400">Tags</TableHead>}
                                        {col('links') && <TableHead className="text-slate-400">Links</TableHead>}
                                        <CustomFieldListHeads entity="testcase" isVisible={col} sortField={sortField} sortOrder={sortOrder} onSort={handleSort} />
                                        <TableHead className="text-slate-400 text-right">Actions</TableHead>
                                    </TableRow>
                                </TableHeader>
                                <TableBody>
                                    {visibleTestCases.map(tc => (
                                        <TestCaseRow key={tc.id} testcase={tc} engagementId={engagementId} depth={isTreeView ? tc.depth : 0} hasChildren={isTreeView && tc.children.length > 0} isExpanded={tcExpandedIds.has(tc.id)} onToggleExpand={toggleTcExpand} onAddVaultItem={onAddVaultItem} onAddCleanup={onAddCleanup} onMove={handleOpenMove} noteItems={notesByTestCase[tc.id] || []} isDraggable={isTreeView} col={col} onViewDetail={handleTestcaseClick} />
                                    ))}
                                </TableBody>
                            </Table>
                        </SortableContext>
                        <ListPagination
                            page={p.page} pageSize={p.size} total={total} isFetching={isFetching}
                            onPageChange={(n) => setP({ page: n })} onPageSizeChange={(n) => setP({ size: n })}
                        />
                        <DragOverlay>
                            {activeDragId ? (<div className="bg-slate-800 border border-primary/50 rounded-lg px-4 py-2 shadow-xl shadow-primary/20 text-sm text-white font-medium">{testcases.find(tc => tc.id === activeDragId)?.title || 'Test Case'}</div>) : null}
                        </DragOverlay>
                    </DndContext>
                )}
            </CardContent>
        </Card>

        <MoveTestCaseDialog open={isMoveDialogOpen} onOpenChange={(open) => { setIsMoveDialogOpen(open); if (!open) setMoveTarget(null); }} testcases={moveCandidates} movingTestCase={moveTarget} isMoving={updateTestCase.isPending} onMove={handleMove} />

        {/* Import Runbook Dialog */}
        <Dialog open={isImportRunbookOpen} onOpenChange={(open) => { setIsImportRunbookOpen(open); if (!open) { setPreviewRunbook(null); setRbImportSearch(''); setRbImportTypeFilter(''); } }}>
            <DialogContent className="max-w-4xl">
                <DialogHeader>
                    <DialogTitle className="text-white flex items-center gap-2"><GitBranch className="h-5 w-5 text-primary" />Import Runbook</DialogTitle>
                    <DialogDescription>Browse runbooks, preview their contents, then apply to create test cases.</DialogDescription>
                </DialogHeader>
                <div className="grid grid-cols-5 gap-4 min-h-[400px] max-h-[65vh]">
                    {/* Left panel: search + list */}
                    <div className="col-span-2 flex flex-col gap-3 overflow-hidden">
                        <div className="relative">
                            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-500" />
                            <Input
                                placeholder="Search runbooks…"
                                value={rbImportSearch}
                                onChange={e => setRbImportSearch(e.target.value)}
                                className="pl-9 bg-slate-800/50 border-slate-700 text-sm"
                            />
                        </div>
                        {runbookTypeConfigs.length > 0 && (
                            <Select
                                value={rbImportTypeFilter || 'all'}
                                onValueChange={val => setRbImportTypeFilter(val === 'all' ? '' : val)}
                            >
                                <SelectTrigger className="h-9 bg-slate-800/50 border-slate-700 text-sm">
                                    <SelectValue placeholder="All Types" />
                                </SelectTrigger>
                                <SelectContent>
                                    <SelectItem value="all">All Types</SelectItem>
                                    {runbookTypeConfigs.map(t => (
                                        <SelectItem key={t.id} value={t.name}>{t.name}</SelectItem>
                                    ))}
                                </SelectContent>
                            </Select>
                        )}
                        <div className="flex-1 overflow-y-auto space-y-1.5 pr-1">
                            {filteredImportRunbooks.length === 0 ? (
                                <div className="text-center py-8 text-slate-500"><GitBranch className="h-10 w-10 mx-auto mb-2 opacity-20" /><p className="text-sm">{runbooksList.length === 0 ? 'No runbooks available' : 'No runbooks match'}</p></div>
                            ) : (
                                filteredImportRunbooks.map(rb => {
                                    const isSelected = previewRunbook?.id === rb.id;
                                    const typeColor = rb.runbook_type ? (runbookTypeColors[rb.runbook_type] || '#a855f7') : null;
                                    return (
                                        <button
                                            key={rb.id}
                                            onClick={() => setPreviewRunbook(rb)}
                                            className={cn(
                                                'w-full text-left px-3 py-2.5 rounded-lg border transition-all',
                                                isSelected
                                                    ? 'border-primary/50 bg-primary/10'
                                                    : 'border-slate-800 hover:border-slate-700 hover:bg-slate-800/40'
                                            )}
                                        >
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
                                })
                            )}
                        </div>
                    </div>

                    {/* Right panel: preview */}
                    <div className="col-span-3 border-l border-slate-800 pl-4 flex flex-col overflow-hidden">
                        {!previewRunbook ? (
                            <div className="flex-1 flex items-center justify-center text-slate-500">
                                <div className="text-center">
                                    <GitBranch className="h-10 w-10 mx-auto mb-3 opacity-20" />
                                    <p className="text-sm">Select a runbook to preview</p>
                                </div>
                            </div>
                        ) : (
                            <>
                                <div className="mb-3">
                                    <h3 className="text-base font-semibold text-white">{previewRunbook.name}</h3>
                                    <div className="flex items-center gap-2 mt-1">
                                        {previewRunbook.runbook_type && (() => {
                                            const c = runbookTypeColors[previewRunbook.runbook_type] || '#a855f7';
                                            return <Badge variant="outline" className="text-[10px]" style={{ backgroundColor: `${c}15`, color: c, borderColor: `${c}33` }}>{previewRunbook.runbook_type}</Badge>;
                                        })()}
                                        <Badge variant="secondary" className="text-[10px]">{previewRunbook.items.length} items</Badge>
                                    </div>
                                    {previewRunbook.description && <p className="text-xs text-slate-400 mt-1.5">{previewRunbook.description}</p>}
                                </div>
                                <div className="flex-1 overflow-y-auto border border-slate-800 rounded-lg p-3 space-y-0.5">
                                    <RunbookPreviewTree items={previewRunbook.items} typeColors={runbookTypeColors} />
                                </div>
                                <div className="mt-3 flex justify-end">
                                    <Button
                                        className="bg-primary hover:bg-primary/90 text-white gap-2"
                                        disabled={importingRunbookId === previewRunbook.id}
                                        onClick={async () => {
                                            setImportingRunbookId(previewRunbook.id);
                                            try {
                                                await applyRunbook.mutateAsync({ runbookId: previewRunbook.id, engagementId });
                                                toast.success(`Runbook "${previewRunbook.name}" applied — ${previewRunbook.items.length} test cases created`);
                                                setIsImportRunbookOpen(false);
                                                setPreviewRunbook(null);
                                            } catch (err) {
                                                toast.error(apiErrorMessage(err, 'Failed to apply runbook'));
                                            } finally {
                                                setImportingRunbookId(null);
                                            }
                                        }}
                                    >
                                        {importingRunbookId === previewRunbook.id ? <Spinner /> : <GitBranch className="h-4 w-4" />}
                                        Apply Runbook
                                    </Button>
                                </div>
                            </>
                        )}
                    </div>
                </div>
                <DialogFooter><Button variant="ghost" onClick={() => setIsImportRunbookOpen(false)}>Cancel</Button></DialogFooter>
            </DialogContent>
        </Dialog>
        <TestCaseDetailSheet
            testcaseId={selectedTestcaseId}
            engagementId={engagementId}
            open={!!selectedTestcaseId}
            onOpenChange={(open) => { if (!open) setSheet({ testcase: '' }); }}
            nonModal
        />

        </>
    );
}

// ─── RunbookPreviewTree: renders a runbook's template hierarchy ──
function RunbookPreviewTree({ items, typeColors, depth = 0 }: { items: RunbookItem[]; typeColors: Record<string, string>; depth?: number }) {
    // Build tree from flat items
    const tree = useMemo(() => {
        if (depth > 0) return []; // only build at root level
        const map = new Map<string, RunbookItem & { children: RunbookItem[] }>();
        const roots: (RunbookItem & { children: RunbookItem[] })[] = [];
        for (const item of items) {
            map.set(item.id, { ...item, children: [] });
        }
        for (const item of items) {
            const node = map.get(item.id)!;
            if (item.parent_id && map.has(item.parent_id)) {
                map.get(item.parent_id)!.children.push(node);
            } else {
                roots.push(node);
            }
        }
        const sortAll = (nodes: typeof roots) => {
            nodes.sort((a, b) => a.sort_order - b.sort_order);
            nodes.forEach(n => sortAll(n.children as typeof roots));
        };
        sortAll(roots);
        return roots;
    }, [items, depth]);

    const renderNodes = (nodes: (RunbookItem & { children: RunbookItem[] })[], d: number) => (
        <div className="space-y-0.5">
            {nodes.map(item => {
                const catColor = typeColors[item.template?.category || ''] || '#06b6d4';
                return (
                    <div key={item.id}>
                        <div
                            className="flex items-center gap-2 py-1.5 px-2 rounded-md hover:bg-slate-800/40"
                            style={{ paddingLeft: `${d * 20 + 8}px` }}
                        >
                            {item.children.length > 0 && <ChevronRight className="h-3.5 w-3.5 text-slate-500" />}
                            {item.children.length === 0 && <div className="w-3.5" />}
                            <span className="text-sm text-white">{item.template?.title || 'Unknown template'}</span>
                            <Badge variant="outline" className="ml-auto text-[10px]" style={{ backgroundColor: `${catColor}15`, color: catColor, borderColor: `${catColor}33` }}>
                                {item.template?.category || '—'}
                            </Badge>
                        </div>
                        {item.children.length > 0 && renderNodes(item.children as (RunbookItem & { children: RunbookItem[] })[], d + 1)}
                    </div>
                );
            })}
        </div>
    );

    return <>{renderNodes(tree, 0)}</>;
}
