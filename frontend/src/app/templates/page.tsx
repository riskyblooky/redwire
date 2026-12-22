/**
 * templates/page.tsx — Template Library Hub
 *
 * Five-tab management centre for all reusable template types.
 * ADMIN / TEAM_LEAD users can create, edit, and delete; others see
 * a "View Only" badge.
 *
 * **Finding Templates / Test Case Templates / Runbooks** — one
 *   `LibraryTab` each (components/templates/library-tab.tsx): search,
 *   filters, sortable table, the review workflow and paging, configured by
 *   FT_LIBRARY / TC_LIBRARY / RB_LIBRARY below. A row opens this page's
 *   preview dialog (runbooks render their tree with `RunbookTreePreview`).
 *
 * **Report Layout Templates** — table with name, description, and
 *   section count. Click opens a preview showing sections in order
 *   with type badges (Text / Findings / Test Cases / Cleanup).
 *
 * **Report Themes** — table with name, colour swatches, font family,
 *   default badge. Inline edit and delete actions.
 *
 * **Report Content** — the report content library: reusable text a layout's
 *   text block links to (components/templates/report-content-tab.tsx).
 *
 * **Word Templates** — customer .docx report templates (docxtpl / Jinja):
 *   upload, replace, default, download, plus the variable reference
 *   (components/templates/word-templates-tab.tsx).
 *
 * Helpers: `buildRunbookTree`,
 * `RunbookTreePreview`. All tab lists use `relevanceComparator` for
 * search sorting. Deep-link to a tab via `?tab=` query parameter.
 */
'use client';

import { useGlobalPermission } from '@/lib/hooks/use-permissions';
import { Suspense, useState, useMemo, useRef } from 'react';
import { useRouter } from 'next/navigation';
import { useListParams } from '@/lib/hooks/use-list-params';
import { type ParamSpec } from '@/lib/list-params';
import { useAuthStore } from '@/stores/auth-store';
import { cn, pluralize } from '@/lib/utils';
import {
    useFindingTemplatesPaged,
    useDeleteFindingTemplate,
    useSubmitFindingTemplate,
    useWithdrawFindingTemplate,
    useApproveFindingTemplate,
    useRejectFindingTemplate,
    useUnpublishFindingTemplate,
    useArchiveFindingTemplate,
    useUnarchiveFindingTemplate,
    FindingTemplate,
} from '@/lib/hooks/use-finding-templates';
import {
    useTestCaseTemplatesPaged,
    useDeleteTestCaseTemplate,
    useSubmitTestCaseTemplate,
    useWithdrawTestCaseTemplate,
    useApproveTestCaseTemplate,
    useRejectTestCaseTemplate,
    useUnpublishTestCaseTemplate,
    useArchiveTestCaseTemplate,
    useUnarchiveTestCaseTemplate,
    TestCaseTemplate,
} from '@/lib/hooks/use-testcase-templates';
import {
    useRunbooksPaged,
    useDeleteRunbook,
    useSubmitRunbook,
    useWithdrawRunbook,
    useApproveRunbook,
    useRejectRunbook,
    useUnpublishRunbook,
    useArchiveRunbook,
    useUnarchiveRunbook,
    Runbook,
    RunbookItem,
} from '@/lib/hooks/use-runbooks';
import {
    useReportLayoutTemplates,
    useDeleteReportLayoutTemplate,
} from '@/lib/hooks/use-report-layout-templates';
import { useReportThemes, useDeleteReportTheme, ReportTheme } from '@/lib/hooks/use-report-themes';
import { ReportLayoutTemplate } from '@/lib/types';
import { useReportBlocks } from '@/lib/hooks/use-report-blocks';
import { useConfirmDialog, getErrorMessage } from '@/components/ui/confirm-dialog';
import { useConfigurableTypes, useTypeColor } from '@/lib/hooks/use-configurable-types';
import { typeBadgeStyle } from '@/lib/type-style';
import { relevanceComparator } from '@/lib/search-relevance';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { PageShell, PageHeader } from '@/components/layout/page-shell';
import { PageReminder } from '@/components/page-reminder';
import { MarkdownPreview } from '@/components/ui/markdown-editor';
import { TECHNIQUE_MAP } from '@/lib/attack-data';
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
    Table,
    TableBody,
    TableCell,
    TableHead,
    TableHeader,
    TableRow,
} from '@/components/ui/table';
import { toast } from 'sonner';
import {
    BookOpen,
    Plus,
    Search,
    Pencil,
    Trash2,
    FileText,
    ClipboardList,
    ShieldAlert,
    Shield,
    GitBranch,
    ChevronRight,
    LayoutTemplate,
    Palette,
    AlertTriangle,
    FileType2,
    Copy,
} from 'lucide-react';
import { MarkingProfilesManager } from '@/components/marking/marking-profiles-manager';
import { ReportContentTab } from '@/components/templates/report-content-tab';
import { WordTemplatesTab } from '@/components/templates/word-templates-tab';
import { TemplateAttackCoverage } from '@/components/templates/template-attack-coverage';
import { Radar as RadarIcon, Library } from 'lucide-react';
import { useReportDocxTemplates } from '@/lib/hooks/use-report-docx-templates';
import { useMarkingProfiles } from '@/lib/hooks/use-marking-profiles';
import { TableRowsSkeleton } from '@/components/ui/skeletons';
import { LoadSwap } from '@/components/ui/load-swap';
import { useExpectedRows } from '@/lib/hooks/use-expected-rows';
import { TemplateStatusBadge } from '@/components/templates/template-status-badge';
import { LibraryTab, libraryListSpec, type LibraryConfig, type LibraryQuery } from '@/components/templates/library-tab';
import { PreviewReviewPanel, ReviewerFeedbackBanner, TemplateAuthorship } from '@/components/templates/template-review';
import { useTemplateDuplicate } from '@/lib/hooks/use-template-duplicate';
import { activate } from '@/lib/a11y';
import { track } from '@/lib/usage-features';
import { TemplateNotesCallout } from '@/components/templates/template-notes-panel';
import { QueryError } from '@/components/ui/query-error';

// ─── Helper: build tree from flat RunbookItem list ───────────────
type RunbookTreeNode = RunbookItem & { children: RunbookTreeNode[] };

function buildRunbookTree(items: RunbookItem[]): RunbookTreeNode[] {
    const map = new Map<string, RunbookTreeNode>();
    const roots: RunbookTreeNode[] = [];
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
    // Sort children by sort_order
    const sortChildren = (nodes: typeof roots) => {
        nodes.sort((a, b) => a.sort_order - b.sort_order);
        nodes.forEach(n => sortChildren(n.children));
    };
    sortChildren(roots);
    return roots;
}

