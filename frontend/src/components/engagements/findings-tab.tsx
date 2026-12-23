/**
 * findings-tab.tsx — Engagement Findings Tab
 *
 * Sortable, searchable table of security findings for an engagement.
 * Each row (FindingRow) shows severity, status, discussion count,
 * creator avatar, age, and linked entity tooltips (assets, vault items,
 * cleanup artifacts, notes, intel, infra). Sort preferences are
 * persisted to localStorage. The search uses a relevance-weighted
 * comparator so exact title matches float to the top.
 *
 * Action menu per row supports: create & link vault item, quick-add
 * cleanup artifact, link asset/intel/infra, edit, and delete (with
 * permission guards).
 */
'use client';

import { QueryError } from '@/components/ui/query-error';
import { EmptyState } from '@/components/ui/empty-state';
import { readPref, writePref } from '@/lib/prefs';
import { useFindingStatuses } from '@/lib/hooks/use-finding-statuses';
import { useState, useMemo, useEffect, useRef } from 'react';
import { useColumnVisibility, ColumnDef } from '@/lib/hooks/use-column-visibility';
import { CustomFieldListHeads, CustomFieldListCells, useCustomFieldListDefs, customFieldColumnDefs } from '@/components/custom-fields/custom-field-list-columns';
import { ColumnToggle } from '@/components/ui/column-toggle';
import { useRouter } from 'next/navigation';
import { Search, Plus, Bug, ArrowUpDown, ArrowUp, ArrowDown, Lock, Sparkles, Server, MoreVertical, Trash2, Pencil, MessageSquare, StickyNote, Radar, Settings, Filter, X, Paperclip, GitBranch, CheckSquare, Link2 } from 'lucide-react';
import { cn } from '@/lib/utils';
import { toast } from 'sonner';
import { useFindingsPage, useFindingFacets, useDeleteFinding, useTags, type FindingListItem } from '@/lib/hooks/use-findings';
import { useListParams } from '@/lib/hooks/use-list-params';
import { useListPaging } from '@/lib/hooks/use-list-paging';
import { LIST_ROW_CAPS } from '@/lib/list-row-caps';
import { type ParamSpec } from '@/lib/list-params';
import { useDebounce } from '@/lib/hooks/use-debounce';
import { ListPagination } from '@/components/ui/list-pagination';
import { ResultCount } from '@/components/ui/result-count';
import { useConfigurableTypes } from '@/lib/hooks/use-configurable-types';
import { MultiSelectFilter } from '@/components/ui/multi-select-filter';
import { Tag as TagIcon } from 'lucide-react';
import { useEngagementNoteLinks, type NoteLinkRef } from '@/lib/hooks/use-notes';
import type { QuickLinkTarget } from './quick-create-dialogs';
import { ReviewPreviousFindingsButton } from './previous-findings-review';
import { usePermission, useCanEdit, useCanDelete, useEngagementAccess } from '@/lib/hooks/use-permissions';
import { useConfirmDialog, getErrorMessage } from '@/components/ui/confirm-dialog';
import { useEngagementIntelInfraLinks } from '@/lib/hooks/use-intel';
import { IntelDetailDialog } from '@/components/intel/intel-detail-dialog';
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
    DropdownMenu,
    DropdownMenuContent,
    DropdownMenuItem,
    DropdownMenuSeparator,
    DropdownMenuSub,
    DropdownMenuSubTrigger,
    DropdownMenuSubContent,
    DropdownMenuPortal,
    DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import {
    useLinkFindingToVaultItem, useUnlinkFindingFromVaultItem,
    useLinkFindingToCleanup, useUnlinkFindingFromCleanup,
    useLinkFindingToTestCase, useUnlinkFindingFromTestCase,
} from '@/lib/hooks/use-entity-links';
import { useLinkAssetToFinding, useUnlinkAssetFromFinding } from '@/lib/hooks/use-entity-links';
import { LinkEntityDialog, LinkedIdMap, LinkResourceType } from '@/components/ui/link-entity-dialog';
import { EvidenceQuickAddDialog } from '@/components/ui/evidence-quick-add-dialog';
import {
    Tooltip as RadixTooltip,
    TooltipContent as RadixTooltipContent,
    TooltipProvider as RadixTooltipProvider,
    TooltipTrigger as RadixTooltipTrigger,
} from '@/components/ui/tooltip';
import {
    Popover,
    PopoverContent,
    PopoverTrigger,
} from '@/components/ui/popover';
import { Checkbox } from '@/components/ui/checkbox';
import { FindingDetailSheet } from '@/components/engagements/finding-detail-sheet';
import { ChainLinksDialog } from '@/components/engagements/chain-links-section';
import { SEVERITY_BADGE as severityColors } from '@/lib/severity';
import { ScoreModelPolicyBadge } from '@/components/findings/score-model-policy-badge';
import { activate } from '@/lib/a11y';
import { formatDateTime } from '@/lib/dates';
import { track } from '@/lib/usage-features';
import { TableRowsSkeleton } from '@/components/ui/skeletons';
import { LoadSwap } from '@/components/ui/load-swap';
import { useEngagementCounts } from '@/lib/hooks/use-engagements';
import { useExpectedRows } from '@/lib/hooks/use-expected-rows';
import { afterMenuClose } from '@/lib/after-menu-close';
import { PinMenuItem } from '@/components/layout/pin-button';
import { ReportNumberBadge } from '@/components/findings/report-number-badge';

