/**
 * engagements/page.tsx — Engagements List Page
 *
 * Sortable, searchable table of all engagements. Supports:
 *  - Filters (status, type, tag, start-date range, created range, client
 *    with sub-clients, proposed) in the URL (lib/list-filters), so the
 *    Stats engagement charts can link here; saved views
 *  - Export to .zip (creates downloadable engagement archive)
 *  - Import from .zip with user-mapping dialog for unmatched users
 *  - Per-row action menu: view, edit, export, delete (permission-gated)
 *  - Real-time updates via WebSocket for engagement CRUD events
 *  - Search, filters, sort and page in the URL; the sort default is this
 *    browser's last choice (localStorage)
 */
'use client';

import { EmptyState } from '@/components/ui/empty-state';
import { QueryError } from '@/components/ui/query-error';
import { readPref, writePref } from '@/lib/prefs';
import { Suspense, useState, useEffect, useMemo, useRef } from 'react';
import { useRouter } from 'next/navigation';
import DashboardLayout from '@/components/layout/dashboard-layout';
import { PageShell, PageHeader } from '@/components/layout/page-shell';
import { PageReminder } from '@/components/page-reminder';
import { Card, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Badge } from '@/components/ui/badge';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { EngagementExportModal } from '@/components/engagements/engagement-export-modal';
import { EngagementImportPreviewModal, type ImportPreview, type ArchivedUser, type LocalUser } from '@/components/engagements/engagement-import-preview-modal';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Label } from '@/components/ui/label';
import {
    DropdownMenu,
    DropdownMenuContent,
    DropdownMenuItem,
    DropdownMenuSeparator,
    DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import {
    Table,
    TableBody,
    TableCell,
    TableHead,
    TableHeader,
    TableRow,
} from '@/components/ui/table';
import { CustomFieldListHeads, CustomFieldListCells } from '@/components/custom-fields/custom-field-list-columns';
import { MarkingProfilePill } from '@/components/marking/marking-profile-pill';
import { useMarkingProfiles, type MarkingProfile } from '@/lib/hooks/use-marking-profiles';
import { Plus, Search, Eye, Pencil, Trash2, Briefcase, ArrowUpDown, ArrowUp, ArrowDown, Upload, Download, Users, ArrowRight, CheckCircle2, AlertCircle, MoreVertical, Filter, X, KeyRound, Tag as TagIcon } from 'lucide-react';
import { useEngagementsPage, useDeleteEngagement, type Engagement } from '@/lib/hooks/use-engagements';
import { useTags } from '@/lib/hooks/use-findings';
import { MultiSelectFilter } from '@/components/ui/multi-select-filter';
import { useDebounce } from '@/lib/hooks/use-debounce';
import { useListParams } from '@/lib/hooks/use-list-params';
import { useListPaging } from '@/lib/hooks/use-list-paging';
import { LIST_ROW_CAPS } from '@/lib/list-row-caps';
import { type ParamSpec } from '@/lib/list-params';
import {
    ENGAGEMENT_FILTERS, clearedFilters, filterKeys, hasActiveFilters as filtersActive, pruneFilters,
    type EngagementFilters,
} from '@/lib/list-filters';
import { ListFilterBar, FilterField, useClientScopeReference } from '@/components/lists/list-filter-bar';
import { SavedViewsBar } from '@/components/lists/saved-views-bar';
import { DateRangeFilter } from '@/components/ui/date-range-filter';
import { ListPagination } from '@/components/ui/list-pagination';
import { useEngagementTypes } from '@/lib/hooks/use-engagement-types';
import { toast } from 'sonner';
import { cn, pluralize } from '@/lib/utils';
import { useCanEdit, useCanDelete, useGlobalPermission } from '@/lib/hooks/use-permissions';
import { useConfirmDialog, getErrorMessage } from '@/components/ui/confirm-dialog';
import api, { apiErrorMessage } from '@/lib/api';
import { useLiveInvalidate } from '@/lib/hooks/use-collaboration';
import { ENGAGEMENT_PIPELINE, ENGAGEMENT_STATUSES, ENGAGEMENT_STATUS_LABELS, ENGAGEMENT_STATUS_BADGE, ENGAGEMENT_STATUS_BADGE_FALLBACK } from '@/lib/engagement-status';

const SHOW_PROPOSED_PREF = 'redwire_engagements_show_proposed';
import { Spinner } from '@/components/ui/spinner';
import { TableRowsSkeleton } from '@/components/ui/skeletons';
import { LoadSwap } from '@/components/ui/load-swap';
import { useExpectedRows } from '@/lib/hooks/use-expected-rows';
import { activate } from '@/lib/a11y';
import { formatDate } from '@/lib/dates';
import { track } from '@/lib/usage-features';
import { afterMenuClose } from '@/lib/after-menu-close';
import { PinMenuItem } from '@/components/layout/pin-button';




type SortField = 'name' | 'engagement_type' | 'status' | 'start_date' | 'end_date';
type SortOrder = 'asc' | 'desc';


interface EngagementRowProps {
    engagement: Engagement;
    handleView: (id: string) => void;
    handleEdit: (id: string) => void;
    handleDelete: (id: string) => void;
    handleExport: (id: string, name: string) => void;
    isDeleting: boolean;
    isExporting: string | null;
    typeLabels: Record<string, string>;
    markingProfile?: MarkingProfile;
}

const EngagementRow = ({ engagement, handleView, handleEdit, handleDelete, handleExport, isDeleting, isExporting, typeLabels, markingProfile }: EngagementRowProps) => {
    const canEdit = useCanEdit(engagement.id, 'engagement', engagement.created_by);
    const canDelete = useCanDelete(engagement.id, 'engagement', engagement.created_by);
    // The backend also needs every view permission on the engagement.
    const canExport = useGlobalPermission('export_engagement');

    return (
        <TableRow
            className="border-slate-800 hover:bg-slate-800/50 cursor-pointer transition-colors"
            {...activate(() => handleView(engagement.id))}
        >
            <TableCell className="font-medium text-white">
                <div>
                    <div className="font-semibold">{engagement.name}</div>
                    {engagement.description && (
                        <div className="text-sm text-slate-400 truncate max-w-md">
                            {engagement.description}
                        </div>
                    )}
                    {engagement.tags && engagement.tags.length > 0 && (
                        <div className="flex flex-wrap gap-1 mt-1">
                            {engagement.tags.slice(0, 4).map((tag: { id: string; name: string; color: string | null }) => (
                                <span
                                    key={tag.id}
                                    className="inline-flex items-center gap-1 text-[9px] font-medium px-1.5 py-0.5 rounded-full border"
                                    style={{
                                        backgroundColor: tag.color ? `${tag.color}18` : '#1e293b',
                                        borderColor: tag.color ? `${tag.color}40` : '#334155',
                                        color: tag.color ?? '#94a3b8',
                                    }}
                                >
                                    <span
                                        className="w-1 h-1 rounded-full"
                                        style={{ backgroundColor: tag.color ?? '#94a3b8' }}
                                    />
                                    {tag.name}
                                </span>
                            ))}
                            {engagement.tags.length > 4 && (
                                <span className="text-[9px] text-slate-500 self-center">+{engagement.tags.length - 4}</span>
                            )}
                        </div>
                    )}
                </div>
            </TableCell>
            <TableCell className="text-slate-300">
                <span className="text-sm">{typeLabels[engagement.engagement_type] || engagement.engagement_type}</span>
            </TableCell>
            <TableCell>
                <Badge className={ENGAGEMENT_STATUS_BADGE[engagement.status] || ENGAGEMENT_STATUS_BADGE_FALLBACK}>
                    {ENGAGEMENT_STATUS_LABELS[engagement.status] ?? engagement.status}
                </Badge>
            </TableCell>
            <TableCell>
                <MarkingProfilePill profile={markingProfile} defaultLevel={engagement.default_classification_level} />
            </TableCell>
            <TableCell className="text-slate-300 text-sm">
                {engagement.start_date ? formatDate(new Date(engagement.start_date)) : <span className="text-slate-500">—</span>}
            </TableCell>
            <TableCell className="text-slate-300 text-sm">
                {engagement.end_date ? formatDate(new Date(engagement.end_date)) : <span className="text-slate-500">—</span>}
            </TableCell>
            <CustomFieldListCells entity="engagement" value={engagement.custom_fields} />
            <TableCell className="text-right">
                <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                        <Button aria-label="More actions"
                            variant="ghost"
                            size="icon"
                            className="h-8 w-8 text-slate-400 hover:text-white hover:bg-slate-800"
                            onClick={(e) => e.stopPropagation()}
                        >
                            <MoreVertical className="h-4 w-4" />
                        </Button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent
                        align="end"
                        className="w-44"
                        onClick={(e) => e.stopPropagation()}
                    >
                        <DropdownMenuItem onClick={() => handleView(engagement.id)}>
                            <Eye className="h-4 w-4 mr-2" />
                            View
                        </DropdownMenuItem>
                        {canEdit && (
                            <DropdownMenuItem onClick={() => afterMenuClose(() => handleEdit(engagement.id))}>
                                <Pencil className="h-4 w-4 mr-2" />
                                Edit
                            </DropdownMenuItem>
                        )}
                        {canExport && (
                            <DropdownMenuItem
                                onClick={() => afterMenuClose(() => handleExport(engagement.id, engagement.name))}
                                {...track('engagement.export')}
                                disabled={isExporting === engagement.id}
                            >
                                {isExporting === engagement.id ? (
                                    <Spinner className="mr-2" />
                                ) : (
                                    <Download className="h-4 w-4 mr-2" />
                                )}
                                Export
                            </DropdownMenuItem>
                        )}
                        <PinMenuItem kind="engagement" id={engagement.id} label={engagement.name} />
                        {canDelete && (
                            <>
                                <DropdownMenuSeparator />
                                <DropdownMenuItem
                                    onClick={() => afterMenuClose(() => handleDelete(engagement.id))}
                                    className="text-red-400 focus:text-red-400"
                                    disabled={isDeleting}
                                >
                                    {isDeleting ? (
                                        <Spinner className="mr-2" />
                                    ) : (
                                        <Trash2 className="h-4 w-4 mr-2" />
                                    )}
                                    Delete
                                </DropdownMenuItem>
                            </>
                        )}
                    </DropdownMenuContent>
                </DropdownMenu>
            </TableCell>
        </TableRow>
    );
};

const SORT_FIELDS = ['name', 'engagement_type', 'status', 'start_date', 'end_date'] as const;

/** URL keys of the engagements list; the sort and "show proposed" defaults
 *  are this browser's last choice. */
function engagementsPageSpec() {
    const field = readPref('redwire_sort_engagements_field');
    return {
        q: { kind: 'string' },
        ...ENGAGEMENT_FILTERS,
        include_proposed: { ...ENGAGEMENT_FILTERS.include_proposed, default: readPref(SHOW_PROPOSED_PREF) === '1' ? 'true' : 'false' },
        mine: { kind: 'enum', values: ['0', '1'], default: '0' },
        sort: { kind: 'enum', values: SORT_FIELDS, default: field && (SORT_FIELDS as readonly string[]).includes(field) ? field : 'start_date' },
        dir: { kind: 'enum', values: ['asc', 'desc'], default: readPref('redwire_sort_engagements_order') === 'asc' ? 'asc' : 'desc' },
        page: { kind: 'int', default: 1, min: 1 },
        size: { kind: 'int', default: 25, min: 1, max: 500 },
    } satisfies ParamSpec;
}

// useSearchParams (the list's URL state) needs a Suspense boundary for the
// production build's prerender.
export default function EngagementsPage() {
    return <Suspense fallback={null}><EngagementsList /></Suspense>;
}

function EngagementsList() {
    const router = useRouter();
    const spec = useMemo(() => engagementsPageSpec(), []);
    const [p, setP] = useListParams(spec);
    const [searchTerm, setSearchTerm] = useState(p.q);

    // ── Live updates via WebSocket ───────────────────────────────
    useLiveInvalidate({ types: ['engagement'], keys: [['engagements']] });

    // Filters from the URL, less a client or tag that no longer resolves
    // (deleted, or a client the caller can't see). The request waits for
    // the client list when a client filter is set.
    const scope = useClientScopeReference();
    const { data: engagementTagList } = useTags('engagement');
    const engagementTags = engagementTagList ?? [];
    const filters = useMemo(() => pruneFilters(
        Object.fromEntries(filterKeys('engagements').map((k) => [k, p[k]])) as EngagementFilters,
        { client_id: scope.clientIds, tag: engagementTagList?.map((t) => t.id) },
    ), [p, scope.clientIds, engagementTagList]);
    const referencesReady = !p.client_id.length || !!scope.clientIds;
    // "Show proposed" is a view toggle with a remembered default, not a filter.
    const filtering = filtersActive('engagements', { ...filters, include_proposed: 'false' });
    const activeFilterCount = [
        filters.status.length, filters.type.length, filters.tag.length, filters.client_id.length,
        filters.from || filters.to, filters.created_after || filters.created_before,
    ].filter(Boolean).length;
    // Filter row is collapsed by default so search is the primary control.
    // The Filter button toggles it; it starts open when the URL already
    // carries a filter (reload, shared link, a Stats link) so the state is
    // visible.
    const [showFilters, setShowFilters] = useState<boolean>(() => filtering || p.mine === '1');

    // PROPOSED engagements normally live on the Planning page. Admins,
    // read-only admins, and team leads can opt to mix them in here too.
    // TODO: replace this hardcoded role trio with a proper permission
    // (e.g. `engagement_view_proposed`) once a second consumer needs it
    // — same gate is currently inlined in
    // backend/routers/engagements.py for `/engagements/proposed`.
    // The API gates proposed engagements on VIEW_ALL_ENGAGEMENTS (admins pass,
    // read-only admins hold it as a view permission; a team lead needs the
    // group grant like anyone else).
    const canSeeProposed = useGlobalPermission('view_all_engagements');
    // Creating and importing an engagement both need create_engagement.
    const canCreate = useGlobalPermission('create_engagement');
    const showProposed = filters.include_proposed === 'true';
    const setShowProposed = (on: boolean) => {
        writePref(SHOW_PROPOSED_PREF, on ? '1' : '0');
        setP({ include_proposed: on ? 'true' : 'false' });
    };
    const sortField = p.sort as SortField;
    const sortOrder = p.dir as SortOrder;

    // All-access users (admins / team leads) can narrow the list to just the
    // engagements they're assigned to.
    const showMine = p.mine === '1';
    // Debounce the search so typing fires one request after a pause, not one
    // per keystroke. The input stays bound to searchTerm for instant feedback.
    // Any change to the URL state other than the page itself goes back to
    // page 1 (useListParams).
    const debouncedSearch = useDebounce(searchTerm, 300);
    useEffect(() => { if (debouncedSearch !== p.q) setP({ q: debouncedSearch }); }, [debouncedSearch]); // eslint-disable-line react-hooks/exhaustive-deps
    useEffect(() => { setSearchTerm(p.q); }, [p.q]);
    const paging = useListPaging({ maxRows: LIST_ROW_CAPS.engagements.max, page: p.page, size: p.size, setPage: (n) => setP({ page: n }), setSize: (n) => setP({ size: n }), resetKey: p });
    // Infinite mode asks for the whole window from the top as "page 1".
    const page = paging.infinite ? 1 : p.page;
    const pageSize = paging.request.limit;

    const engagementsQuery = useEngagementsPage({
        includeProposed: canSeeProposed && showProposed,
        mine: canSeeProposed && showMine,
        page,
        pageSize,
        q: p.q,
        status: filters.status,
        type: filters.type,
        startDateFrom: filters.from,
        startDateTo: filters.to,
        createdAfter: filters.created_after,
        createdBefore: filters.created_before,
        clientIds: filters.client_id,
        includeDescendants: filters.include_descendants !== 'false',
        tagIds: filters.tag,
        sortBy: sortField,
        sortOrder,
    }, referencesReady);
    const engagements = engagementsQuery.data?.items ?? [];
    const totalEngagements = engagementsQuery.data?.total ?? 0;
    const isLoading = engagementsQuery.isLoading;
    const error = engagementsQuery.error;
    const { data: engagementTypes = [] } = useEngagementTypes();
    const deleteEngagement = useDeleteEngagement();
    const { confirm, ConfirmDialog } = useConfirmDialog();
    const [isExporting] = useState<string | null>(null);
    const [exportTarget, setExportTarget] = useState<{ id: string; name: string } | null>(null);
    const [isImporting, setIsImporting] = useState(false);
    const importInputRef = useRef<HTMLInputElement>(null);
    const [importFile, setImportFile] = useState<File | null>(null);
    const [importPwPrompt, setImportPwPrompt] = useState<{ file: File } | null>(null);
    const [importPassphrase, setImportPassphrase] = useState('');
    const [importPreview, setImportPreview] = useState<ImportPreview | null>(null);
    const [showUserMapping, setShowUserMapping] = useState(false);
    const [userMappingData, setUserMappingData] = useState<{
        engagementName: string;
        matchedUsers: ArchivedUser[];
        unmatchedUsers: ArchivedUser[];
        localUsers: LocalUser[];
    } | null>(null);
    const [userMapping, setUserMapping] = useState<Record<string, string>>({});

    // Build dynamic type label lookup
    const typeLabels: Record<string, string> = {};
    engagementTypes.forEach(t => { typeLabels[t.name] = t.description || t.name; });

    const hasActiveFilters = filtering || searchTerm !== '';
    const clearFilters = () => {
        // Every filter but the "show proposed" toggle.
        const cleared: Record<string, unknown> = { ...clearedFilters('engagements') };
        delete cleared.include_proposed;
        setSearchTerm('');
        setP({ ...(cleared as Partial<EngagementFilters>), q: '' });
    };

    // Server does search/filter/sort now — see useEngagementsPage. Anything
    // rendered from the list should reference `engagements` directly.
    const filteredEngagements = engagements;
    // No count before the first load: draw the rows (and pagers) the list showed last time.
    const bodyRef = useRef<HTMLTableSectionElement>(null);
    const expected = useExpectedRows('engagements', {
        cap: paging.request.limit, fallback: 8,
        rendered: isLoading || error ? undefined : filteredEngagements.length, total: totalEngagements, bodyRef,
    });
    const { data: markingProfiles = [] } = useMarkingProfiles();
    const markingProfilesById = new Map(markingProfiles.map((p) => [p.id, p]));

    const handleSort = (field: SortField) => {
        const dir: SortOrder = sortField === field ? (sortOrder === 'asc' ? 'desc' : 'asc') : 'asc';
        setP({ sort: field, dir });
        writePref('redwire_sort_engagements_field', field);
        writePref('redwire_sort_engagements_order', dir);
    };

    const SortIcon = ({ field }: { field: SortField }) => {
        if (sortField !== field) return <ArrowUpDown className="h-3 w-3 ml-1 opacity-50" />;
        return sortOrder === 'asc' ? <ArrowUp className="h-3 w-3 ml-1" /> : <ArrowDown className="h-3 w-3 ml-1" />;
    };

    const handleView = (id: string) => {
        router.push(`/engagements/${id}`);
    };

    const handleEdit = (id: string) => {
        router.push(`/engagements/${id}/edit`);
    };

    const handleDelete = async (id: string) => {
        const confirmed = await confirm({
            title: 'Delete Engagement',
            description: 'Are you sure you want to delete this engagement? All associated findings, test cases, and data will be permanently removed.',
        });
        if (!confirmed) return;

        try {
            await deleteEngagement.mutateAsync(id);
            toast.success('Engagement deleted');
        } catch (error) {
            console.error('Failed to delete engagement:', error);
            toast.error(getErrorMessage(error, 'Failed to delete engagement'));
        }
    };

    const handleCreate = () => {
        router.push('/engagements/new');
    };

    const handleExport = (id: string, name: string) => {
        // Hand off to the modal so the user sees the plaintext-secret warning
        // (when applicable) and can opt into an AES passphrase before the
        // download fires. The modal owns the actual fetch.
        setExportTarget({ id, name });
    };

    const handleImport = async (e: React.ChangeEvent<HTMLInputElement>) => {
        const file = e.target.files?.[0];
        if (!file) return;
        if (!file.name.endsWith('.zip')) {
            toast.error('Please select a .zip file');
            return;
        }
        setImportFile(file);
        // Encrypted archives carry the `.enc.zip` suffix the export side
        // writes — surface the passphrase prompt before the upload so we
        // don't burn a 400 round-trip on the common case. Renamed-out-of-
        // suffix encrypted archives still get caught by the catch branch
        // below.
        if (file.name.endsWith('.enc.zip')) {
            setImportPassphrase('');
            setImportPwPrompt({ file });
            if (importInputRef.current) importInputRef.current.value = '';
            return;
        }
        await runImportPreview(file, undefined);
        if (importInputRef.current) importInputRef.current.value = '';
    };

    // Shared preview path. Both the unencrypted entry and the encrypted
    // entry (after the passphrase prompt) end here. The passphrase rides
    // the X-Import-Passphrase header on both the preview and the
    // subsequent import call (server validates length and decrypts).
    // On success the preview modal opens so the operator can review
    // archive contents before committing the import.
    const runImportPreview = async (file: File, passphrase: string | undefined) => {
        setIsImporting(true);
        try {
            const previewData = new FormData();
            previewData.append('file', file);
            const headers: Record<string, string> = { 'Content-Type': 'multipart/form-data' };
            if (passphrase) headers['X-Import-Passphrase'] = passphrase;
            const resp = await api.post('/engagements/import/preview', previewData, { headers });
            setImportPreview(resp.data as ImportPreview);
            setIsImporting(false);
        } catch (err) {
            const detail = apiErrorMessage(err, '');
            // Backend signals encrypted-without-passphrase / wrong-passphrase
            // with a 400 + a descriptive detail. Switch to the prompt instead
            // of just toasting so the user can recover in-flow.
            const lower = String(detail).toLowerCase();
            if (lower.includes('encrypted') || lower.includes('decrypt')) {
                setImportPassphrase('');
                setImportPwPrompt({ file });
                setIsImporting(false);
                return;
            }
            toast.error(`Import preview failed: ${detail}`);
            setIsImporting(false);
        }
    };

    // User confirmed the preview. Either jump to the mapping dialog
    // (unmatched users present) or fire the import directly.
    const handleConfirmPreview = () => {
        const preview = importPreview;
        if (!preview || !importFile) return;
        setImportPreview(null);
        // Every archive user goes through the mapping dialog: the import only
        // credits records through the mapping sent, so local matches are
        // pre-selected there (and can be changed) instead of being assumed.
        if (preview.matched_users.length + preview.unmatched_users.length > 0) {
            setUserMappingData({
                engagementName: preview.engagement_name,
                matchedUsers: preview.matched_users,
                unmatchedUsers: preview.unmatched_users,
                localUsers: preview.local_users,
            });
            const initial: Record<string, string> = {};
            preview.matched_users.forEach((u) => { initial[u.id] = u.suggested_id || ''; });
            preview.unmatched_users.forEach((u) => { initial[u.id] = ''; });
            setUserMapping(initial);
            setShowUserMapping(true);
        } else {
            doImport(importFile, {}, importPassphrase || undefined);
        }
    };

    const handleCancelPreview = () => {
        setImportPreview(null);
        setImportFile(null);
        setImportPassphrase('');
    };

    const doImport = async (file: File, mapping: Record<string, string>, passphrase?: string) => {
        setIsImporting(true);
        try {
            const formData = new FormData();
            formData.append('file', file);
            formData.append('user_mapping', JSON.stringify(mapping));
            const headers: Record<string, string> = { 'Content-Type': 'multipart/form-data' };
            if (passphrase) headers['X-Import-Passphrase'] = passphrase;
            const resp = await api.post('/engagements/import', formData, { headers });
            toast.success(`Imported: ${resp.data.name}`);
            const skipped: { kind: string; name?: string | null }[] = resp.data.skipped_files || [];
            if (skipped.length > 0) {
                const names = skipped.map(f => f.name || f.kind).slice(0, 5).join(', ');
                toast.warning(`${skipped.length} file${skipped.length === 1 ? ' was' : 's were'} missing from the archive`, {
                    description: `${names}${skipped.length > 5 ? ', …' : ''}. Evidence without its file was not imported; vault items were imported without the attachment.`,
                    duration: 15000,
                });
            }
            setShowUserMapping(false);
            setUserMappingData(null);
            setImportFile(null);
            setImportPassphrase('');
            router.push(`/engagements/${resp.data.id}`);
        } catch (err) {
            const detail = apiErrorMessage(err);
            toast.error(`Import failed: ${detail}`);
        }
        setIsImporting(false);
    };

    const renderMappingRow = (u: ArchivedUser, matchLabel?: string) => (
        <div key={u.id} className="flex items-center gap-3 p-3 bg-slate-800/80 border border-slate-700 rounded-lg">
            <div className="flex-1 min-w-0">
                <p className="text-sm font-medium text-white truncate">
                    {u.full_name || u.username}
                </p>
                <p className="text-xs text-slate-500">
                    {u.username}{u.email ? ` • ${u.email}` : ''}
                    {matchLabel && <span className="text-emerald-400"> • {matchLabel}</span>}
                </p>
            </div>
            <ArrowRight className="h-4 w-4 text-slate-500 flex-shrink-0" />
            <Select
                value={userMapping[u.id] || ''}
                onValueChange={(val) => setUserMapping(prev => ({ ...prev, [u.id]: val }))}
            >
                <SelectTrigger className="w-[200px] bg-slate-900 border-slate-600 text-sm">
                    <SelectValue placeholder="Assign to me" />
                </SelectTrigger>
                <SelectContent className="bg-slate-900 border-slate-700">
                    <SelectItem value="_self" className="text-slate-300">Assign to me</SelectItem>
                    {userMappingData?.localUsers.map((lu) => (
                        <SelectItem key={lu.id} value={lu.id} className="text-slate-300">
                            {lu.full_name || lu.username}
                        </SelectItem>
                    ))}
                </SelectContent>
            </Select>
        </div>
    );

    const handleConfirmImportWithMapping = () => {
        if (importFile) {
            // Clean mapping: remove empty and '_self' entries (those fall back to importer)
            const cleanedMapping: Record<string, string> = {};
            for (const [oldId, newId] of Object.entries(userMapping)) {
                if (newId && newId !== '_self') {
                    cleanedMapping[oldId] = newId;
                }
            }
            doImport(importFile, cleanedMapping, importPassphrase || undefined);
        }
    };

    const handleImportPwSubmit = async () => {
        if (!importPwPrompt || importPassphrase.length < 16) return;
        const file = importPwPrompt.file;
        setImportPwPrompt(null);
        await runImportPreview(file, importPassphrase);
    };

    // Rendered above AND below the table so the rows selector and page
    // indicator stay in reach whether the user is at the top or bottom of a
    // long list. Both instances read the same state, so page/size changes
    // stay in sync.
    // While loading: the bars' space for the remembered total (see `expected`).
    const pagerTotal = isLoading ? (expected.total ?? 0) : totalEngagements;
    const paginationBar = pagerTotal > 0 ? (
        <ListPagination {...paging.pager} total={pagerTotal} isFetching={engagementsQuery.isFetching} placeholder={isLoading} />
    ) : null;

    return (
        <DashboardLayout>
            <PageShell>
                {/* Page Header */}
                <PageHeader icon={Briefcase} title="Engagements" actions={<>
                    <div className="flex items-center gap-2">
                        <input
                            ref={importInputRef}
                            type="file"
                            accept=".zip"
                            onChange={handleImport}
                            className="hidden"
                            id="import-engagement"
                        />
                        {canCreate && <>
                        <Button
                            variant="outline"
                            onClick={() => importInputRef.current?.click()}
                            {...track('engagement.import')}
                            disabled={isImporting}
                            className="border-slate-700 text-slate-300 hover:text-white hover:bg-slate-800"
                        >
                            {isImporting ? (
                                <Spinner className="mr-2" />
                            ) : (
                                <Upload className="h-4 w-4 mr-2" />
                            )}
                            Import
                        </Button>
                        <Button onClick={handleCreate} className="bg-primary hover:bg-primary/90 text-white" {...track('engagement.create')}>
                            <Plus className="h-4 w-4 mr-2" />
                            New Engagement
                        </Button>
                        </>}
                    </div>
                </>} />
                <PageReminder slot="page.engagements" />

                <SavedViewsBar resource="engagements" explicit={{ sort: p.sort, dir: p.dir, include_proposed: canSeeProposed ? p.include_proposed : undefined }} />

                {/* Filters and Search */}
                <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                    <CardContent className="pt-6">
                        <div className="flex flex-col gap-3">
                            {/* Row 1: Search + Filter toggle (search stays narrower
                                than full width so the toggle sits next to it on the
                                same line, matching the assets/findings/testcases pages). */}
                            <div className="flex items-center gap-3">
                                <div className="relative w-full max-w-md">
                                    <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-400" />
                                    <Input
                                        placeholder="Search by name, description, or client…"
                                        value={searchTerm}
                                        onChange={(e) => setSearchTerm(e.target.value)}
                                        className="pl-10 bg-slate-800/50 border-slate-700 text-white"
                                    />
                                    {searchTerm && (
                                        <button aria-label="Clear search"
                                            onClick={() => setSearchTerm('')}
                                            className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-white transition-colors"
                                        >
                                            <X className="h-4 w-4" />
                                        </button>
                                    )}
                                </div>
                                <Button
                                    variant="outline"
                                    onClick={() => setShowFilters(v => !v)}
                                    className={cn(
                                        'border-slate-700 text-slate-300 gap-2',
                                        (showFilters || hasActiveFilters) && 'border-primary/40 text-primary bg-primary/10 hover:bg-primary/15',
                                    )}
                                    aria-expanded={showFilters}
                                >
                                    <Filter className="h-4 w-4" />
                                    Filters
                                    {activeFilterCount > 0 && (
                                        <span className="rounded-full bg-primary/20 text-primary text-xs px-1.5 min-w-[1.25rem] text-center leading-4">
                                            {activeFilterCount}
                                        </span>
                                    )}
                                </Button>
                            </div>
                            {/* Row 2: Filters — hidden by default, toggled by the Filter button
                                above; open on load when the URL carries a filter. The badge
                                count on the toggle shows active filters while collapsed. */}
                            {showFilters && (
                            <ListFilterBar
                                scope={scope}
                                clientIds={filters.client_id}
                                includeDescendants={filters.include_descendants !== 'false'}
                                active={hasActiveFilters}
                                onScopeChange={setP}
                                onClear={clearFilters}
                                trailing={<>
                                    {/* My Engagements toggle (all-access users only) */}
                                    {canSeeProposed && (
                                        <button
                                            type="button"
                                            onClick={() => setP({ mine: showMine ? '0' : '1' })}
                                            className={cn(
                                                'h-8 px-3 rounded-md border text-xs font-medium flex items-center gap-1.5 transition-colors',
                                                showMine
                                                    ? 'bg-primary/15 border-primary/40 text-primary hover:bg-primary/20'
                                                    : 'bg-slate-800/50 border-slate-700 text-slate-400 hover:text-white',
                                            )}
                                            title="Show only engagements I'm assigned to"
                                        >
                                            <span className={cn('h-1.5 w-1.5 rounded-full', showMine ? 'bg-primary' : 'bg-slate-500')} />
                                            My Engagements
                                        </button>
                                    )}
                                    {/* Show Proposed toggle (holders of view_all_engagements) */}
                                    {canSeeProposed && (
                                        <button
                                            type="button"
                                            onClick={() => setShowProposed(!showProposed)}
                                            className={cn(
                                                'h-8 px-3 rounded-md border text-xs font-medium flex items-center gap-1.5 transition-colors',
                                                showProposed
                                                    ? 'bg-teal-500/15 border-teal-500/40 text-teal-300 hover:bg-teal-500/20'
                                                    : 'bg-slate-800/50 border-slate-700 text-slate-400 hover:text-white',
                                            )}
                                            title="Include PROPOSED engagements (Planning page)"
                                        >
                                            <span
                                                className={cn(
                                                    'h-1.5 w-1.5 rounded-full',
                                                    showProposed ? 'bg-teal-400' : 'bg-slate-500',
                                                )}
                                            />
                                            Show Proposed
                                        </button>
                                    )}
                                    <span className="flex h-8 items-center text-xs text-muted-foreground">
                                        {totalEngagements} {pluralize(totalEngagements, 'result')}
                                    </span>
                                </>}
                            >
                                <FilterField label="Status">
                                    <MultiSelectFilter
                                        label="All statuses" countNoun="status" countNounPlural="statuses" searchable={false}
                                        options={ENGAGEMENT_STATUSES
                                            .filter((st) => canSeeProposed || st.value !== ENGAGEMENT_PIPELINE || filters.status.includes(st.value))
                                            .map((st) => ({ value: st.value, label: st.label }))}
                                        selected={filters.status} onChange={(v) => setP({ status: v })}
                                    />
                                </FilterField>
                                <FilterField label="Type">
                                    <MultiSelectFilter
                                        label="All types" countNoun="type"
                                        options={[...new Set([...engagementTypes.map((t) => t.name), ...filters.type])]
                                            .map((name) => ({ value: name, label: typeLabels[name] || name }))}
                                        selected={filters.type} onChange={(v) => setP({ type: v })}
                                        searchPlaceholder="Search types…"
                                    />
                                </FilterField>
                                <FilterField label="Tags">
                                    <MultiSelectFilter
                                        label="All tags" icon={TagIcon} countNoun="tag"
                                        options={engagementTags.map((t) => ({ value: t.id, label: t.name, color: t.color }))}
                                        selected={filters.tag} onChange={(v) => setP({ tag: v })}
                                        searchPlaceholder="Search tags…"
                                    />
                                </FilterField>
                                <FilterField label="Starts">
                                    <DateRangeFilter from={filters.from} to={filters.to}
                                        onChange={(from, to) => setP({ from, to })} />
                                </FilterField>
                                <FilterField label="Created">
                                    <DateRangeFilter from={filters.created_after} to={filters.created_before}
                                        onChange={(from, to) => setP({ created_after: from, created_before: to })} />
                                </FilterField>
                            </ListFilterBar>
                            )}
                        </div>
                    </CardContent>
                </Card>

                {/* Engagements Table */}
                <Card className="border-slate-800 bg-slate-900/50 backdrop-blur-xs">
                    <CardContent className="pt-6">
                        {/* Infinite mode: only the footer below (it loads as it scrolls into view). */}
                        {paginationBar && !paging.infinite && <div className="pb-3">{paginationBar}</div>}

                        <LoadSwap loading={isLoading}>
                            {isLoading ? (
                                <TableRowsSkeleton rows={expected.rows} rowHeight={expected.rowHeight ?? 73} emptyHeader emptyHeight={160}
                                    className="border border-transparent" label="Loading engagements" />
                            ) : error ? (
                                <QueryError title="Couldn't load engagements" error={error} onRetry={() => { void engagementsQuery.refetch(); }} />
                            ) : (
                                <div className="rounded-md border border-slate-800">
                                    <Table>
                                        <TableHeader>
                                            <TableRow className="border-slate-800 hover:bg-transparent">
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
                                                    onClick={() => handleSort('engagement_type')}
                                                >
                                                    <div className="flex items-center">
                                                        Type <SortIcon field="engagement_type" />
                                                    </div>
                                                </TableHead>
                                                <TableHead
                                                    className="text-slate-300 cursor-pointer hover:text-white transition-colors"
                                                    onClick={() => handleSort('status')}
                                                >
                                                    <div className="flex items-center">
                                                        Status <SortIcon field="status" />
                                                    </div>
                                                </TableHead>
                                                <TableHead className="text-slate-300">Marking</TableHead>
                                                <TableHead
                                                    className="text-slate-300 cursor-pointer hover:text-white transition-colors"
                                                    onClick={() => handleSort('start_date')}
                                                >
                                                    <div className="flex items-center">
                                                        Start Date <SortIcon field="start_date" />
                                                    </div>
                                                </TableHead>
                                                <TableHead
                                                    className="text-slate-300 cursor-pointer hover:text-white transition-colors"
                                                    onClick={() => handleSort('end_date')}
                                                >
                                                    <div className="flex items-center">
                                                        End Date <SortIcon field="end_date" />
                                                    </div>
                                                </TableHead>
                                                <CustomFieldListHeads entity="engagement" />
                                                <TableHead className="text-slate-300 text-right">Actions</TableHead>
                                            </TableRow>
                                        </TableHeader>
                                        <TableBody ref={bodyRef}>
                                            {filteredEngagements.length === 0 ? (
                                                <TableRow>
                                                    <TableCell colSpan={7} className="p-0">
                                                        <EmptyState icon={Briefcase} title={hasActiveFilters ? 'No engagements match your filters' : 'No engagements yet'} />
                                                    </TableCell>
                                                </TableRow>
                                            ) : (
                                                filteredEngagements.map((engagement) => (
                                                    <EngagementRow
                                                        key={engagement.id}
                                                        engagement={engagement}
                                                        handleView={handleView}
                                                        handleEdit={handleEdit}
                                                        handleDelete={handleDelete}
                                                        handleExport={handleExport}
                                                        isDeleting={deleteEngagement.isPending}
                                                        isExporting={isExporting}
                                                        typeLabels={typeLabels}
                                                        markingProfile={engagement.marking_profile_id ? markingProfilesById.get(engagement.marking_profile_id) : undefined}
                                                    />
                                                ))
                                            )}
                                        </TableBody>
                                    </Table>
                                </div>
                            )}
                        </LoadSwap>

                        {paginationBar && <div className="pt-4 border-t border-slate-800">{paginationBar}</div>}
                    </CardContent>
                </Card>

                <ConfirmDialog />

                {/* Export modal — plaintext-secret warning + optional AES passphrase */}
                {exportTarget && (
                    <EngagementExportModal
                        engagementId={exportTarget.id}
                        engagementName={exportTarget.name}
                        onClose={() => setExportTarget(null)}
                    />
                )}

                {/* Import preview modal — shows archive contents before commit */}
                {importPreview && (
                    <EngagementImportPreviewModal
                        preview={importPreview}
                        onCancel={handleCancelPreview}
                        onConfirm={handleConfirmPreview}
                        isImporting={isImporting}
                    />
                )}

                {/* Import passphrase prompt — opens when an encrypted archive is selected,
                    or when the backend returns the encrypted/decrypt 400. */}
                <Dialog open={!!importPwPrompt} onOpenChange={(open) => {
                    if (!open) {
                        setImportPwPrompt(null);
                        setImportPassphrase('');
                        setImportFile(null);
                    }
                }}>
                    <DialogContent className="sm:max-w-[480px] bg-slate-900 border-slate-700 text-white">
                        <DialogHeader>
                            <DialogTitle className="flex items-center gap-2 text-lg">
                                <KeyRound className="h-5 w-5 text-violet-400" />
                                Import passphrase required
                            </DialogTitle>
                            <DialogDescription className="text-slate-400">
                                <span className="text-white font-medium">{importPwPrompt?.file.name}</span> is
                                an AES-encrypted RedWire export. Enter the passphrase to decrypt and import it.
                            </DialogDescription>
                        </DialogHeader>
                        <div className="py-2 space-y-1">
                            <Label htmlFor="import-pw" className="text-xs text-slate-300">Passphrase</Label>
                            <Input
                                id="import-pw"
                                type="password"
                                autoComplete="off"
                                value={importPassphrase}
                                onChange={(e) => setImportPassphrase(e.target.value)}
                                onKeyDown={(e) => {
                                    if (e.key === 'Enter' && importPassphrase.length >= 16) {
                                        handleImportPwSubmit();
                                    }
                                }}
                                className="bg-slate-950 border-slate-700 text-white"
                                autoFocus
                            />
                            {importPassphrase.length > 0 && importPassphrase.length < 16 && (
                                <p className="text-xs text-red-400">Minimum 16 characters.</p>
                            )}
                        </div>
                        <DialogFooter>
                            <Button variant="outline" onClick={() => {
                                setImportPwPrompt(null);
                                setImportPassphrase('');
                                setImportFile(null);
                            }}>Cancel</Button>
                            <Button type="submit" onClick={handleImportPwSubmit} disabled={importPassphrase.length < 16}>
                                Decrypt &amp; preview
                            </Button>
                        </DialogFooter>
                    </DialogContent>
                </Dialog>

                {/* User Mapping Dialog */}
                <Dialog open={showUserMapping} onOpenChange={(open) => {
                    if (!open) {
                        setShowUserMapping(false);
                        setImportFile(null);
                        setUserMappingData(null);
                    }
                }}>
                    <DialogContent className="sm:max-w-[600px] bg-slate-900 border-slate-700 text-white max-h-[80vh] overflow-y-auto">
                        <DialogHeader>
                            <DialogTitle className="flex items-center gap-2 text-lg">
                                <Users className="h-5 w-5 text-amber-400" />
                                Map Users for Import
                            </DialogTitle>
                            <DialogDescription className="text-slate-400">
                                Importing <span className="text-white font-medium">{userMappingData?.engagementName}</span>.
                                Choose who each user from the export becomes here. Local matches are
                                pre-selected; anyone left on &ldquo;Assign to me&rdquo; is credited to you.
                            </DialogDescription>
                        </DialogHeader>

                        <div className="space-y-4 py-4">
                            {/* Users with a local match — pre-selected, still editable */}
                            {userMappingData?.matchedUsers && userMappingData.matchedUsers.length > 0 && (
                                <div>
                                    <h4 className="text-sm font-medium text-emerald-400 mb-2 flex items-center gap-1.5">
                                        <CheckCircle2 className="h-4 w-4" /> Local match found ({userMappingData.matchedUsers.length})
                                    </h4>
                                    <div className="space-y-3">
                                        {userMappingData.matchedUsers.map((u) => renderMappingRow(u, u.match === 'id' ? 'same account' : 'same username'))}
                                    </div>
                                </div>
                            )}

                            {/* Unmatched users — need mapping */}
                            {userMappingData?.unmatchedUsers && userMappingData.unmatchedUsers.length > 0 && (
                                <div>
                                    <h4 className="text-sm font-medium text-amber-400 mb-2 flex items-center gap-1.5">
                                        <AlertCircle className="h-4 w-4" /> Unmatched Users ({userMappingData.unmatchedUsers.length})
                                    </h4>
                                    <div className="space-y-3">
                                        {userMappingData.unmatchedUsers.map((u) => renderMappingRow(u))}
                                    </div>
                                </div>
                            )}
                        </div>

                        <DialogFooter className="gap-2">
                            <Button
                                variant="outline"
                                onClick={() => {
                                    setShowUserMapping(false);
                                    setImportFile(null);
                                    setUserMappingData(null);
                                }}
                                className="border-slate-700 text-slate-300"
                            >
                                Cancel
                            </Button>
                            <Button type="submit"
                                onClick={handleConfirmImportWithMapping}
                                disabled={isImporting}
                                className="bg-primary hover:bg-primary/90 text-white"
                            >
                                {isImporting ? (
                                    <><Spinner className="mr-2" /> Importing…</>
                                ) : (
                                    <><Upload className="h-4 w-4 mr-2" /> Import Engagement</>
                                )}
                            </Button>
                        </DialogFooter>
                    </DialogContent>
                </Dialog>
            </PageShell>
        </DashboardLayout>
    );
}