function RunbookTreePreview({ items, depth = 0, categoryColor }: { items: RunbookTreeNode[]; depth?: number; categoryColor: (name: string | null | undefined) => string | undefined }) {
    return (
        <div className="space-y-1">
            {items.map(item => {
                return (
                    <div key={item.id}>
                        <div className="flex items-center gap-2 py-1.5 px-2 rounded-md hover:bg-slate-800/40" style={{ paddingLeft: `${depth * 24 + 8}px` }}>
                            {item.children.length > 0 && <ChevronRight className="h-3.5 w-3.5 text-slate-500" />}
                            {item.children.length === 0 && <div className="w-3.5" />}
                            <span className="text-sm text-white">{item.template?.title || 'Unknown template'}</span>
                            {item.template?.status === 'ARCHIVED' && <TemplateStatusBadge status="ARCHIVED" className="text-[9px] h-4 px-1.5" />}
                            <Badge variant="outline" className="ml-auto text-[10px]" style={typeBadgeStyle(categoryColor(item.template?.category))}>
                                {item.template?.category || '—'}
                            </Badge>
                        </div>
                        {item.children.length > 0 && <RunbookTreePreview items={item.children} depth={depth + 1} categoryColor={categoryColor} />}
                    </div>
                );
            })}
        </div>
    );
}

// ═══════════════════════════════════════════════════════════════════
// Main Templates Page
// ═══════════════════════════════════════════════════════════════════
// ─── Server-side paging controls ───
const TAB_SPEC = {
    tab: { kind: 'enum', values: ['findings', 'testcases', 'runbooks', 'report-layouts', 'report-content', 'report-themes', 'word-templates', 'marking-profiles', 'attack-coverage'], default: 'findings' },
} satisfies ParamSpec;
const FT_SORTS = ['title', 'status', 'category', 'updated_at', 'usage_count'] as const;
const RB_SORTS = ['name', 'status', 'runbook_type', 'updated_at', 'usage_count'] as const;
const FT_SPEC = libraryListSpec(FT_SORTS, 'all');
const TC_SPEC = libraryListSpec(FT_SORTS, 'all');
const RB_SPEC = libraryListSpec(RB_SORTS, '');

const pageParams = (q: LibraryQuery) => ({
    q: q.q, status: q.status, mine_only: q.mine_only, sort_by: q.sort_by, sort_order: q.sort_order,
    page: q.page, pageSize: q.pageSize, unused: q.unused, stale: q.stale,
});

const FT_LIBRARY: LibraryConfig<FindingTemplate> = {
    library: 'finding', prefix: 'ft_', segment: 'findings',
    title: 'Finding Templates', description: 'Pre-defined finding descriptions to speed up report writing',
    icon: FileText, noun: 'template', kind: 'Finding template',
    emptyText: 'No finding templates yet', newLabel: 'New Template',
    searchPlaceholder: 'Search title, category, description…',
    nameKey: 'title', nameLabel: 'Title', name: t => t.title,
    groupKey: 'category', groupLabel: 'Category', groupValue: t => t.category, groupAll: 'all',
    usePaged: q => useFindingTemplatesPaged({ ...pageParams(q), category: q.group }),
    useSubmit: useSubmitFindingTemplate, useWithdraw: useWithdrawFindingTemplate, useApprove: useApproveFindingTemplate,
    useReject: useRejectFindingTemplate, useUnpublish: useUnpublishFindingTemplate, useArchive: useArchiveFindingTemplate,
    useUnarchive: useUnarchiveFindingTemplate, useDelete: useDeleteFindingTemplate,
};

const TC_LIBRARY: LibraryConfig<TestCaseTemplate> = {
    library: 'testcase', prefix: 'tc_', segment: 'testcases',
    title: 'Test Case Templates', description: 'Reusable test case templates for common security checks',
    icon: ClipboardList, noun: 'template', kind: 'Test case template',
    emptyText: 'No test case templates yet', newLabel: 'New Template',
    searchPlaceholder: 'Search title, category, description…',
    nameKey: 'title', nameLabel: 'Title', name: t => t.title,
    groupKey: 'category', groupLabel: 'Category', groupValue: t => t.category, groupAll: 'all',
    usePaged: q => useTestCaseTemplatesPaged({ ...pageParams(q), category: q.group }),
    useSubmit: useSubmitTestCaseTemplate, useWithdraw: useWithdrawTestCaseTemplate, useApprove: useApproveTestCaseTemplate,
    useReject: useRejectTestCaseTemplate, useUnpublish: useUnpublishTestCaseTemplate, useArchive: useArchiveTestCaseTemplate,
    useUnarchive: useUnarchiveTestCaseTemplate, useDelete: useDeleteTestCaseTemplate,
};

const RB_LIBRARY: LibraryConfig<Runbook> = {
    library: 'runbook', prefix: 'rb_', segment: 'runbooks',
    title: 'Runbooks', description: 'Hierarchical test case template trees for common workflows',
    icon: GitBranch, noun: 'runbook', kind: 'Runbook',
    emptyText: 'No runbooks yet', newLabel: 'New Runbook',
    searchPlaceholder: 'Search name, description, type…',
    nameKey: 'name', nameLabel: 'Name', name: r => r.name,
    groupKey: 'runbook_type', groupLabel: 'Type', groupValue: r => r.runbook_type, groupAll: '',
    rowIcon: <GitBranch className="h-4 w-4 text-primary shrink-0" />,
    extraColumn: {
        header: 'Items', className: 'w-20 text-center',
        cell: r => <Badge variant="secondary" className="text-xs">{r.items.length}</Badge>,
    },
    usePaged: q => useRunbooksPaged({ ...pageParams(q), runbook_type: q.group }),
    useSubmit: useSubmitRunbook, useWithdraw: useWithdrawRunbook, useApprove: useApproveRunbook,
    useReject: useRejectRunbook, useUnpublish: useUnpublishRunbook, useArchive: useArchiveRunbook,
    useUnarchive: useUnarchiveRunbook, useDelete: useDeleteRunbook,
};

// useSearchParams (the lists' URL state) needs a Suspense boundary for the
// production build's prerender.
// Measured heights (px) of the report layout / theme tables, for their
// skeletons: a row, a theme row (name + description), the header, the empty state.
const SMALL_TABLE_ROW_H = 65;
const THEME_ROW_H = 69;
const SMALL_TABLE_HEAD_H = 48;
const SMALL_TABLE_EMPTY_H = 124;

export default function TemplatesPage() {
    return <Suspense fallback={null}><Templates /></Suspense>;
}