// ── Constants ────────────────────────────────────────────────────────


/** Renders the appropriate sort direction indicator for a column header. */
const SortIcon = ({ field, currentField, order }: { field: string; currentField: string; order: 'asc' | 'desc' }) => {
    if (currentField !== field) return <ArrowUpDown className="h-3 w-3 ml-1 opacity-50" />;
    return order === 'asc' ? <ArrowUp className="h-3 w-3 ml-1" /> : <ArrowDown className="h-3 w-3 ml-1" />;
};

/** Single finding table row with severity badge, linked entity tooltips, and action menu. */
interface FindingRowProps {
    finding: FindingListItem;
    engagementId: string;
    onAddVaultItem: (target: QuickLinkTarget) => void;
    onAddCleanup: (target: QuickLinkTarget) => void;
    noteItems?: NoteLinkRef[];
    col?: (key: string) => boolean;
    onViewDetail: (findingId: string) => void;
}

const FindingRow = ({ finding, engagementId, onAddVaultItem, onAddCleanup, noteItems = [], col = () => true, onViewDetail }: FindingRowProps) => {
    const statuses = useFindingStatuses();
    const router = useRouter();
    const canEdit = useCanEdit(engagementId, 'finding', finding.created_by);
    const canDelete = useCanDelete(engagementId, 'finding', finding.created_by);
    // Each row action shows only with what its endpoint checks: links follow
    // the owner rule (canEdit), chain links need engagement_edit, quick-adds
    // their own create permission.
    const { can } = useEngagementAccess(engagementId);
    const canEditChain = can('engagement_edit');
    const quick = { vault: can('vault_create'), cleanup: can('cleanup_create'),
                    attachment: can('evidence_create') };
    const deleteFinding = useDeleteFinding();
    const { confirm, ConfirmDialog } = useConfirmDialog();
    // Linked intel/infra come from the shared per-engagement batch (one request
    // for the whole table) rather than a by-entity fetch per row.
    const { data: eLinks } = useEngagementIntelInfraLinks(engagementId);
    const findingIntelItems = eLinks?.intel?.finding?.[finding.id] || [];
    const findingInfraItems = eLinks?.infra?.finding?.[finding.id] || [];
    const [intelDetailId, setIntelDetailId] = useState<string | null>(null);
    const [linkDialogOpen, setLinkDialogOpen] = useState(false);
    const [evidenceDialogOpen, setEvidenceDialogOpen] = useState(false);
    const [chainDialogOpen, setChainDialogOpen] = useState(false);

    // Unified link/unlink wiring (vault, cleanup, asset; intel/infra handled by the dialog internally)
    const linkVault = useLinkFindingToVaultItem();
    const unlinkVault = useUnlinkFindingFromVaultItem();
    const linkCleanup = useLinkFindingToCleanup();
    const unlinkCleanup = useUnlinkFindingFromCleanup();
    const linkAsset = useLinkAssetToFinding();      // direction reversed — same DB row
    const unlinkAsset = useUnlinkAssetFromFinding();
    const linkTC = useLinkFindingToTestCase();
    const unlinkTC = useUnlinkFindingFromTestCase();

    const handleEntityLink = async (type: LinkResourceType, resourceId: string) => {
        if (type === 'vault_items') await linkVault.mutateAsync({ entityId: finding.id, resourceId });
        if (type === 'cleanup_artifacts') await linkCleanup.mutateAsync({ entityId: finding.id, resourceId });
        if (type === 'testcases') await linkTC.mutateAsync({ entityId: finding.id, resourceId });
        // For assets: API is /assets/{assetId}/findings/{findingId} — pass the asset
        // as the entity and the finding as the resource so the URL builds correctly.
        if (type === 'assets') await linkAsset.mutateAsync({ entityId: resourceId, resourceId: finding.id });
    };
    const handleEntityUnlink = async (type: LinkResourceType, resourceId: string) => {
        if (type === 'vault_items') await unlinkVault.mutateAsync({ entityId: finding.id, resourceId });
        if (type === 'cleanup_artifacts') await unlinkCleanup.mutateAsync({ entityId: finding.id, resourceId });
        if (type === 'testcases') await unlinkTC.mutateAsync({ entityId: finding.id, resourceId });
        if (type === 'assets') await unlinkAsset.mutateAsync({ entityId: resourceId, resourceId: finding.id });
    };

    const linkedIds: LinkedIdMap = {
        findings: new Set(),
        testcases: new Set((finding.testcases ?? []).map((t) => t.id)),
        assets: new Set((finding.assets ?? []).map((a) => a.id)),
        vault_items: new Set((finding.vault_items ?? []).map((v) => v.id)),
        cleanup_artifacts: new Set((finding.cleanup_artifacts ?? []).map((c) => c.id)),
        intel: new Set(findingIntelItems.map((i) => i.id)),
        infra: new Set(findingInfraItems.map((i) => i.id)),
    };

    const handleDelete = async (e: React.MouseEvent) => {
        e.stopPropagation();
        const confirmed = await confirm({
            title: 'Delete Finding',
            description: 'Are you sure you want to delete this finding? This action cannot be undone.',
        });
        if (!confirmed) return;

        try {
            await deleteFinding.mutateAsync(finding.id);
            toast.success('Finding deleted');
        } catch (error) {
            console.error('Failed to delete finding:', error);
            toast.error(getErrorMessage(error, 'Failed to delete finding'));
        }
    };

    return (
        <>
            <ConfirmDialog />
            <TableRow
                className="border-slate-800 hover:bg-slate-800/50 cursor-pointer"
                {...activate(() => onViewDetail ? onViewDetail(finding.id) : router.push(`/findings/${finding.id}?engagementId=${engagementId}&tab=findings`))}
            >
                <TableCell className="font-medium text-white">
                    <div className="flex items-center gap-2 min-w-0">
                        <ReportNumberBadge finding={finding} className="shrink-0" />
                        <span className="block truncate max-w-[200px] md:max-w-[300px] lg:max-w-[420px] xl:max-w-[560px] 2xl:max-w-[760px]" title={finding.title}>{finding.title}</span>
                        <ScoreModelPolicyBadge finding={finding} className="shrink-0" />
                    </div>
                </TableCell>
                {col('severity') && <TableCell><Badge className={severityColors[finding.severity]}>{finding.severity}</Badge></TableCell>}
                {col('status') && <TableCell><Badge variant="outline" style={statuses.badgeStyle(finding.status)}>{statuses.label(finding.status)}</Badge></TableCell>}
                {col('discussions') && <TableCell>
                    {finding.unresolved_thread_count && finding.unresolved_thread_count > 0 ? (
                        <div className="flex items-center gap-2 text-amber-400">
                            <MessageSquare className="h-4 w-4" />
                            <span className="text-sm font-medium">{finding.unresolved_thread_count}</span>
                        </div>
                    ) : (
                        <span className="text-slate-600 text-sm">—</span>
                    )}
                </TableCell>}
                {col('createdBy') && <TableCell className="text-slate-300">
                    <RadixTooltipProvider delayDuration={200}>
                        <RadixTooltip>
                            <RadixTooltipTrigger asChild>
                                <div className="w-fit">
                                    <UserAvatar
                                        user={{
                                            id: finding.created_by,
                                            full_name: finding.created_by_full_name,
                                            username: finding.created_by_username || 'System',
                                            profile_photo: finding.created_by_profile_photo,
                                        }}
                                        className="h-7 w-7"
                                    />
                                </div>
                            </RadixTooltipTrigger>
                            <RadixTooltipContent side="top">
                                <span className="text-xs">{displayNameFrom(finding.created_by_full_name, finding.created_by_username, 'System')}</span>
                            </RadixTooltipContent>
                        </RadixTooltip>
                    </RadixTooltipProvider>
                </TableCell>}
                {col('created') && <TableCell className="text-slate-400">
                    <RadixTooltipProvider delayDuration={200}>
                        <RadixTooltip>
                            <RadixTooltipTrigger asChild>
                                <span className="cursor-default">{formatDistanceToNow(parseUTCDate(finding.created_at), { addSuffix: true })}</span>
                            </RadixTooltipTrigger>
                            <RadixTooltipContent side="top"><span className="text-xs">{formatDateTime(parseUTCDate(finding.created_at))}</span></RadixTooltipContent>
                        </RadixTooltip>
                    </RadixTooltipProvider>
                </TableCell>}
                {col('tags') && <TableCell>
                    {(finding.tags && finding.tags.length > 0)
                        ? <TagList tags={finding.tags} max={3} />
                        : <span className="text-slate-600 text-sm">—</span>}
                </TableCell>}
                {col('links') && <TableCell>
                    <div className="flex items-center gap-3">
                        <LinkTooltip icon={<Server className="h-3.5 w-3.5" />} count={(finding.assets || []).length} items={(finding.assets || []).map((a) => ({ name: a.name, href: `/assets/${a.id}?engagementId=${engagementId}&tab=findings` }))} label="Assets" colorClass="text-cyan-400" />
                        <LinkTooltip icon={<CheckSquare className="h-3.5 w-3.5" />} count={(finding.testcases || []).length} items={(finding.testcases || []).map((tc) => ({ name: tc.title, href: `/testcases/${tc.id}?engagementId=${engagementId}&tab=findings` }))} label="Test Cases" colorClass="text-emerald-400" />
                        <LinkTooltip icon={<Lock className="h-3.5 w-3.5" />} count={(finding.vault_items || []).length} items={(finding.vault_items || []).map((v) => ({ name: v.name }))} label="Vault Items" colorClass="text-amber-400" />
                        <LinkTooltip icon={<Sparkles className="h-3.5 w-3.5" />} count={(finding.cleanup_artifacts || []).length} items={(finding.cleanup_artifacts || []).map((c) => ({ name: c.title || 'Cleanup artifact' }))} label="Cleanup Artifacts" colorClass="text-lime-400" />
                        <LinkTooltip icon={<Paperclip className="h-3.5 w-3.5" />} count={(finding.evidence || []).length} items={(finding.evidence || []).map((e) => ({ name: e.original_filename, href: `/engagements/${engagementId}/evidence/${e.id}` }))} label="Evidence" colorClass="text-pink-400" />
                        <LinkTooltip icon={<StickyNote className="h-3.5 w-3.5" />} count={noteItems.length} items={noteItems.map((n) => ({ name: n.title, href: `/engagements/${engagementId}?tab=notes&noteId=${n.id}` }))} label="Notes" colorClass="text-teal-400" />
                        <LinkTooltip icon={<Radar className="h-3.5 w-3.5" />} count={findingIntelItems.length} items={findingIntelItems.map((i) => ({ name: i.title, onClick: () => setIntelDetailId(i.id) }))} label="Intel" colorClass="text-violet-400" />
                        <LinkTooltip icon={<Server className="h-3.5 w-3.5" />} count={findingInfraItems.length} items={findingInfraItems.map((i) => ({ name: i.name }))} label="Infrastructure" colorClass="text-teal-400" />
                        {(finding.assets || []).length === 0 && (finding.vault_items || []).length === 0 && (finding.cleanup_artifacts || []).length === 0 && (finding.evidence || []).length === 0 && noteItems.length === 0 && findingIntelItems.length === 0 && findingInfraItems.length === 0 && (
                            <span className="text-slate-600 text-sm">—</span>
                        )}
                    </div>
                </TableCell>}
                <CustomFieldListCells entity="finding" value={finding.custom_fields} isVisible={col} />
                <TableCell className="text-right">
                    <DropdownMenu>
                        <DropdownMenuTrigger asChild>
                            <Button aria-label="More actions" variant="ghost" size="icon" className="h-8 w-8 text-slate-500 hover:text-white" onClick={(e) => e.stopPropagation()}>
                                <MoreVertical className="h-4 w-4" />
                            </Button>
                        </DropdownMenuTrigger>
                        <DropdownMenuContent className="bg-slate-900 border-slate-800 text-white" align="end">
                            {canEdit && (
                            <DropdownMenuItem className="text-slate-300 focus:bg-slate-800/50 focus:text-white" onClick={(e) => { e.stopPropagation(); afterMenuClose(() => setLinkDialogOpen(true)); }}>
                                <Link2 className="h-4 w-4 mr-2" />Link…
                            </DropdownMenuItem>
                            )}
                            <DropdownMenuItem className="text-slate-300 focus:bg-slate-800/50 focus:text-white" onClick={(e) => { e.stopPropagation(); afterMenuClose(() => setChainDialogOpen(true)); }}>
                                <GitBranch className="h-4 w-4 mr-2" />Attack Chain
                            </DropdownMenuItem>
                            <PinMenuItem kind="finding" id={finding.id} label={finding.title} engagementId={engagementId} className="text-slate-300 focus:bg-slate-800/50 focus:text-white" />

                            {(quick.vault || quick.cleanup || quick.attachment) && (
                            <DropdownMenuSub>
                                <DropdownMenuSubTrigger className="text-slate-300 focus:bg-slate-800/50 focus:text-white data-[state=open]:bg-slate-800/50 data-[state=open]:text-white">
                                    <Plus className="h-4 w-4 mr-2" />Quick Add
                                </DropdownMenuSubTrigger>
                                <DropdownMenuPortal>
                                    <DropdownMenuSubContent className="bg-slate-900 border-slate-800 text-white">
                                        {quick.vault && (
                                        <DropdownMenuItem className="text-amber-400 focus:bg-amber-500/10 focus:text-amber-400" {...track('vault.create')} onClick={(e) => { e.stopPropagation(); afterMenuClose(() => onAddVaultItem({ type: 'finding', id: finding.id, name: finding.title })); }}>
                                            <Lock className="h-4 w-4 mr-2" />Vault Item
                                        </DropdownMenuItem>
                                        )}
                                        {quick.cleanup && (
                                        <DropdownMenuItem className="text-lime-400 focus:bg-lime-500/10 focus:text-lime-400" {...track('cleanup.create')} onClick={(e) => { e.stopPropagation(); afterMenuClose(() => onAddCleanup({ type: 'finding', id: finding.id, name: finding.title })); }}>
                                            <Sparkles className="h-4 w-4 mr-2" />Cleanup Artifact
                                        </DropdownMenuItem>
                                        )}
                                        {quick.attachment && (
                                        <DropdownMenuItem className="text-pink-400 focus:bg-pink-500/10 focus:text-pink-400" onClick={(e) => { e.stopPropagation(); afterMenuClose(() => setEvidenceDialogOpen(true)); }}>
                                            <Paperclip className="h-4 w-4 mr-2" />Attachment
                                        </DropdownMenuItem>
                                        )}
                                    </DropdownMenuSubContent>
                                </DropdownMenuPortal>
                            </DropdownMenuSub>
                            )}

                            <DropdownMenuSeparator className="bg-slate-800" />
                            {canEdit && (
                                <DropdownMenuItem className="text-slate-300 focus:bg-slate-800/50 focus:text-white" onClick={(e) => { e.stopPropagation(); router.push(`/findings/${finding.id}/edit?engagementId=${engagementId}&tab=findings`); }}>
                                    <Pencil className="h-4 w-4 mr-2" />
                                    Edit
                                </DropdownMenuItem>
                            )}
                            {canDelete && (
                                <DropdownMenuItem className="text-red-400 focus:bg-red-500/10 focus:text-red-400" onClick={(e) => { e.stopPropagation(); afterMenuClose(() => void handleDelete(e)); }}>
                                    <Trash2 className="h-4 w-4 mr-2" />
                                    Delete
                                </DropdownMenuItem>
                            )}
                        </DropdownMenuContent>
                    </DropdownMenu>
                </TableCell>
            </TableRow>
            {intelDetailId && <IntelDetailDialog itemId={intelDetailId} onClose={() => setIntelDetailId(null)} />}
            <LinkEntityDialog
                open={linkDialogOpen}
                onOpenChange={setLinkDialogOpen}
                engagementId={engagementId}
                entityType="finding"
                entityId={finding.id}
                entityName={finding.title}
                linkedIds={linkedIds}
                onLink={handleEntityLink}
                onUnlink={handleEntityUnlink}
                allowedTypes={['testcases', 'vault_items', 'cleanup_artifacts', 'assets', 'intel', 'infra']}
            />
            <ChainLinksDialog
                open={chainDialogOpen}
                onOpenChange={setChainDialogOpen}
                engagementId={engagementId}
                entityType="finding"
                entityId={finding.id}
                entityName={finding.title}
                canEdit={canEditChain}
            />
            <EvidenceQuickAddDialog
                open={evidenceDialogOpen}
                onOpenChange={setEvidenceDialogOpen}
                findingId={finding.id}
                entityName={finding.title}
            />
        </>
    );
};

