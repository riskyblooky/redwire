'use client';

import { QueryError } from '@/components/ui/query-error';
import { EmptyState } from '@/components/ui/empty-state';
import { readPref, writePref } from '@/lib/prefs';
import { useState, useMemo, useEffect, useRef } from 'react';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import {
    useCleanupArtifact,
    useCleanupArtifactsPage,
    useCleanupFacets,
    useCreateCleanupArtifact,
    useUpdateCleanupArtifact,
    useDeleteCleanupArtifact,
    useLinkCleanupToFinding,
    useUnlinkCleanupFromFinding,
    useLinkCleanupToTestCase,
    useUnlinkCleanupFromTestCase,
    useLinkCleanupToAsset,
    useUnlinkCleanupFromAsset,
    CleanupArtifact,
} from '@/lib/hooks/use-cleanup-artifacts';
import { CleanupDetailModal } from './cleanup-detail-modal';
import { toast } from 'sonner';
import { Card, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { ResultCount } from '@/components/ui/result-count';
import { ListPagination } from '@/components/ui/list-pagination';
import { useListParams } from '@/lib/hooks/use-list-params';
import { useListPaging } from '@/lib/hooks/use-list-paging';
import { LIST_ROW_CAPS } from '@/lib/list-row-caps';
import { type ParamSpec } from '@/lib/list-params';
import { useDebounce } from '@/lib/hooks/use-debounce';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import {
    Dialog,
    DialogContent,
    DialogDescription,
    DialogFooter,
    DialogHeader,
    DialogTitle,
    DialogTrigger,
} from '@/components/ui/dialog';
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from '@/components/ui/select';
import {
    Trash2,
    Plus,
    MoreVertical,
    Search,
    Bug,
    CheckSquare,
    Pencil,
    Server,
    Package,
    CheckCircle2,
    Clock,
    MapPin,
    ArrowUpDown,
    ArrowUp,
    ArrowDown,
    Link2,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import {
    DropdownMenu,
    DropdownMenuContent,
    DropdownMenuItem,
    DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { useCanEdit, useCanDelete, usePermission } from '@/lib/hooks/use-permissions';
import { useCreateParam } from '@/lib/hooks/use-create-param';
import { useConfirmDialog, getErrorMessage } from '@/components/ui/confirm-dialog';
import { useEngagementNoteLinks } from '@/lib/hooks/use-notes';
import { StickyNote } from 'lucide-react';
import { LinkTooltip } from '@/components/ui/link-tooltip';
import { UserAvatar } from '@/components/ui/user-avatar';
import { displayNameFrom } from '@/lib/display-name';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import DiscussionSection from '@/components/discussions/discussion-section';
import { useAuthStore } from '@/stores/auth-store';
import { LinkEntityDialog, LinkedIdMap, LinkResourceType } from '@/components/ui/link-entity-dialog';
import { EntityClassificationField } from '@/components/marking/entity-classification-field';
import { cleanupStatusStyle, CLEANUP_ARTIFACT_TYPES, CLEANUP_STATUSES, cleanupArtifactType } from '@/lib/cleanup-status';
import { Spinner } from '@/components/ui/spinner';
import { activate } from '@/lib/a11y';
import { track } from '@/lib/usage-features';
import { TableRowsSkeleton } from '@/components/ui/skeletons';
import { LoadSwap } from '@/components/ui/load-swap';
import { useEngagementCounts } from '@/lib/hooks/use-engagements';
import { useExpectedRows } from '@/lib/hooks/use-expected-rows';
import { afterMenuClose } from '@/lib/after-menu-close';
import { PinMenuItem } from '@/components/layout/pin-button';

interface CleanupTabProps {
    engagementId: string;
}



const getTypeConfig = cleanupArtifactType;

const defaultForm = {
    title: '',
    artifact_type: 'SSH_KEY' as CleanupArtifact['artifact_type'],
    status: 'PENDING' as CleanupArtifact['status'],
    location: '',
    description: '',
    cleanup_notes: '',
    classification_level: '' as string,
    classification_suffix: '' as string,
};

/** URL keys of the cleanup list (prefixed c_ on the engagement page). */
function cleanupListSpec() {
    return {
        q: { kind: 'string' },
        status: { kind: 'enum', values: ['ALL', 'PENDING', 'CLEANED', 'PARTIALLY_CLEANED', 'NOT_APPLICABLE'], default: 'ALL' },
        sort: { kind: 'enum', values: ['title', 'artifact_type', 'status', 'created_by_username', 'created_at'], default: readPref('redwire_sort_cleanup_field') || 'title' },
        dir: { kind: 'enum', values: ['asc', 'desc'], default: readPref('redwire_sort_cleanup_order') === 'desc' ? 'desc' : 'asc' },
        page: { kind: 'int', default: 1, min: 1 },
        size: { kind: 'int', default: 50, min: 1, max: 500 },
    } satisfies ParamSpec;
}

export function CleanupTab({ engagementId }: CleanupTabProps) {
    // View state lives in the URL (c_-prefixed: the engagement page hosts
    // several lists); the sort default is the last one this browser used.
    const cleanupSpec = useMemo(() => cleanupListSpec(), []);
    const [cp, setCp] = useListParams(cleanupSpec, 'c_');
    const paging = useListPaging({ maxRows: LIST_ROW_CAPS.cleanup.max, page: cp.page, size: cp.size, setPage: (n) => setCp({ page: n }), setSize: (n) => setCp({ size: n }), resetKey: cp });
    const [searchQuery, setSearchQuery] = useState(cp.q);
    const debouncedCleanupSearch = useDebounce(searchQuery, 300);
    useEffect(() => { if (debouncedCleanupSearch !== cp.q) setCp({ q: debouncedCleanupSearch }); }, [debouncedCleanupSearch]); // eslint-disable-line react-hooks/exhaustive-deps
    useEffect(() => { setSearchQuery(cp.q); }, [cp.q]);
    const statusFilter = cp.status;
    const setStatusFilter = (v: string) => setCp({ status: v });
    const sortField = cp.sort;
    const sortOrder = cp.dir as 'asc' | 'desc';
    const { data: cleanupPage, isLoading, isFetching: cleanupFetching, refetch, isError: loadFailed, error: loadError } = useCleanupArtifactsPage({
        engagement_id: engagementId,
        q: cp.q || undefined,
        status: statusFilter === 'ALL' ? undefined : [statusFilter],
        sort_by: sortField,
        sort_order: sortOrder,
        ...paging.request,
    });
    const artifacts = cleanupPage?.rows ?? [];
    const cleanupTotal = cleanupPage?.total ?? 0;
    // The skeleton draws the rows that will arrive: the tab badge's count.
    const { data: counts } = useEngagementCounts(engagementId);
    const bodyRef = useRef<HTMLTableSectionElement>(null);
    const expected = useExpectedRows('eng-cleanup', {
        known: counts?.cleanup, skip: paging.request.skip, cap: paging.request.limit, fallback: 4,
        rendered: isLoading || loadFailed ? undefined : artifacts.length, total: cleanupTotal, bodyRef,
    });
    const { data: cleanupFacets } = useCleanupFacets(engagementId);
    const { data: noteLinks } = useEngagementNoteLinks(engagementId);
    const user = useAuthStore((s) => s.user);

    // Note count per cleanup artifact
    const noteCountByCleanup = useMemo(() => {
        const map: Record<string, number> = {};
        Object.entries((noteLinks?.cleanup_artifact ?? {})).forEach(([cid, arr]) => { map[cid] = arr.length; });
        return map;
    }, [noteLinks]);

    const createMutation = useCreateCleanupArtifact();
    const updateMutation = useUpdateCleanupArtifact();
    const deleteMutation = useDeleteCleanupArtifact();
    const linkToFinding = useLinkCleanupToFinding();
    const unlinkFromFinding = useUnlinkCleanupFromFinding();
    const linkToTestCase = useLinkCleanupToTestCase();
    const unlinkFromTestCase = useUnlinkCleanupFromTestCase();
    const linkToAsset = useLinkCleanupToAsset();
    const unlinkFromAsset = useUnlinkCleanupFromAsset();

    const canCreate = usePermission(engagementId, 'cleanup_create');
    const { confirm, ConfirmDialog } = useConfirmDialog();

    const [isAddOpen, setIsAddOpen] = useState(false);
    // A dashboard quick action links here with ?create=1.
    useCreateParam(canCreate, () => setIsAddOpen(true));
    const [isEditOpen, setIsEditOpen] = useState(false);
    const [isLinkOpen, setIsLinkOpen] = useState(false);
    const [viewArtifact, setViewArtifact] = useState<CleanupArtifact | null>(null);
    const [isViewOpen, setIsViewOpen] = useState(false);
    const [linkingArtifact, setLinkingArtifact] = useState<CleanupArtifact | null>(null);
    const [isSubmitting, setIsSubmitting] = useState(false);
    const [form, setForm] = useState({ ...defaultForm });
    const [editId, setEditId] = useState<string | null>(null);

    // Filtered, searched and sorted on the server.
    const filtered = artifacts;
    const setSort = (field: string, order: 'asc' | 'desc') => {
        setCp({ sort: field, dir: order });
        writePref('redwire_sort_cleanup_field', field);
        writePref('redwire_sort_cleanup_order', order);
    };
    const setSortOrder = (order: 'asc' | 'desc') => setSort(sortField, order);

    const SortIcon = ({ field, currentField, order }: { field: string, currentField: string, order: 'asc' | 'desc' }) => {
        if (currentField !== field) return <ArrowUpDown className="h-3 w-3 ml-1 opacity-50" />;
        return order === 'asc' ? <ArrowUp className="h-3 w-3 ml-1" /> : <ArrowDown className="h-3 w-3 ml-1" />;
    };

    const sortedArtifacts = artifacts;

    // Stats
    const totalCount = cleanupFacets?.total ?? 0;
    const pendingCount = cleanupFacets?.statuses.PENDING ?? 0;
    const cleanedCount = cleanupFacets?.statuses.CLEANED ?? 0;

    // Handlers
    const handleCreate = async () => {
        if (!form.title.trim()) { toast.error('Title is required'); return; }
        setIsSubmitting(true);
        try {
            await createMutation.mutateAsync({ ...form, engagement_id: engagementId, classification_level: form.classification_level || null, classification_suffix: form.classification_suffix || null });
            toast.success('Cleanup artifact created');
            setForm({ ...defaultForm });
            setIsAddOpen(false);
            refetch();
        } catch (e) {
            toast.error(getErrorMessage(e, 'Failed to create'));
        } finally { setIsSubmitting(false); }
    };

    const handleEdit = (artifact: CleanupArtifact) => {
        setEditId(artifact.id);
        setForm({
            title: artifact.title,
            artifact_type: artifact.artifact_type,
            status: artifact.status,
            location: artifact.location || '',
            description: artifact.description || '',
            cleanup_notes: artifact.cleanup_notes || '',
            classification_level: artifact.classification_level || '',
            classification_suffix: artifact.classification_suffix || '',
        });
        setIsEditOpen(true);
    };

    const handleUpdate = async () => {
        if (!editId) return;
        setIsSubmitting(true);
        try {
            await updateMutation.mutateAsync({ id: editId, ...form, classification_level: form.classification_level || null, classification_suffix: form.classification_suffix || null });
            toast.success('Cleanup artifact updated');
            setIsEditOpen(false);
            setEditId(null);
            refetch();
        } catch (e) {
            toast.error(getErrorMessage(e, 'Failed to update'));
        } finally { setIsSubmitting(false); }
    };

    const handleDelete = async (id: string) => {
        const ok = await confirm({
            title: 'Delete Cleanup Artifact',
            description: 'This will permanently remove the cleanup artifact. Continue?',
        });
        if (!ok) return;
        try {
            await deleteMutation.mutateAsync(id);
            toast.success('Cleanup artifact deleted');
            refetch();
        } catch (e) {
            toast.error(getErrorMessage(e, 'Failed to delete'));
        }
    };

    const handleStatusToggle = async (artifact: CleanupArtifact) => {
        const nextStatus = artifact.status === 'PENDING' ? 'CLEANED' : 'PENDING';
        try {
            await updateMutation.mutateAsync({ id: artifact.id, status: nextStatus });
            toast.success(`Marked as ${nextStatus === 'CLEANED' ? 'Cleaned' : 'Pending'}`);
            refetch();
        } catch { toast.error('Failed to update status'); }
    };

    const openLinkDialog = (artifact: CleanupArtifact) => {
        setLinkingArtifact(artifact);
        setIsLinkOpen(true);
    };

    // Map LinkResourceType → existing cleanup link/unlink mutations.
    const handleEntityLink = async (type: LinkResourceType, resourceId: string) => {
        if (!linkingArtifact) return;
        const args = { artifactId: linkingArtifact.id };
        if (type === 'findings') await linkToFinding.mutateAsync({ ...args, findingId: resourceId });
        if (type === 'testcases') await linkToTestCase.mutateAsync({ ...args, testcaseId: resourceId });
        if (type === 'assets') await linkToAsset.mutateAsync({ ...args, assetId: resourceId });
    };
    const handleEntityUnlink = async (type: LinkResourceType, resourceId: string) => {
        if (!linkingArtifact) return;
        const args = { artifactId: linkingArtifact.id };
        if (type === 'findings') await unlinkFromFinding.mutateAsync({ ...args, findingId: resourceId });
        if (type === 'testcases') await unlinkFromTestCase.mutateAsync({ ...args, testcaseId: resourceId });
        if (type === 'assets') await unlinkFromAsset.mutateAsync({ ...args, assetId: resourceId });
    };

    const linkingArtifactLinkedIds: LinkedIdMap = {
        findings: new Set((linkingArtifact?.findings ?? []).map((f) => f.id)),
        testcases: new Set((linkingArtifact?.testcases ?? []).map((t) => t.id)),
        assets: new Set((linkingArtifact?.assets ?? []).map((a) => a.id)),
        vault_items: new Set(),
        cleanup_artifacts: new Set(),
        intel: new Set(),
        infra: new Set(),
    };

    const handleViewArtifact = (artifact: CleanupArtifact) => {
        setViewArtifact(artifact);
        setIsViewOpen(true);
    };

    // ?cleanupId=: one artifact opened from a link (a sidebar pin or recent):
    // its detail opens whatever page / filter the list is on, and closing it
    // drops the parameter.
    const searchParams = useSearchParams();
    const router = useRouter();
    const pathname = usePathname();
    const focusId = searchParams?.get('cleanupId') || null;
    const { data: focusFetched, isError: focusFailed } = useCleanupArtifact(focusId || undefined);
    const dropFocusParam = () => {
        const p = new URLSearchParams(searchParams?.toString() || '');
        p.delete('cleanupId');
        router.replace(`${pathname}?${p.toString()}`, { scroll: false });
    };
    useEffect(() => {
        if (!focusId) return;
        if (focusFetched && focusFetched.id === focusId && focusFetched.engagement_id === engagementId) {
            setViewArtifact(focusFetched);
            setIsViewOpen(true);
        } else if (focusFailed || (focusFetched && focusFetched.engagement_id !== engagementId)) {
            toast.error("That cleanup artifact isn't available");
            dropFocusParam();
        }
    }, [focusId, focusFetched, focusFailed, engagementId]); // eslint-disable-line react-hooks/exhaustive-deps
    const setViewOpen = (open: boolean) => {
        setIsViewOpen(open);
        if (!open && focusId) dropFocusParam();
    };

    // ============================================================
    // RENDER
    // ============================================================
    return (
        <>
            <div className="space-y-6">
                {/* Stats Bar */}
                <div className="grid grid-cols-3 gap-4">
                    <Card className="border-slate-800 bg-slate-900/40 backdrop-blur-xs">
                        <CardContent className="p-4 flex items-center gap-3">
                            <div className="p-2 rounded-lg bg-indigo-500/10 border border-indigo-500/20">
                                <Package className="h-4 w-4 text-indigo-400" />
                            </div>
                            <div>
                                <p className="text-2xl font-bold text-white">{totalCount}</p>
                                <p className="text-[10px] text-slate-500 uppercase tracking-wider font-bold">Total</p>
                            </div>
                        </CardContent>
                    </Card>
                    <Card className="border-slate-800 bg-slate-900/40 backdrop-blur-xs">
                        <CardContent className="p-4 flex items-center gap-3">
                            <div className="p-2 rounded-lg bg-yellow-500/10 border border-yellow-500/20">
                                <Clock className="h-4 w-4 text-yellow-400" />
                            </div>
                            <div>
                                <p className="text-2xl font-bold text-white">{pendingCount}</p>
                                <p className="text-[10px] text-slate-500 uppercase tracking-wider font-bold">Pending</p>
                            </div>
                        </CardContent>
                    </Card>
                    <Card className="border-slate-800 bg-slate-900/40 backdrop-blur-xs">
                        <CardContent className="p-4 flex items-center gap-3">
                            <div className="p-2 rounded-lg bg-emerald-500/10 border border-emerald-500/20">
                                <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                            </div>
                            <div>
                                <p className="text-2xl font-bold text-white">{cleanedCount}</p>
                                <p className="text-[10px] text-slate-500 uppercase tracking-wider font-bold">Cleaned</p>
                            </div>
                        </CardContent>
                    </Card>
                </div>

                {/* Header / Actions */}
                <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
                    <div className="flex items-center gap-3 flex-1">
                        <div className="relative flex-1 max-w-md">
                            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-500" />
                            <Input
                                placeholder="Search cleanup artifacts…"
                                className="pl-10 bg-slate-900/50 border-slate-800 text-white h-10 rounded-xl focus:ring-primary/20"
                                value={searchQuery}
                                onChange={(e) => setSearchQuery(e.target.value)}
                            />
                        </div>
                        <Select value={statusFilter} onValueChange={setStatusFilter}>
                            <SelectTrigger className="w-[160px] bg-slate-900/50 border-slate-800 text-white h-10 rounded-xl">
                                <SelectValue placeholder="Filter status" />
                            </SelectTrigger>
                            <SelectContent className="bg-slate-900 border-slate-800 text-white">
                                <SelectItem value="ALL">All Statuses</SelectItem>
                                {CLEANUP_STATUSES.map(st => <SelectItem key={st.value} value={st.value}>{st.label}</SelectItem>)}
                            </SelectContent>
                        </Select>
                        <ResultCount count={cleanupTotal} total={cleanupFacets?.total} noun="artifact" />
                    </div>

                    {canCreate && (
                        <Dialog open={isAddOpen} onOpenChange={setIsAddOpen}>
                            <DialogTrigger asChild>
                                <Button
                                    className="bg-primary hover:bg-primary/90 text-white rounded-xl shadow-lg shadow-primary/20"
                                    onClick={() => setForm({ ...defaultForm })}
                                    {...track('cleanup.create')}
                                >
                                    <Plus className="h-4 w-4 mr-2" />
                                    Add Cleanup Item
                                </Button>
                            </DialogTrigger>
                            <DialogContent className="bg-slate-900 border-slate-800 text-white sm:max-w-[550px]">
                                <DialogHeader>
                                    <DialogTitle>Add Cleanup Artifact</DialogTitle>
                                    <DialogDescription className="text-slate-400">
                                        Document an artifact left behind that requires cleanup.
                                    </DialogDescription>
                                </DialogHeader>
                                <ArtifactForm form={form} setForm={setForm} engagementId={engagementId} />
                                <DialogFooter>
                                    <Button variant="ghost" onClick={() => setIsAddOpen(false)} disabled={isSubmitting}>Cancel</Button>
                                    <Button type="submit" className="bg-primary hover:bg-primary/90" onClick={handleCreate} disabled={isSubmitting}>
                                        {isSubmitting ? <Spinner /> : 'Create'}
                                    </Button>
                                </DialogFooter>
                            </DialogContent>
                        </Dialog>
                    )}
                </div>

                {/* Table */}
                <LoadSwap loading={isLoading}>
                    {isLoading ? (
                        // The bordered table card: its 1px border, header and rows.
                        <TableRowsSkeleton rows={expected.rows} headerHeight={39.5} rowHeight={expected.rowHeight ?? 62}
                            emptyHeight={180} className={expected.rows > 0 ? 'border border-transparent' : undefined} label="Loading cleanup artifacts" />
                    ) : loadFailed ? (
                        <QueryError title="Couldn't load cleanup artifacts" error={loadError} onRetry={() => { void refetch(); }} />
                    ) : filtered.length === 0 ? (
                        <EmptyState icon={Package}
                            title={totalCount ? 'No cleanup artifacts match your search or filters' : 'No cleanup artifacts yet'}
                            description={totalCount ? undefined : 'Document red team artifacts that require cleanup.'} />
                    ) : (
                        <Card className="border-slate-800 bg-slate-900/40 backdrop-blur-xs overflow-hidden">
                            <div className="overflow-x-auto">
                                <table className="w-full">
                                    <thead>
                                        <tr className="border-b border-slate-800">
                                            <th
                                                className="text-left px-4 py-3 text-[10px] uppercase tracking-wider text-slate-500 font-bold cursor-pointer hover:text-white transition-colors"
                                                onClick={() => {
                                                    if (sortField === 'title') setSortOrder(sortOrder === 'asc' ? 'desc' : 'asc');
                                                    else setSort('title', 'asc');
                                                }}
                                            >
                                                <div className="flex items-center">
                                                    Title <SortIcon field="title" currentField={sortField} order={sortOrder} />
                                                </div>
                                            </th>
                                            <th
                                                className="text-left px-4 py-3 text-[10px] uppercase tracking-wider text-slate-500 font-bold cursor-pointer hover:text-white transition-colors"
                                                onClick={() => {
                                                    if (sortField === 'artifact_type') setSortOrder(sortOrder === 'asc' ? 'desc' : 'asc');
                                                    else setSort('artifact_type', 'asc');
                                                }}
                                            >
                                                <div className="flex items-center">
                                                    Type <SortIcon field="artifact_type" currentField={sortField} order={sortOrder} />
                                                </div>
                                            </th>
                                            <th
                                                className="text-left px-4 py-3 text-[10px] uppercase tracking-wider text-slate-500 font-bold cursor-pointer hover:text-white transition-colors"
                                                onClick={() => {
                                                    if (sortField === 'status') setSortOrder(sortOrder === 'asc' ? 'desc' : 'asc');
                                                    else setSort('status', 'asc');
                                                }}
                                            >
                                                <div className="flex items-center">
                                                    Status <SortIcon field="status" currentField={sortField} order={sortOrder} />
                                                </div>
                                            </th>
                                            <th className="text-left px-4 py-3 text-[10px] uppercase tracking-wider text-slate-500 font-bold">Location</th>
                                            <th className="text-left px-4 py-3 text-[10px] uppercase tracking-wider text-slate-500 font-bold">Links</th>
                                            <th
                                                className="text-left px-4 py-3 text-[10px] uppercase tracking-wider text-slate-500 font-bold cursor-pointer hover:text-white transition-colors"
                                                onClick={() => {
                                                    if (sortField === 'created_by_username') setSortOrder(sortOrder === 'asc' ? 'desc' : 'asc');
                                                    else setSort('created_by_username', 'asc');
                                                }}
                                            >
                                                <div className="flex items-center">
                                                    Created By <SortIcon field="created_by_username" currentField={sortField} order={sortOrder} />
                                                </div>
                                            </th>
                                            <th className="text-right px-4 py-3 text-[10px] uppercase tracking-wider text-slate-500 font-bold">Actions</th>
                                        </tr>
                                    </thead>
                                    <tbody ref={bodyRef}>
                                        {sortedArtifacts.map((artifact) => (
                                            <ArtifactRow
                                                key={artifact.id}
                                                artifact={artifact}
                                                engagementId={engagementId}
                                                onEdit={handleEdit}
                                                onDelete={handleDelete}
                                                onLink={openLinkDialog}
                                                onStatusToggle={handleStatusToggle}
                                                onView={handleViewArtifact}
                                                noteCount={noteCountByCleanup[artifact.id] || 0}
                                            />
                                        ))}
                                    </tbody>
                                </table>
                            </div>
                        </Card>
                    )}
                </LoadSwap>
                <ListPagination
                    {...paging.pager} total={isLoading ? (expected.total ?? 0) : cleanupTotal} isFetching={cleanupFetching} placeholder={isLoading}
                />

                {/* Cleanup Discussions */}
                <DiscussionSection
                    engagementId={engagementId}
                    resourceType="cleanup_artifact"
                    resourceId={engagementId}
                    currentUserId={user?.id}
                />
            </div>

            {/* Edit Dialog */}
            <Dialog open={isEditOpen} onOpenChange={setIsEditOpen}>
                <DialogContent className="bg-slate-900 border-slate-800 text-white sm:max-w-[550px]">
                    <DialogHeader>
                        <DialogTitle>Edit Cleanup Artifact</DialogTitle>
                        <DialogDescription className="text-slate-400">
                            Update the details of this cleanup item.
                        </DialogDescription>
                    </DialogHeader>
                    <ArtifactForm form={form} setForm={setForm} engagementId={engagementId} />
                    <DialogFooter>
                        <Button variant="ghost" onClick={() => setIsEditOpen(false)} disabled={isSubmitting}>Cancel</Button>
                        <Button type="submit" className="bg-primary hover:bg-primary/90" onClick={handleUpdate} disabled={isSubmitting}>
                            {isSubmitting ? <Spinner /> : 'Update'}
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>

            {/* Link Dialog — unified shared modal */}
            {linkingArtifact && (
                <LinkEntityDialog
                    open={isLinkOpen}
                    onOpenChange={setIsLinkOpen}
                    engagementId={engagementId}
                    entityType="cleanup_artifact"
                    entityId={linkingArtifact.id}
                    entityName={linkingArtifact.title}
                    linkedIds={linkingArtifactLinkedIds}
                    onLink={handleEntityLink}
                    onUnlink={handleEntityUnlink}
                />
            )}

            <ConfirmDialog />

            <CleanupDetailModal
                artifact={viewArtifact}
                open={isViewOpen}
                onOpenChange={setViewOpen}
            />
        </>
    );
}


// ─── Sub-components ──────────────────────────────────────────────

function ArtifactForm({ form, setForm, engagementId }: { form: typeof defaultForm; setForm: (f: typeof defaultForm) => void; engagementId: string }) {
    return (
        <div className="space-y-4 py-4">
            <div className="grid grid-cols-2 gap-4">
                <div className="space-y-2">
                    <Label>Title</Label>
                    <Input
                        value={form.title}
                        onChange={(e) => setForm({ ...form, title: e.target.value })}
                        placeholder="e.g. SSH key on web-server-01"
                        className="bg-slate-950/50 border-slate-800"
                    />
                </div>
                <div className="space-y-2">
                    <Label>Type</Label>
                    <Select
                        value={form.artifact_type}
                        onValueChange={(v) => setForm({ ...form, artifact_type: v as CleanupArtifact['artifact_type'] })}
                    >
                        <SelectTrigger className="bg-slate-950/50 border-slate-800">
                            <SelectValue />
                        </SelectTrigger>
                        <SelectContent className="bg-slate-900 border-slate-800 text-white">
                            {CLEANUP_ARTIFACT_TYPES.map(t => (
                                <SelectItem key={t.value} value={t.value}>{t.label}</SelectItem>
                            ))}
                        </SelectContent>
                    </Select>
                </div>
            </div>
            <div className="grid grid-cols-2 gap-4">
                <div className="space-y-2">
                    <Label>Status</Label>
                    <Select
                        value={form.status}
                        onValueChange={(v) => setForm({ ...form, status: v as CleanupArtifact['status'] })}
                    >
                        <SelectTrigger className="bg-slate-950/50 border-slate-800">
                            <SelectValue />
                        </SelectTrigger>
                        <SelectContent className="bg-slate-900 border-slate-800 text-white">
                            {CLEANUP_STATUSES.map(st => <SelectItem key={st.value} value={st.value}>{st.label}</SelectItem>)}
                        </SelectContent>
                    </Select>
                </div>
                <div className="space-y-2">
                    <Label>Location</Label>
                    <Input
                        value={form.location}
                        onChange={(e) => setForm({ ...form, location: e.target.value })}
                        placeholder="e.g. 192.168.1.100:/root/.ssh"
                        className="bg-slate-950/50 border-slate-800"
                    />
                </div>
            </div>
            <div className="space-y-2">
                <Label>Description</Label>
                <Textarea
                    value={form.description}
                    onChange={(e) => setForm({ ...form, description: e.target.value })}
                    placeholder="Details of what was left behind and why…"
                    className="bg-slate-950/50 border-slate-800 h-20"
                />
            </div>
            <div className="space-y-2">
                <Label>Cleanup Notes</Label>
                <Textarea
                    value={form.cleanup_notes}
                    onChange={(e) => setForm({ ...form, cleanup_notes: e.target.value })}
                    placeholder="Steps to clean up or steps already taken…"
                    className="bg-slate-950/50 border-slate-800 h-20"
                />
            </div>
            <EntityClassificationField
                engagementId={engagementId}
                level={form.classification_level || null}
                suffix={form.classification_suffix || null}
                inheritLabel="Inherit (engagement default)"
                label="Classification Marking"
                onChange={(lvl, suf) => setForm({ ...form, classification_level: lvl || '', classification_suffix: suf || '' })}
            />
        </div>
    );
}

function ArtifactRow({
    artifact,
    engagementId,
    onEdit,
    onDelete,
    onLink,
    onStatusToggle,
    onView,
    noteCount,
}: {
    artifact: CleanupArtifact;
    engagementId: string;
    onEdit: (a: CleanupArtifact) => void;
    onDelete: (id: string) => void;
    onLink: (a: CleanupArtifact) => void;
    onStatusToggle: (a: CleanupArtifact) => void;
    onView: (a: CleanupArtifact) => void;
    noteCount?: number;
}) {
    const canEditCleanup = useCanEdit(engagementId, 'cleanup', artifact.created_by);
    const canDeleteCleanup = useCanDelete(engagementId, 'cleanup', artifact.created_by);
    const typeConfig = getTypeConfig(artifact.artifact_type);
    const statusCfg = cleanupStatusStyle(artifact.status);
    const TypeIcon = typeConfig.icon;
    const StatusIcon = statusCfg.icon;

    const findingsCount = artifact.findings?.length || 0;
    const testcasesCount = artifact.testcases?.length || 0;
    const assetsCount = artifact.assets?.length || 0;
    const nc = noteCount || 0;

    return (
        <tr className="border-b border-slate-800/50 hover:bg-slate-800/20 transition-colors group cursor-pointer" {...activate(() => onView(artifact))}>
            <td className="px-4 py-3">
                <div className="flex items-center gap-3">
                    <div className={cn("p-1.5 rounded-lg border", typeConfig.bg, typeConfig.border)}>
                        <TypeIcon className={cn("h-3.5 w-3.5", typeConfig.color)} />
                    </div>
                    <div className="min-w-0">
                        <p className="text-sm font-medium text-white truncate max-w-[250px]">{artifact.title}</p>
                        {artifact.description && (
                            <p className="text-[10px] text-slate-500 truncate max-w-[250px] mt-0.5">{artifact.description}</p>
                        )}
                    </div>
                </div>
            </td>
            <td className="px-4 py-3">
                <Badge variant="outline" className={cn("text-[10px] border", typeConfig.border, typeConfig.color, typeConfig.bg)}>
                    {typeConfig.label}
                </Badge>
            </td>
            <td className="px-4 py-3">
                <button
                    onClick={(e) => { e.stopPropagation(); onStatusToggle(artifact); }}
                    {...(artifact.status === 'PENDING' ? track('cleanup.mark_removed') : {})}
                    className={cn(
                        "inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[10px] font-bold border cursor-pointer transition-all hover:scale-105",
                        statusCfg.bg, statusCfg.border, statusCfg.color
                    )}
                >
                    <StatusIcon className="h-3 w-3" />
                    {statusCfg.short}
                </button>
            </td>
            <td className="px-4 py-3">
                {artifact.location ? (
                    <div className="flex items-center gap-1.5 text-xs text-slate-400">
                        <MapPin className="h-3 w-3 text-slate-600" />
                        <span className="truncate max-w-[180px]">{artifact.location}</span>
                    </div>
                ) : (
                    <span className="text-xs text-slate-600">—</span>
                )}
            </td>
            <td className="px-4 py-3">
                <div className="flex items-center gap-3">
                    <LinkTooltip
                        icon={<Bug className="h-3 w-3" />}
                        count={findingsCount}
                        items={(artifact.findings || []).map((f) => ({ name: f.title, href: `/findings/${f.id}?engagementId=${engagementId}&tab=cleanup` }))}
                        label="Findings"
                        colorClass="text-red-400"
                        countClass="text-[10px] font-bold"
                    />
                    <LinkTooltip
                        icon={<CheckSquare className="h-3 w-3" />}
                        count={testcasesCount}
                        items={(artifact.testcases || []).map((t) => ({ name: t.title, href: `/testcases/${t.id}?engagementId=${engagementId}&tab=cleanup` }))}
                        label="Test Cases"
                        colorClass="text-emerald-400"
                        countClass="text-[10px] font-bold"
                    />
                    <LinkTooltip
                        icon={<Server className="h-3 w-3" />}
                        count={assetsCount}
                        items={(artifact.assets || []).map((a) => ({ name: a.name, href: `/assets/${a.id}?engagementId=${engagementId}&tab=cleanup` }))}
                        label="Assets"
                        colorClass="text-primary"
                        countClass="text-[10px] font-bold"
                    />
                    <LinkTooltip
                        icon={<StickyNote className="h-3 w-3" />}
                        count={nc}
                        items={[]}
                        label="Notes"
                        colorClass="text-teal-400"
                        countClass="text-[10px] font-bold"
                    />
                    {findingsCount === 0 && testcasesCount === 0 && assetsCount === 0 && nc === 0 && (
                        <span className="text-[10px] text-slate-600">None</span>
                    )}
                </div>
            </td>
            <td className="px-4 py-3">
                <TooltipProvider delayDuration={200}>
                    <Tooltip>
                        <TooltipTrigger asChild>
                            <div className="w-fit">
                                <UserAvatar
                                    user={{
                                        id: artifact.created_by,
                                        full_name: artifact.created_by_full_name,
                                        username: artifact.created_by_username || 'System',
                                        profile_photo: artifact.created_by_profile_photo,
                                    }}
                                    className="h-7 w-7"
                                />
                            </div>
                        </TooltipTrigger>
                        <TooltipContent side="top">
                            <span className="text-xs">{displayNameFrom(artifact.created_by_full_name, artifact.created_by_username, 'System')}</span>
                        </TooltipContent>
                    </Tooltip>
                </TooltipProvider>
            </td>
            <td className="px-4 py-3 text-right">
                <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                        <Button aria-label="More actions" variant="ghost" size="icon" className="h-8 w-8 text-slate-500 hover:text-white" onClick={(e) => e.stopPropagation()}>
                            <MoreVertical className="h-4 w-4" />
                        </Button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent className="bg-slate-900 border-slate-800 text-white" align="end">
                        {canEditCleanup && (
                            <DropdownMenuItem className="text-slate-300 focus:bg-slate-800/50 focus:text-white" onClick={(e) => { e.stopPropagation(); afterMenuClose(() => onEdit(artifact)); }}>
                                <Pencil className="h-4 w-4 mr-2" />
                                Edit
                            </DropdownMenuItem>
                        )}
                        <DropdownMenuItem className="text-slate-300 focus:bg-slate-800/50 focus:text-white" onClick={(e) => { e.stopPropagation(); afterMenuClose(() => onLink(artifact)); }}>
                            <Link2 className="h-4 w-4 mr-2" />
                            Link Items
                        </DropdownMenuItem>
                        <PinMenuItem kind="cleanup" id={artifact.id} label={artifact.title} engagementId={engagementId} className="text-slate-300 focus:bg-slate-800/50 focus:text-white" />
                        {canDeleteCleanup && (
                            <DropdownMenuItem className="text-red-400 focus:bg-red-500/10 focus:text-red-400" onClick={(e) => { e.stopPropagation(); afterMenuClose(() => onDelete(artifact.id)); }}>
                                <Trash2 className="h-4 w-4 mr-2" />
                                Delete
                            </DropdownMenuItem>
                        )}
                    </DropdownMenuContent>
                </DropdownMenu>
            </td>
        </tr>
    );
}