function Templates() {
    const router = useRouter();
    const [tabState, setTabState] = useListParams(TAB_SPEC);
    const { user } = useAuthStore();
    // Each tab gates on the permission its endpoints check (assignable through
    // groups), not on the admin/team-lead role names.
    const canManageFT = useGlobalPermission('manage_finding_templates');
    const canManageTCT = useGlobalPermission('manage_testcase_templates');
    const canManageRB = useGlobalPermission('runbook_edit');
    // Deleting another's draft or a published runbook (backend: runbook_delete).
    const canDeleteRB = useGlobalPermission('runbook_delete');
    const canManageRLT = useGlobalPermission('manage_report_layout_templates');
    const canManageTheme = useGlobalPermission('manage_report_themes');
    const canManageMarking = useGlobalPermission('manage_marking_profiles');
    const canManage = canManageFT || canManageTCT || canManageRB || canManageRLT || canManageTheme || canManageMarking;

    // ── Configurable types for colors ──
    const { data: findingCategoryTypes = [] } = useConfigurableTypes('finding');
    const { data: testcaseCategoryTypes = [] } = useConfigurableTypes('testcase');

    // Finding templates carry a finding category ('finding' types); test case
    // templates and runbook items carry a test case category ('testcase').
    const findingCategoryColor = useTypeColor('finding');
    const testcaseCategoryColor = useTypeColor('testcase');

    // Filter options come from the configurable types (the full set, not the
    // current page of results).
    const findingCategoryOptions = useMemo(() => findingCategoryTypes.map(t => t.name).sort(), [findingCategoryTypes]);
    const testcaseCategoryOptions = useMemo(() => testcaseCategoryTypes.map(t => t.name).sort(), [testcaseCategoryTypes]);

    // ── Runbook types for colors/filter ──
    const { data: runbookTypeConfigs = [] } = useConfigurableTypes('runbook');
    const runbookTypeColor = useTypeColor('runbook');
    const runbookTypeOptions = useMemo(() => runbookTypeConfigs.map(t => t.name), [runbookTypeConfigs]);

    // ── Report layout templates ──
    const { data: reportLayoutTemplates = [], isLoading: rltLoading, isError: rltFailed, error: rltError, refetch: refetchRlt } = useReportLayoutTemplates();
    const deleteRLT = useDeleteReportLayoutTemplate();
    const { data: blockKinds = [] } = useReportBlocks();
    const blockLabels = useMemo(() => new Map(blockKinds.map(b => [b.kind, b.label])), [blockKinds]);

    // ── Report themes ──
    const { data: reportThemes = [], isLoading: rtLoading, isError: rtFailed, error: rtError, refetch: refetchRt } = useReportThemes();
    const { data: wordTemplates = [] } = useReportDocxTemplates();
    const { data: markingProfiles = [] } = useMarkingProfiles();
    const deleteRT = useDeleteReportTheme();

    const [rltSearch, setRltSearch] = useState('');
    const [rtSearch, setRtSearch] = useState('');
    const [viewingFT, setViewingFT] = useState<FindingTemplate | null>(null);
    const [viewingTC, setViewingTC] = useState<TestCaseTemplate | null>(null);
    const [viewingRB, setViewingRB] = useState<Runbook | null>(null);
    const [viewingRLT, setViewingRLT] = useState<ReportLayoutTemplate | null>(null);
    const { confirm, ConfirmDialog } = useConfirmDialog();

    // Grand totals for the tab badges — unfiltered, so the badge is the size of
    // the whole library and doesn't shift as the user searches/filters.
    const ftGrandTotal = useFindingTemplatesPaged({ pageSize: 1 }).data?.total ?? 0;
    const tcGrandTotal = useTestCaseTemplatesPaged({ pageSize: 1 }).data?.total ?? 0;
    const rbGrandTotal = useRunbooksPaged({ pageSize: 1 }).data?.total ?? 0;
    // Submissions awaiting review. The reviewers are the library's manage
    // permission holders (any of them may approve or reject any submission),
    // so for them this is every SUBMITTED row; others see no count.
    const ftPending = useFindingTemplatesPaged({ status: 'SUBMITTED', pageSize: 1 }).data?.total ?? 0;
    const tcPending = useTestCaseTemplatesPaged({ status: 'SUBMITTED', pageSize: 1 }).data?.total ?? 0;
    const rbPending = useRunbooksPaged({ status: 'SUBMITTED', pageSize: 1 }).data?.total ?? 0;
    const pendingBadge = (canReview: boolean, n: number) => canReview && n > 0 && (
        <Badge variant="outline" title={`${n} awaiting review`} aria-label={`${n} awaiting review`}
            className="h-5 px-1.5 text-xs bg-amber-400 text-amber-950 border-transparent">
            {n} to review
        </Badge>
    );
    const { duplicate, isPending: duplicating } = useTemplateDuplicate();
    const duplicateButton = (onClick: () => void) => (
        <Button variant="outline" className="gap-2 border-slate-700" disabled={duplicating} onClick={onClick}>
            <Copy className="h-4 w-4" /> Duplicate
        </Button>
    );


    const filteredRLT = reportLayoutTemplates.filter(t =>
        t.name.toLowerCase().includes(rltSearch.toLowerCase()) ||
        (t.description || '').toLowerCase().includes(rltSearch.toLowerCase())
    ).sort(relevanceComparator(rltSearch, [t => t.name, t => t.description || ''], (a, b) => a.name.localeCompare(b.name)));
    const filteredRT = reportThemes.filter(t =>
        t.name.toLowerCase().includes(rtSearch.toLowerCase()) ||
        (t.description || '').toLowerCase().includes(rtSearch.toLowerCase())
    ).sort(relevanceComparator(rtSearch, [t => t.name, t => t.description || ''], (a, b) => a.name.localeCompare(b.name)));

    // Skeleton rows for the two unpaged tables: what they showed last time.
    const rltBodyRef = useRef<HTMLTableSectionElement>(null);
    const rltExpected = useExpectedRows('templates_report_layouts', {
        fallback: 4, rendered: rltLoading || rltFailed ? undefined : filteredRLT.length, bodyRef: rltBodyRef,
    });
    const rtBodyRef = useRef<HTMLTableSectionElement>(null);
    const rtExpected = useExpectedRows('templates_report_themes', {
        fallback: 4, rendered: rtLoading || rtFailed ? undefined : filteredRT.length, bodyRef: rtBodyRef,
    });

    const handleDeleteRLT = async (template: ReportLayoutTemplate) => {
        const confirmed = await confirm({
            title: 'Delete Report Layout Template',
            description: `Are you sure you want to delete "${template.name}"? This action cannot be undone.`,
            confirmLabel: 'Delete',
            variant: 'destructive',
        });
        if (!confirmed) return;
        try {
            await deleteRLT.mutateAsync(template.id);
            toast.success('Report layout template deleted');
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to delete template'));
        }
    };

    const handleDeleteRT = async (theme: ReportTheme) => {
        const confirmed = await confirm({
            title: 'Delete Report Theme',
            description: `Are you sure you want to delete "${theme.name}"? This action cannot be undone.`,
            confirmLabel: 'Delete',
            variant: 'destructive',
        });
        if (!confirmed) return;
        try {
            await deleteRT.mutateAsync(theme.id);
            toast.success('Report theme deleted');
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to delete theme'));
        }
    };

    return (
        <DashboardLayout>
            <PageShell>
                {/* Page Header */}
                <PageHeader icon={BookOpen} title="Templates" actions={<>
                    {!canManage && (
                        <Badge variant="outline" className="bg-amber-500/10 text-amber-400 border-amber-500/20 gap-1.5">
                            <ShieldAlert className="h-3.5 w-3.5" />
                            View Only
                        </Badge>
                    )}
                </>} />
                <PageReminder slot="page.templates" />

                {/* Tabs */}
                <Tabs value={tabState.tab} onValueChange={(tab) => setTabState({ tab })} className="space-y-4">
                    <TabsList className="bg-slate-800/50 border border-slate-700 h-auto flex-wrap justify-start">
                        <TabsTrigger value="findings" className="data-[state=active]:bg-primary data-[state=active]:text-white gap-2" {...track('template.tab.switch')}>
                            <FileText className="h-4 w-4" />
                            Finding Templates
                            <Badge variant="secondary" className="ml-1 h-5 px-1.5 text-xs">{ftGrandTotal}</Badge>
                            {pendingBadge(canManageFT, ftPending)}
                        </TabsTrigger>
                        <TabsTrigger value="testcases" className="data-[state=active]:bg-primary data-[state=active]:text-white gap-2" {...track('template.tab.switch')}>
                            <ClipboardList className="h-4 w-4" />
                            Test Case Templates
                            <Badge variant="secondary" className="ml-1 h-5 px-1.5 text-xs">{tcGrandTotal}</Badge>
                            {pendingBadge(canManageTCT, tcPending)}
                        </TabsTrigger>
                        <TabsTrigger value="runbooks" className="data-[state=active]:bg-primary data-[state=active]:text-white gap-2" {...track('template.tab.switch')}>
                            <GitBranch className="h-4 w-4" />
                            Runbooks
                            <Badge variant="secondary" className="ml-1 h-5 px-1.5 text-xs">{rbGrandTotal}</Badge>
                            {pendingBadge(canManageRB, rbPending)}
                        </TabsTrigger>
                        <TabsTrigger value="report-layouts" className="data-[state=active]:bg-primary data-[state=active]:text-white gap-2" {...track('template.tab.switch')}>
                            <LayoutTemplate className="h-4 w-4" />
                            Report Layouts
                            <Badge variant="secondary" className="ml-1 h-5 px-1.5 text-xs">{reportLayoutTemplates.length}</Badge>
                        </TabsTrigger>
                        <TabsTrigger value="report-content" className="data-[state=active]:bg-primary data-[state=active]:text-white gap-2" {...track('template.tab.switch')}>
                            <Library className="h-4 w-4" />
                            Report Content
                        </TabsTrigger>
                        <TabsTrigger value="report-themes" className="data-[state=active]:bg-primary data-[state=active]:text-white gap-2" {...track('template.tab.switch')}>
                            <Palette className="h-4 w-4" />
                            Report Themes
                            <Badge variant="secondary" className="ml-1 h-5 px-1.5 text-xs">{reportThemes.length}</Badge>
                        </TabsTrigger>
                        <TabsTrigger value="word-templates" className="data-[state=active]:bg-primary data-[state=active]:text-white gap-2" {...track('template.tab.switch')}>
                            <FileType2 className="h-4 w-4" />
                            Word Templates
                            <Badge variant="secondary" className="ml-1 h-5 px-1.5 text-xs">{wordTemplates.length}</Badge>
                        </TabsTrigger>
                        <TabsTrigger value="marking-profiles" className="data-[state=active]:bg-primary data-[state=active]:text-white gap-2" {...track('template.tab.switch')}>
                            <ShieldAlert className="h-4 w-4" />
                            Marking Profiles
                            <Badge variant="secondary" className="ml-1 h-5 px-1.5 text-xs">{markingProfiles.length}</Badge>
                        </TabsTrigger>
                        <TabsTrigger value="attack-coverage" className="data-[state=active]:bg-primary data-[state=active]:text-white gap-2" {...track('template.tab.switch')}>
                            <RadarIcon className="h-4 w-4" />
                            ATT&amp;CK Coverage
                        </TabsTrigger>
                    </TabsList>

                    {/* ─── Finding Templates Tab ─── */}
                    <TabsContent value="findings">
                        <LibraryTab config={FT_LIBRARY} spec={FT_SPEC} canManage={canManageFT} canDelete={canManageFT}
                            groupOptions={findingCategoryOptions} groupColor={findingCategoryColor} onView={setViewingFT} />
                    </TabsContent>

                    {/* ─── Test Case Templates Tab ─── */}
                    <TabsContent value="testcases">
                        <LibraryTab config={TC_LIBRARY} spec={TC_SPEC} canManage={canManageTCT} canDelete={canManageTCT}
                            groupOptions={testcaseCategoryOptions} groupColor={testcaseCategoryColor} onView={setViewingTC} />
                    </TabsContent>

                    {/* ─── Runbooks Tab ─── */}
                    <TabsContent value="runbooks">
                        <LibraryTab config={RB_LIBRARY} spec={RB_SPEC} canManage={canManageRB} canDelete={canDeleteRB}
                            groupOptions={runbookTypeOptions} groupColor={runbookTypeColor} onView={setViewingRB} />
                    </TabsContent>

                    {/* ─── Report Layout Templates Tab ─── */}
                    <TabsContent value="report-layouts">
                        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                            <CardHeader>
                                <div className="flex items-center justify-between gap-4">
                                    <div>
                                        <CardTitle className="text-white">Report Layout Templates</CardTitle>
                                        <CardDescription>Reusable report structures with pre-defined sections</CardDescription>
                                    </div>
                                    <div className="flex items-center gap-3">
                                        <div className="relative">
                                            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-500" />
                                            <Input
                                                placeholder="Search templates…"
                                                value={rltSearch}
                                                onChange={e => setRltSearch(e.target.value)}
                                                className="pl-9 w-64 bg-slate-800/50 border-slate-700"
                                            />
                                        </div>
                                        <ResultCount count={filteredRLT.length} total={reportLayoutTemplates.length} noun="template" />
                                        {canManageRLT && (
                                            <Button
                                                className="bg-primary hover:bg-primary/90 text-white gap-2"
                                                onClick={() => router.push('/templates/report-layouts/new/edit')}
                                            >
                                                <Plus className="h-4 w-4" /> New Template
                                            </Button>
                                        )}
                                    </div>
                                </div>
                            </CardHeader>
                            <CardContent>
                                <LoadSwap loading={rltLoading}>
                                {rltFailed ? (
                                    <QueryError title="Couldn't load the report layouts" error={rltError} onRetry={() => { void refetchRlt(); }} />
                                ) : rltLoading ? (
                                    <div className={cn(rltExpected.rows > 0 && 'rounded-lg border border-transparent')}>
                                        <TableRowsSkeleton rows={rltExpected.rows} rowHeight={rltExpected.rowHeight ?? SMALL_TABLE_ROW_H}
                                            headerHeight={SMALL_TABLE_HEAD_H} emptyHeight={SMALL_TABLE_EMPTY_H} label="Loading report layouts" />
                                    </div>
                                ) : filteredRLT.length === 0 ? (
                                    <div className="text-center py-12">
                                        <LayoutTemplate className="h-10 w-10 text-slate-700 mx-auto mb-3" />
                                        <p className="text-slate-500">No report layout templates found</p>
                                    </div>
                                ) : (
                                    <div className="rounded-lg border border-slate-800 overflow-hidden">
                                        <Table>
                                            <TableHeader>
                                                <TableRow className="border-slate-800 bg-slate-800/30">
                                                    <TableHead className="text-slate-400">Name</TableHead>
                                                    <TableHead className="text-slate-400">Description</TableHead>
                                                    <TableHead className="text-slate-400 text-center">Blocks</TableHead>
                                                    <TableHead className="text-right text-slate-400">Actions</TableHead>
                                                </TableRow>
                                            </TableHeader>
                                            <TableBody ref={rltBodyRef}>
                                                {filteredRLT.map(template => (
                                                    <TableRow
                                                        key={template.id}
                                                        className="border-slate-800 hover:bg-slate-800/50 cursor-pointer"
                                                        {...activate(() => setViewingRLT(template))}
                                                    >
                                                        <TableCell className="font-medium text-white">
                                                            <span className="flex items-center gap-2">
                                                                {template.name}
                                                                {template.is_system && <Badge variant="outline" className="text-[10px]" title="Comes with RedWire: can be edited, not deleted">System</Badge>}
                                                                {template.settings?.kind === 'letter' && <Badge variant="outline" className="text-[10px]" title="Prints as a letter: a letterhead instead of a cover, no contents">Letter</Badge>}
                                                            </span>
                                                            {!!template.engagement_types?.length && (
                                                                <span className="block text-[11px] font-normal text-slate-500 truncate">For {template.engagement_types.join(', ')}</span>
                                                            )}
                                                        </TableCell>
                                                        <TableCell className="text-slate-400 max-w-xs truncate">{template.description || '—'}</TableCell>
                                                        <TableCell className="text-center">
                                                            <Badge variant="secondary" className="text-xs">{template.sections.length}</Badge>
                                                        </TableCell>
                                                        <TableCell className="text-right">
                                                            <div className="flex justify-end gap-2">
                                                                {canManageRLT && (
                                                                    <>
                                                                        <Button aria-label="Edit"
                                                                            variant="ghost"
                                                                            size="icon"
                                                                            className="h-8 w-8 text-slate-400 hover:text-white"
                                                                            onClick={e => { e.stopPropagation(); router.push(`/templates/report-layouts/${template.id}/edit`); }}
                                                                        >
                                                                            <Pencil className="h-4 w-4" />
                                                                        </Button>
                                                                        {!template.is_system && (
                                                                            <Button aria-label="Delete"
                                                                                variant="ghost"
                                                                                size="icon"
                                                                                className="h-8 w-8 text-slate-400 hover:text-red-500"
                                                                                onClick={e => { e.stopPropagation(); handleDeleteRLT(template); }}
                                                                            >
                                                                                <Trash2 className="h-4 w-4" />
                                                                            </Button>
                                                                        )}
                                                                    </>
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
                    </TabsContent>

                    {/* ─── Report Themes Tab ─── */}
                    <TabsContent value="report-themes">
                        <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                            <CardHeader>
                                <div className="flex items-center justify-between gap-4">
                                    <div>
                                        <CardTitle className="text-white">Report Themes</CardTitle>
                                        <CardDescription>Customize the visual appearance (colors, fonts, logo) of generated PDF reports</CardDescription>
                                    </div>
                                    <div className="flex items-center gap-3">
                                        <div className="relative">
                                            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-500" />
                                            <Input
                                                placeholder="Search themes…"
                                                value={rtSearch}
                                                onChange={e => setRtSearch(e.target.value)}
                                                className="pl-9 w-64 bg-slate-800/50 border-slate-700"
                                            />
                                        </div>
                                        <ResultCount count={filteredRT.length} total={reportThemes.length} noun="theme" />
                                        {canManageTheme && (
                                            <Button
                                                className="bg-primary hover:bg-primary/90 text-white gap-2"
                                                onClick={() => router.push('/templates/report-themes/new/edit')}
                                            >
                                                <Plus className="h-4 w-4" /> New Theme
                                            </Button>
                                        )}
                                    </div>
                                </div>
                            </CardHeader>
                            <CardContent>
                                <LoadSwap loading={rtLoading}>
                                {rtFailed ? (
                                    <QueryError title="Couldn't load the report themes" error={rtError} onRetry={() => { void refetchRt(); }} />
                                ) : rtLoading ? (
                                    <div className={cn(rtExpected.rows > 0 && 'rounded-lg border border-transparent')}>
                                        <TableRowsSkeleton rows={rtExpected.rows} rowHeight={rtExpected.rowHeight ?? THEME_ROW_H}
                                            headerHeight={SMALL_TABLE_HEAD_H} emptyHeight={SMALL_TABLE_EMPTY_H} label="Loading report themes" />
                                    </div>
                                ) : filteredRT.length === 0 ? (
                                    <div className="text-center py-12">
                                        <Palette className="h-10 w-10 text-slate-700 mx-auto mb-3" />
                                        <p className="text-slate-500">No report themes found</p>
                                    </div>
                                ) : (
                                    <div className="rounded-lg border border-slate-800 overflow-hidden">
                                        <Table>
                                            <TableHeader>
                                                <TableRow className="border-slate-800 bg-slate-800/30">
                                                    <TableHead className="text-slate-400">Name</TableHead>
                                                    <TableHead className="text-slate-400">Colors</TableHead>
                                                    <TableHead className="text-slate-400">Font</TableHead>
                                                    <TableHead className="text-slate-400 text-center">Default</TableHead>
                                                    <TableHead className="text-right text-slate-400">Actions</TableHead>
                                                </TableRow>
                                            </TableHeader>
                                            <TableBody ref={rtBodyRef}>
                                                {filteredRT.map(theme => (
                                                    <TableRow
                                                        key={theme.id}
                                                        className={cn("border-slate-800 hover:bg-slate-800/50", canManageTheme && "cursor-pointer")}
                                                        onClick={canManageTheme ? () => router.push(`/templates/report-themes/${theme.id}/edit`) : undefined}
                                                    >
                                                        <TableCell>
                                                            <div>
                                                                <p className="font-medium text-white">{theme.name}</p>
                                                                {theme.description && <p className="text-xs text-slate-400 mt-0.5 truncate max-w-xs">{theme.description}</p>}
                                                            </div>
                                                        </TableCell>
                                                        <TableCell>
                                                            <div className="flex items-center gap-1.5">
                                                                <span className="w-4 h-4 rounded-full border border-slate-700" style={{ backgroundColor: theme.primary_color }} title="Primary" />
                                                                <span className="w-4 h-4 rounded-full border border-slate-700" style={{ backgroundColor: theme.secondary_color }} title="Secondary" />
                                                                <span className="w-4 h-4 rounded-full border border-slate-700" style={{ backgroundColor: theme.table_header_bg }} title="Table" />
                                                            </div>
                                                        </TableCell>
                                                        <TableCell className="text-slate-400 text-sm">{theme.font_family}</TableCell>
                                                        <TableCell className="text-center">
                                                            {theme.is_default && <Badge variant="outline" className="bg-emerald-500/10 text-emerald-400 border-emerald-500/20 text-xs">Default</Badge>}
                                                        </TableCell>
                                                        <TableCell className="text-right">
                                                            <div className="flex justify-end gap-2">
                                                                {canManageTheme && (
                                                                    <>
                                                                        <Button aria-label="Edit"
                                                                            variant="ghost"
                                                                            size="icon"
                                                                            className="h-8 w-8 text-slate-400 hover:text-white"
                                                                            onClick={e => { e.stopPropagation(); router.push(`/templates/report-themes/${theme.id}/edit`); }}
                                                                        >
                                                                            <Pencil className="h-4 w-4" />
                                                                        </Button>
                                                                        <Button aria-label="Duplicate" title="Duplicate"
                                                                            variant="ghost"
                                                                            size="icon"
                                                                            className="h-8 w-8 text-slate-400 hover:text-white"
                                                                            disabled={duplicating}
                                                                            onClick={e => { e.stopPropagation(); duplicate({ kind: 'report-theme', record: theme }); }}
                                                                        >
                                                                            <Copy className="h-4 w-4" />
                                                                        </Button>
                                                                        {!theme.is_system && (
                                                                            <Button aria-label="Delete"
                                                                                variant="ghost"
                                                                                size="icon"
                                                                                className="h-8 w-8 text-slate-400 hover:text-red-500"
                                                                                onClick={e => { e.stopPropagation(); handleDeleteRT(theme); }}
                                                                            >
                                                                                <Trash2 className="h-4 w-4" />
                                                                            </Button>
                                                                        )}
                                                                    </>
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
                    </TabsContent>

                    {/* ─── Report content library ─── */}
                    <TabsContent value="report-content">
                        <ReportContentTab />
                    </TabsContent>

                    {/* ─── Word Templates Tab ─── */}
                    <TabsContent value="word-templates">
                        <WordTemplatesTab />
                    </TabsContent>

                    {/* ─── Marking Profiles Tab ─── */}
                    <TabsContent value="marking-profiles">
                        <MarkingProfilesManager />
                    </TabsContent>

                    {/* ─── ATT&CK coverage of the test case + finding template libraries ─── */}
                    <TabsContent value="attack-coverage">
                        <TemplateAttackCoverage />
                    </TabsContent>
                </Tabs>

                {/* ─── View Finding Template Dialog ─── */}
                <Dialog open={!!viewingFT} onOpenChange={open => !open && setViewingFT(null)}>
                    <DialogContent className="max-w-2xl max-h-[80vh] overflow-y-auto">
                        <DialogHeader>
                            <DialogTitle className="text-white text-lg flex items-center gap-2">
                                <span>{viewingFT?.title}</span>
                                {viewingFT && <TemplateStatusBadge status={viewingFT.status} />}
                            </DialogTitle>
                            {viewingFT && <TemplateAuthorship item={viewingFT} />}
                            {viewingFT?.category && (() => {
                                return (
                                    <Badge variant="outline" className="w-fit" style={typeBadgeStyle(findingCategoryColor(viewingFT.category))}>
                                        {viewingFT.category}
                                    </Badge>
                                );
                            })()}
                        </DialogHeader>
                        {viewingFT && (
                            <div className="space-y-5">
                                <PreviewReviewPanel key={viewingFT.id} config={FT_LIBRARY} item={viewingFT} canReview={canManageFT} onDone={() => setViewingFT(null)} />
                                <ReviewerFeedbackBanner status={viewingFT.status} note={viewingFT.created_by === user?.id ? viewingFT.review_note : null} />
                                <div>
                                    <Label className="text-slate-400 text-xs uppercase tracking-wide">Description</Label>
                                    <div className="mt-1 rounded-lg bg-slate-800/30 p-4 border border-slate-800">
                                        <MarkdownPreview value={viewingFT.description} />
                                    </div>
                                </div>
                                {viewingFT.impact && (
                                    <div>
                                        <Label className="text-slate-400 text-xs uppercase tracking-wide">Impact</Label>
                                        <div className="mt-1 rounded-lg bg-slate-800/30 p-4 border border-slate-800">
                                            <MarkdownPreview value={viewingFT.impact} />
                                        </div>
                                    </div>
                                )}
                                {viewingFT.mitigations && (
                                    <div>
                                        <Label className="text-slate-400 text-xs uppercase tracking-wide">Mitigations</Label>
                                        <div className="mt-1 rounded-lg bg-slate-800/30 p-4 border border-slate-800">
                                            <MarkdownPreview value={viewingFT.mitigations} />
                                        </div>
                                    </div>
                                )}
                                {viewingFT.fix_verification && (
                                    <div>
                                        <Label className="text-slate-400 text-xs uppercase tracking-wide">How to confirm the fix</Label>
                                        <div className="mt-1 rounded-lg bg-slate-800/30 p-4 border border-slate-800">
                                            <MarkdownPreview value={viewingFT.fix_verification} />
                                        </div>
                                    </div>
                                )}
                                {viewingFT.references && (
                                    <div>
                                        <Label className="text-slate-400 text-xs uppercase tracking-wide">References</Label>
                                        <div className="mt-1 rounded-lg bg-slate-800/30 p-4 border border-slate-800">
                                            <MarkdownPreview value={viewingFT.references} />
                                        </div>
                                    </div>
                                )}
                                <TemplateNotesCallout notes={viewingFT.internal_notes} />
                                {(viewingFT.attack_technique_ids?.length ?? 0) > 0 && (
                                    <div>
                                        <Label className="text-slate-400 text-xs uppercase tracking-wide">Attack Techniques</Label>
                                        <div className="mt-1 flex flex-wrap gap-1.5">
                                            {viewingFT.attack_technique_ids.map(id => {
                                                const tech = TECHNIQUE_MAP.get(id);
                                                return (
                                                    <Badge key={id} variant="secondary" className="bg-purple-500/15 text-purple-400 border-purple-500/30 gap-1 text-xs">
                                                        <Shield className="h-3 w-3 shrink-0" />
                                                        {tech ? `${tech.id} ${tech.name}` : id}
                                                    </Badge>
                                                );
                                            })}
                                        </div>
                                    </div>
                                )}
                            </div>
                        )}
                        <DialogFooter>
                            <Button variant="ghost" onClick={() => setViewingFT(null)}>Close</Button>
                            {viewingFT && duplicateButton(() => { const record = viewingFT; setViewingFT(null); duplicate({ kind: 'finding', record }); })}
                            {viewingFT && (() => {
                                const isOwner = viewingFT.created_by === user?.id;
                                const canEditDialog =
                                    (viewingFT.status === 'DRAFT' && (isOwner || canManageFT)) ||
                                    (viewingFT.status === 'PUBLISHED' && canManageFT);
                                if (!canEditDialog) return null;
                                return (
                                    <Button type="submit"
                                        className="bg-primary hover:bg-primary/90 text-white"
                                        onClick={() => { setViewingFT(null); router.push(`/templates/findings/${viewingFT.id}/edit`); }}
                                    >
                                        <Pencil className="h-4 w-4 mr-2" /> Edit
                                    </Button>
                                );
                            })()}
                        </DialogFooter>
                    </DialogContent>
                </Dialog>

                {/* ─── View Test Case Template Dialog ─── */}
                <Dialog open={!!viewingTC} onOpenChange={open => !open && setViewingTC(null)}>
                    <DialogContent className="max-w-2xl max-h-[80vh] overflow-y-auto">
                        <DialogHeader>
                            <DialogTitle className="text-white text-lg flex items-center gap-2">
                                <span>{viewingTC?.title}</span>
                                {viewingTC && <TemplateStatusBadge status={viewingTC.status} />}
                            </DialogTitle>
                            {viewingTC && <TemplateAuthorship item={viewingTC} />}
                            {viewingTC?.category && (() => {
                                return (
                                    <Badge variant="outline" className="w-fit" style={typeBadgeStyle(testcaseCategoryColor(viewingTC.category))}>
                                        {viewingTC.category}
                                    </Badge>
                                );
                            })()}
                        </DialogHeader>
                        {viewingTC && (
                            <div className="space-y-5">
                                <PreviewReviewPanel key={viewingTC.id} config={TC_LIBRARY} item={viewingTC} canReview={canManageTCT} onDone={() => setViewingTC(null)} />
                                <ReviewerFeedbackBanner status={viewingTC.status} note={viewingTC.created_by === user?.id ? viewingTC.review_note : null} />
                                <div>
                                    <Label className="text-slate-400 text-xs uppercase tracking-wide">Description</Label>
                                    <div className="mt-1 rounded-lg bg-slate-800/30 p-4 border border-slate-800">
                                        <MarkdownPreview value={viewingTC.description} />
                                    </div>
                                </div>
                                {viewingTC.steps && (
                                    <div>
                                        <Label className="text-slate-400 text-xs uppercase tracking-wide">Steps</Label>
                                        <div className="mt-1 rounded-lg bg-slate-800/30 p-4 border border-slate-800">
                                            <MarkdownPreview value={viewingTC.steps} />
                                        </div>
                                    </div>
                                )}
                                {viewingTC.expected_result && (
                                    <div>
                                        <Label className="text-slate-400 text-xs uppercase tracking-wide">Expected Result</Label>
                                        <div className="mt-1 rounded-lg bg-slate-800/30 p-4 border border-slate-800">
                                            <MarkdownPreview value={viewingTC.expected_result} />
                                        </div>
                                    </div>
                                )}
                                <TemplateNotesCallout notes={viewingTC.internal_notes} />
                                {(viewingTC.attack_technique_ids?.length ?? 0) > 0 && (
                                    <div>
                                        <Label className="text-slate-400 text-xs uppercase tracking-wide">Attack Techniques</Label>
                                        <div className="mt-1 flex flex-wrap gap-1.5">
                                            {viewingTC.attack_technique_ids.map(id => {
                                                const tech = TECHNIQUE_MAP.get(id);
                                                return (
                                                    <Badge key={id} variant="secondary" className="bg-purple-500/15 text-purple-400 border-purple-500/30 gap-1 text-xs">
                                                        <Shield className="h-3 w-3 shrink-0" />
                                                        {tech ? `${tech.id} ${tech.name}` : id}
                                                    </Badge>
                                                );
                                            })}
                                        </div>
                                    </div>
                                )}
                            </div>
                        )}
                        <DialogFooter>
                            <Button variant="ghost" onClick={() => setViewingTC(null)}>Close</Button>
                            {viewingTC && duplicateButton(() => { const record = viewingTC; setViewingTC(null); duplicate({ kind: 'testcase', record }); })}
                            {viewingTC && (() => {
                                const isOwner = viewingTC.created_by === user?.id;
                                const canEditDialog =
                                    (viewingTC.status === 'DRAFT' && (isOwner || canManageTCT)) ||
                                    (viewingTC.status === 'PUBLISHED' && canManageTCT);
                                if (!canEditDialog) return null;
                                return (
                                    <Button type="submit"
                                        className="bg-primary hover:bg-primary/90 text-white"
                                        onClick={() => { setViewingTC(null); router.push(`/templates/testcases/${viewingTC.id}/edit`); }}
                                    >
                                        <Pencil className="h-4 w-4 mr-2" /> Edit
                                    </Button>
                                );
                            })()}
                        </DialogFooter>
                    </DialogContent>
                </Dialog>

                {/* ─── View Runbook Dialog ─── */}
                <Dialog open={!!viewingRB} onOpenChange={open => !open && setViewingRB(null)}>
                    <DialogContent className="max-w-2xl max-h-[80vh] overflow-y-auto">
                        <DialogHeader>
                            <DialogTitle className="text-white text-lg flex items-center gap-2">
                                <GitBranch className="h-5 w-5 text-primary" />
                                <span>{viewingRB?.name}</span>
                                {viewingRB && <TemplateStatusBadge status={viewingRB.status} />}
                            </DialogTitle>
                            {viewingRB && <TemplateAuthorship item={viewingRB} />}
                        </DialogHeader>
                        {viewingRB && (
                            <div className="space-y-5">
                                <PreviewReviewPanel key={viewingRB.id} config={RB_LIBRARY} item={viewingRB} canReview={canManageRB} onDone={() => setViewingRB(null)} />
                                <ReviewerFeedbackBanner status={viewingRB.status} note={viewingRB.created_by === user?.id ? viewingRB.review_note : null} />
                                {viewingRB.description && (
                                    <div>
                                        <Label className="text-slate-400 text-xs uppercase tracking-wide">Description</Label>
                                        <p className="mt-1 text-sm text-slate-300">{viewingRB.description}</p>
                                    </div>
                                )}
                                <div>
                                    <Label className="text-slate-400 text-xs uppercase tracking-wide">Template Tree ({viewingRB.items.length} items)</Label>
                                    {(() => {
                                        const archived = viewingRB.items.filter(i => i.template?.status === 'ARCHIVED');
                                        return archived.length > 0 && (
                                            <div className="mt-2 flex items-start gap-2 rounded-md border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-300">
                                                <AlertTriangle className="h-3.5 w-3.5 mt-0.5 shrink-0" />
                                                <span>
                                                    Uses {archived.length} archived {pluralize(archived.length, 'template')}: {archived.map(i => i.template?.title).join(', ')}.
                                                    {' '}It still applies, but can&apos;t be re-approved until {archived.length === 1 ? 'it is' : 'they are'} unarchived or swapped out.
                                                </span>
                                            </div>
                                        );
                                    })()}
                                    <div className="mt-2 rounded-lg bg-slate-800/30 p-3 border border-slate-800">
                                        {viewingRB.items.length > 0 ? (
                                            <RunbookTreePreview items={buildRunbookTree(viewingRB.items)} categoryColor={testcaseCategoryColor} />
                                        ) : (
                                            <p className="text-sm text-slate-500 text-center py-4">No items in this runbook</p>
                                        )}
                                    </div>
                                </div>
                            </div>
                        )}
                        <DialogFooter>
                            <Button variant="ghost" onClick={() => setViewingRB(null)}>Close</Button>
                            {viewingRB && duplicateButton(() => { const record = viewingRB; setViewingRB(null); duplicate({ kind: 'runbook', record }); })}
                            {viewingRB && (() => {
                                const isOwner = viewingRB.created_by === user?.id;
                                const canEditDialog =
                                    (viewingRB.status === 'DRAFT' && (isOwner || canManageRB)) ||
                                    (viewingRB.status === 'PUBLISHED' && canManageRB);
                                if (!canEditDialog) return null;
                                return (
                                    <Button type="submit"
                                        className="bg-primary hover:bg-primary/90 text-white"
                                        onClick={() => { setViewingRB(null); router.push(`/templates/runbooks/${viewingRB.id}/edit`); }}
                                    >
                                        <Pencil className="h-4 w-4 mr-2" /> Edit
                                    </Button>
                                );
                            })()}
                        </DialogFooter>
                    </DialogContent>
                </Dialog>

                {/* ─── View Report Layout Template Dialog ─── */}
                <Dialog open={!!viewingRLT} onOpenChange={open => !open && setViewingRLT(null)}>
                    <DialogContent className="max-w-2xl max-h-[80vh] overflow-y-auto">
                        <DialogHeader>
                            <DialogTitle className="text-white text-lg flex items-center gap-2">
                                <LayoutTemplate className="h-5 w-5 text-primary" />
                                {viewingRLT?.name}
                            </DialogTitle>
                        </DialogHeader>
                        {viewingRLT && (
                            <div className="space-y-5">
                                {viewingRLT.description && (
                                    <div>
                                        <Label className="text-slate-400 text-xs uppercase tracking-wide">Description</Label>
                                        <p className="mt-1 text-sm text-slate-300">{viewingRLT.description}</p>
                                    </div>
                                )}
                                <div>
                                    <Label className="text-slate-400 text-xs uppercase tracking-wide">Blocks ({viewingRLT.sections.length})</Label>
                                    <div className="mt-2 space-y-2">
                                        {viewingRLT.sections.sort((a, b) => a.sort_order - b.sort_order).map((s, idx) => (
                                            <div key={s.id} className="flex items-center gap-2 p-2.5 rounded-lg border border-slate-800 bg-slate-800/30">
                                                <span className="text-xs text-slate-500 w-6 text-center">{idx + 1}</span>
                                                <span className="text-sm text-white flex-1 truncate">{s.title}</span>
                                                <Badge variant="outline" className="text-[10px] border-primary/30 text-primary">
                                                    {blockLabels.get(s.block_type) ?? s.block_type}
                                                </Badge>
                                            </div>
                                        ))}
                                        {viewingRLT.sections.length === 0 && (
                                            <p className="text-sm text-slate-500 text-center py-4">No blocks in this template</p>
                                        )}
                                    </div>
                                </div>
                            </div>
                        )}
                        <DialogFooter>
                            <Button variant="ghost" onClick={() => setViewingRLT(null)}>Close</Button>
                            {canManageRLT && viewingRLT && duplicateButton(() => { const record = viewingRLT; setViewingRLT(null); duplicate({ kind: 'report-layout', record }); })}
                            {canManageRLT && viewingRLT && (
                                <Button type="submit"
                                    className="bg-primary hover:bg-primary/90 text-white"
                                    onClick={() => { setViewingRLT(null); router.push(`/templates/report-layouts/${viewingRLT.id}/edit`); }}
                                >
                                    <Pencil className="h-4 w-4 mr-2" /> Edit
                                </Button>
                            )}
                        </DialogFooter>
                    </DialogContent>
                </Dialog>

                <ConfirmDialog />
            </PageShell>
        </DashboardLayout>
    );
}