/**
 * FindingsTab — Sortable/searchable findings table.
 *
 * Fetches findings and notes for the engagement, builds a reverse-lookup
 * map (notesByFinding), and renders a paginated table with sort controls.
 * The search uses relevanceComparator for title-priority ranking.
 */
interface FindingsTabProps {
    engagementId: string;
    onAddVaultItem: (target: QuickLinkTarget) => void;
    onAddCleanup: (target: QuickLinkTarget) => void;
}

const FINDINGS_COLUMNS: ColumnDef[] = [
    { key: 'title',       label: 'Title',       required: true },
    { key: 'severity',    label: 'Severity' },
    { key: 'status',      label: 'Status' },
    { key: 'discussions', label: 'Discussions' },
    { key: 'createdBy',   label: 'Created By' },
    { key: 'created',     label: 'Created' },
    { key: 'tags',        label: 'Tags',        defaultHidden: true },
    { key: 'links',       label: 'Links' },
    { key: 'actions',     label: 'Actions',     required: true },
];

/** URL keys of the findings list (prefixed f_ on the engagement page). The
 *  sort default is this browser's last choice, as before. */
function findingListSpec() {
    return {
        q: { kind: 'string' },
        sev: { kind: 'array' },
        status: { kind: 'array' },
        cat: { kind: 'array' },
        tag: { kind: 'array' },
        by: { kind: 'string' },
        after: { kind: 'string' },
        sort: { kind: 'string', default: readPref('redwire_sort_engagement_findings_field') || 'created_at' },
        dir: { kind: 'enum', values: ['asc', 'desc'], default: readPref('redwire_sort_engagement_findings_order') === 'asc' ? 'asc' : 'desc' },
        page: { kind: 'int', default: 1, min: 1 },
        size: { kind: 'int', default: 50, min: 1, max: 500 },
    } satisfies ParamSpec;
}

/** ?finding=<id> opens the detail sheet. */
const SHEET_SPEC = { finding: { kind: 'string' } } satisfies ParamSpec;

export function FindingsTab({ engagementId, onAddVaultItem, onAddCleanup }: FindingsTabProps) {
    const findingStatuses = useFindingStatuses();
    const router = useRouter();
    const canCreateFinding = usePermission(engagementId, 'finding_create');
    const cfListDefs = useCustomFieldListDefs('finding');
    const findingColumns = useMemo(() => [...FINDINGS_COLUMNS, ...customFieldColumnDefs(cfListDefs)], [cfListDefs]);
    const [visibleCols, toggleCol] = useColumnVisibility('redwire_col_findings', findingColumns);
    const col = (key: string) => visibleCols.has(key);

    // View state lives in the URL (f_-prefixed: the engagement page hosts
    // several lists); the sort default is the last one this browser used.
    const listSpec = useMemo(() => findingListSpec(), []);
    const [p, setP] = useListParams(listSpec, 'f_');
    const paging = useListPaging({ maxRows: LIST_ROW_CAPS.findings.max, page: p.page, size: p.size, setPage: (n) => setP({ page: n }), setSize: (n) => setP({ size: n }), resetKey: p });
    const [sheet, setSheet] = useListParams(SHEET_SPEC);

    // Search and created-by are typed: keep the keystrokes local and commit
    // them to the URL (and the server query) after a pause.
    const [searchText, setSearchText] = useState(p.q);
    const [createdByText, setCreatedByText] = useState(p.by);
    const debouncedSearch = useDebounce(searchText, 300);
    const debouncedCreatedBy = useDebounce(createdByText, 300);
    useEffect(() => { if (debouncedSearch !== p.q) setP({ q: debouncedSearch }); }, [debouncedSearch]); // eslint-disable-line react-hooks/exhaustive-deps
    useEffect(() => { if (debouncedCreatedBy !== p.by) setP({ by: debouncedCreatedBy }); }, [debouncedCreatedBy]); // eslint-disable-line react-hooks/exhaustive-deps
    // Back / forward changes the URL under us: follow it.
    useEffect(() => { setSearchText(p.q); }, [p.q]);
    useEffect(() => { setCreatedByText(p.by); }, [p.by]);
    const search = searchText;
    const setSearch = setSearchText;

    // Data: one server page plus the facets (unfiltered total, categories).
    const { data: page, isLoading, isFetching, isError: loadFailed, error: loadError, refetch: refetchList } = useFindingsPage({
        engagement_id: engagementId,
        q: p.q || undefined,
        severity: p.sev,
        status: p.status,
        category: p.cat,
        tag: p.tag,
        created_by: p.by || undefined,
        created_after: p.after || undefined,
        sort_by: p.sort,
        sort_order: p.dir as 'asc' | 'desc',
        ...paging.request,
    });
    const { data: facets } = useFindingFacets(engagementId);
    const rows = page?.rows ?? [];
    const total = page?.total ?? 0;
    // The skeleton draws the rows that will arrive: the tab badge's count.
    const { data: counts } = useEngagementCounts(engagementId);
    const bodyRef = useRef<HTMLTableSectionElement>(null);
    const expected = useExpectedRows('eng-findings', {
        known: counts?.findings, skip: paging.request.skip, cap: paging.request.limit, fallback: 8,
        rendered: isLoading || loadFailed ? undefined : rows.length, total, bodyRef,
    });
    // Linked-notes tooltips come from the lightweight note-links endpoint —
    // no need to download every note body just to show which notes link here.
    const { data: noteLinks } = useEngagementNoteLinks(engagementId);
    const notesByFinding = noteLinks?.finding || {};

    // Detail sheet: ?finding=<id>, so a link or reload reopens it.
    const selectedFindingId = sheet.finding || null;

    // View mode toggle: 'panel' = side sheet, 'page' = full page nav
    const [viewMode, setViewMode] = useState<'panel' | 'page'>(() => {
        if (typeof window !== 'undefined') return (readPref('redwire_finding_view_mode') as 'panel' | 'page') || 'panel';
        return 'panel';
    });
    useEffect(() => { writePref('redwire_finding_view_mode', viewMode); }, [viewMode]);

    const handleFindingClick = (findingId: string) => {
        if (viewMode === 'page') {
            router.push(`/findings/${findingId}?engagementId=${engagementId}&tab=findings`);
        } else {
            setSheet({ finding: findingId });
        }
    };

    const [showFilters, setShowFilters] = useState(false);
    // The filter panel's shape, over the URL state.
    const filters = {
        severities: p.sev, statuses: p.status, categories: p.cat, tags: p.tag,
        createdBy: createdByText, dateAfter: p.after,
    };
    type Filters = typeof filters;
    const setFilters = (next: Filters | ((prev: Filters) => Filters)) => {
        const f = typeof next === 'function' ? next(filters) : next;
        if (f.createdBy !== createdByText) setCreatedByText(f.createdBy);
        setP({ sev: f.severities, status: f.statuses, cat: f.categories, tag: f.tags, after: f.dateAfter });
    };
    const { data: allTags = [] } = useTags('finding');
    const { data: findingTypes = [] } = useConfigurableTypes('finding');
    // Category options are the categories in use (free-form), colour-matched
    // to configurable types by name where available.
    const categoryColor: Record<string, string> = {};
    findingTypes.forEach((t) => { if (t.color) categoryColor[t.name.toLowerCase()] = t.color; });
    const categoryOptions = (facets?.categories ?? [])
        .map((c) => ({ value: c, label: c, color: categoryColor[c.toLowerCase()] || null }));

    const hasActiveFilters = filters.severities.length > 0 || filters.statuses.length > 0 || filters.categories.length > 0 || filters.tags.length > 0 || !!filters.createdBy || !!filters.dateAfter;

    const toggleMulti = (key: 'severities' | 'statuses', val: string) => {
        setFilters(prev => {
            const cur = prev[key];
            return { ...prev, [key]: cur.includes(val) ? cur.filter(v => v !== val) : [...cur, val] };
        });
    };
    const clearFilters = () => setFilters({ severities: [], statuses: [], categories: [], tags: [], createdBy: '', dateAfter: '' });

    const sortField = p.sort;
    const sortOrder = p.dir as 'asc' | 'desc';
    const handleSort = (field: string) => {
        if (sortField === field) {
            const next = sortOrder === 'asc' ? 'desc' : 'asc';
            setP({ dir: next });
            writePref('redwire_sort_engagement_findings_order', next);
        } else {
            setP({ sort: field, dir: 'asc' });
            writePref('redwire_sort_engagement_findings_field', field);
            writePref('redwire_sort_engagement_findings_order', 'asc');
        }
    };

    return (
        <>
        <Card className="border-slate-800 bg-slate-900/50">
            <CardHeader className="flex flex-row items-center justify-between">
                <div>
                    <CardTitle className="text-white">Findings</CardTitle>
                    <CardDescription>Manage and track security vulnerabilities</CardDescription>
                </div>
                <div className="flex items-center gap-2">
                    <div className="relative w-64 mr-2">
                        <Search className="absolute left-2 top-2.5 h-4 w-4 text-slate-400" />
                        <Input placeholder="Search findings…" className="pl-8 bg-slate-900/50 border-slate-700 text-xs h-9" value={search} onChange={(e) => setSearch(e.target.value)} />
                    </div>
                    <span className="w-32 shrink-0 flex justify-end overflow-hidden mr-1">
                        {!isLoading && <ResultCount count={total} total={facets?.total} noun="finding" />}
                    </span>
                    <Button aria-label="Advanced Filters"
                        size="icon" variant="ghost"
                        className={cn("h-9 w-9", hasActiveFilters ? "text-primary bg-primary/10" : "text-slate-400 hover:text-white")}
                        title="Advanced Filters"
                        onClick={() => setShowFilters(!showFilters)}
                    >
                        <Filter className="h-4 w-4" />
                    </Button>
                    <ColumnToggle columns={findingColumns} visible={visibleCols} onToggle={toggleCol} />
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
                    <ReviewPreviousFindingsButton engagementId={engagementId} />
                    {canCreateFinding && (
                        <Button onClick={() => router.push(`/findings/new?engagementId=${engagementId}`)} size="sm" {...track('finding.create')}>
                            <Plus className="h-4 w-4 mr-2" />
                            Add Finding
                        </Button>
                    )}
                </div>
            </CardHeader>

            {/* Active filter chips */}
            {hasActiveFilters && (
                <div className="px-6 pb-2 flex flex-wrap gap-1.5">
                    {filters.severities.map(s => (
                        <Badge key={s} className="bg-red-500/10 text-red-400 border border-red-500/20 text-[10px] gap-1 pr-1 cursor-pointer hover:bg-red-500/20" onClick={() => toggleMulti('severities', s)}>
                            {s}<X className="h-3 w-3" />
                        </Badge>
                    ))}
                    {filters.statuses.map(s => (
                        <Badge key={s} className="bg-primary/10 text-primary border border-primary/20 text-[10px] gap-1 pr-1 cursor-pointer hover:bg-primary/20" onClick={() => toggleMulti('statuses', s)}>
                            {findingStatuses.label(s)}<X className="h-3 w-3" />
                        </Badge>
                    ))}
                    {filters.createdBy && (
                        <Badge className="bg-blue-500/10 text-blue-400 border border-blue-500/20 text-[10px] gap-1 pr-1 cursor-pointer hover:bg-blue-500/20" onClick={() => setFilters(p => ({ ...p, createdBy: '' }))}>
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
                        {/* Severity */}
                        <div className="flex flex-col gap-1.5">
                            <span className="text-[10px] uppercase tracking-wider text-slate-500 font-medium">Severity</span>
                            <div className="flex flex-wrap gap-x-3 gap-y-1">
                                {['CRITICAL','HIGH','MEDIUM','LOW','INFO'].map(s => (
                                    <label key={s} className="flex items-center gap-1.5 cursor-pointer">
                                        <Checkbox checked={filters.severities.includes(s)} onCheckedChange={() => toggleMulti('severities', s)} className="h-3.5 w-3.5" />
                                        <span className={cn('text-xs font-medium', severityColors[s]?.split(' ')[1] ?? 'text-slate-300')}>{s}</span>
                                    </label>
                                ))}
                            </div>
                        </div>
                        {/* Status */}
                        <div className="flex flex-col gap-1.5">
                            <span className="text-[10px] uppercase tracking-wider text-slate-500 font-medium">Status</span>
                            <div className="flex flex-wrap gap-x-3 gap-y-1">
                                {findingStatuses.list.map(({ key: s, label }) => (
                                    <label key={s} className="flex items-center gap-1.5 cursor-pointer">
                                        <Checkbox checked={filters.statuses.includes(s)} onCheckedChange={() => toggleMulti('statuses', s)} className="h-3.5 w-3.5" />
                                        <span className="text-xs text-slate-300">{label}</span>
                                    </label>
                                ))}
                            </div>
                        </div>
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
                        {/* Created By */}
                        <div className="flex flex-col gap-1.5">
                            <span className="text-[10px] uppercase tracking-wider text-slate-500 font-medium">Created By</span>
                            <input
                                type="text"
                                placeholder="username…"
                                value={filters.createdBy}
                                onChange={e => setFilters(p => ({ ...p, createdBy: e.target.value }))}
                                className="h-7 text-xs bg-slate-800/50 border border-slate-700 rounded px-2 text-white placeholder:text-slate-600 focus:outline-none focus:border-primary w-32"
                            />
                        </div>
                        {/* Date After */}
                        <div className="flex flex-col gap-1.5">
                            <span className="text-[10px] uppercase tracking-wider text-slate-500 font-medium">Created After</span>
                            <input
                                type="date"
                                value={filters.dateAfter}
                                onChange={e => setFilters(p => ({ ...p, dateAfter: e.target.value }))}
                                className="h-7 text-xs bg-slate-800/50 border border-slate-700 rounded px-2 text-white focus:outline-none focus:border-primary w-36 [color-scheme:dark]"
                            />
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
                <LoadSwap loading={isLoading}>
                    {isLoading ? (
                        <TableRowsSkeleton rows={expected.rows} rowHeight={expected.rowHeight ?? 73} emptyHeight={160} label="Loading findings" />
                    ) : loadFailed ? (
                        <QueryError title="Couldn't load findings" error={loadError} onRetry={() => { void refetchList(); }} />
                    ) : total === 0 ? (
                        <EmptyState icon={Bug} title={search || hasActiveFilters ? 'No findings match your search or filters' : 'No findings yet'} />
                    ) : (
                        <Table>
                            <TableHeader>
                                <TableRow className="border-slate-800">
                                    <TableHead className="text-slate-400 cursor-pointer hover:text-white transition-colors" onClick={() => handleSort('title')}><div className="flex items-center">Title <SortIcon field="title" currentField={sortField} order={sortOrder} /></div></TableHead>
                                    {col('severity') && <TableHead className="text-slate-400 cursor-pointer hover:text-white transition-colors" onClick={() => handleSort('severity')}><div className="flex items-center">Severity <SortIcon field="severity" currentField={sortField} order={sortOrder} /></div></TableHead>}
                                    {col('status') && <TableHead className="text-slate-400 cursor-pointer hover:text-white transition-colors" onClick={() => handleSort('status')}><div className="flex items-center">Status <SortIcon field="status" currentField={sortField} order={sortOrder} /></div></TableHead>}
                                    {col('discussions') && <TableHead className="text-slate-400 cursor-pointer hover:text-white transition-colors" onClick={() => handleSort('unresolved_thread_count')}><div className="flex items-center">Discussions <SortIcon field="unresolved_thread_count" currentField={sortField} order={sortOrder} /></div></TableHead>}
                                    {col('createdBy') && <TableHead className="text-slate-400 cursor-pointer hover:text-white transition-colors" onClick={() => handleSort('created_by_username')}><div className="flex items-center">Created By <SortIcon field="created_by_username" currentField={sortField} order={sortOrder} /></div></TableHead>}
                                    {col('created') && <TableHead className="text-slate-400 cursor-pointer hover:text-white transition-colors" onClick={() => handleSort('created_at')}><div className="flex items-center">Created <SortIcon field="created_at" currentField={sortField} order={sortOrder} /></div></TableHead>}
                                    {col('tags') && <TableHead className="text-slate-400">Tags</TableHead>}
                                    {col('links') && <TableHead className="text-slate-400">Links</TableHead>}
                                    <CustomFieldListHeads entity="finding" isVisible={col} sortField={sortField} sortOrder={sortOrder} onSort={handleSort} />
                                    <TableHead className="text-right text-slate-400">Actions</TableHead>
                                </TableRow>
                            </TableHeader>
                            <TableBody ref={bodyRef}>
                                {rows.map((finding) => (
                                    <FindingRow
                                        key={finding.id}
                                        finding={finding}
                                        engagementId={engagementId}
                                        onAddVaultItem={onAddVaultItem}
                                        onAddCleanup={onAddCleanup}
                                        noteItems={notesByFinding[finding.id] || []}
                                        col={col}
                                        onViewDetail={handleFindingClick}
                                    />
                                ))}
                            </TableBody>
                        </Table>
                    )}
                </LoadSwap>
                <ListPagination
                    {...paging.pager} total={isLoading ? (expected.total ?? 0) : total} isFetching={isFetching} placeholder={isLoading}
                />
            </CardContent>
        </Card>
        <FindingDetailSheet
            findingId={selectedFindingId}
            engagementId={engagementId}
            open={!!selectedFindingId}
            onOpenChange={(open) => { if (!open) setSheet({ finding: '' }); }}
            nonModal
        />
        </>
    );
}
