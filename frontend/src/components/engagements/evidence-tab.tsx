'use client';

import { QueryError } from '@/components/ui/query-error';
import { EmptyState } from '@/components/ui/empty-state';
import { readPref, writePref } from '@/lib/prefs';
import { useState, useMemo, useEffect, useRef } from 'react';
import { useColumnVisibility, ColumnDef } from '@/lib/hooks/use-column-visibility';
import { ColumnToggle } from '@/components/ui/column-toggle';
import { ResultCount } from '@/components/ui/result-count';
import { ListPagination } from '@/components/ui/list-pagination';
import { useListParams } from '@/lib/hooks/use-list-params';
import { useListPaging } from '@/lib/hooks/use-list-paging';
import { LIST_ROW_CAPS } from '@/lib/list-row-caps';
import { type ParamSpec } from '@/lib/list-params';
import { useDebounce } from '@/lib/hooks/use-debounce';
import {
    Table,
    TableBody,
    TableCell,
    TableHead,
    TableHeader,
    TableRow
} from '@/components/ui/table';
import {
    Card,
    CardContent,
    CardDescription,
    CardHeader,
    CardTitle
} from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import {
    FileIcon,
    Plus,
    Download,
    Trash2,
    MessageSquare,
    CheckCircle2,
    XCircle,
    FileText,
    Image as ImageIcon,
    FileCode,
    Search,
    MoreVertical,
    ArrowUpDown,
    ArrowUp,
    ArrowDown,
    Bug,
    CheckSquare,
    Link2,
    FileBarChart,
} from 'lucide-react';
import { useEngagementEvidencePage, useUploadEvidence, useUpdateEvidence, useDeleteEvidence } from '@/lib/hooks/use-evidence';
import type { Evidence } from '@/lib/types';
import { getEvidenceDownloadUrl } from '@/lib/evidence-download';
import { Badge } from '@/components/ui/badge';
import { cn } from '@/lib/utils';
import { formatDistanceToNow } from 'date-fns';
import { formatBytes, parseUTCDate } from '@/lib/utils';
import { useRouter } from 'next/navigation';
import { toast } from 'sonner';
import { useCanEdit, useCanDelete, usePermission } from '@/lib/hooks/use-permissions';
import { useCreateParam } from '@/lib/hooks/use-create-param';
import {
    Dialog,
    DialogContent,
    DialogDescription,
    DialogFooter,
    DialogHeader,
    DialogTitle
} from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import { Input } from '@/components/ui/input';
import { FileDropzone, SelectedFileCard } from '@/components/ui/file-dropzone';
import { useUploadLimits } from '@/lib/hooks/use-upload-limits';
import { Textarea } from '@/components/ui/textarea';
import { useConfirmDialog, getErrorMessage } from '@/components/ui/confirm-dialog';
import { EvidenceLinkDialog } from '@/components/engagements/evidence-link-dialog';
import { UserAvatar } from '@/components/ui/user-avatar';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import {
    DropdownMenu,
    DropdownMenuContent,
    DropdownMenuItem,
    DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { Spinner } from '@/components/ui/spinner';
import { activate } from '@/lib/a11y';
import { TableRowsSkeleton } from '@/components/ui/skeletons';
import { LoadSwap } from '@/components/ui/load-swap';
import { useEngagementCounts } from '@/lib/hooks/use-engagements';
import { useExpectedRows } from '@/lib/hooks/use-expected-rows';
import { afterMenuClose } from '@/lib/after-menu-close';
import { PinMenuItem } from '@/components/layout/pin-button';
import { useMarkEvidenceAsReport } from '@/lib/hooks/use-engagement-reports';

interface EvidenceTabProps {
    engagementId: string;
}

const EVIDENCE_COLUMNS: ColumnDef[] = [
    { key: 'file',      label: 'File',       required: true },
    { key: 'context',   label: 'Context' },
    { key: 'linkedTo',  label: 'Linked To' },
    { key: 'size',      label: 'Size' },
    { key: 'uploaded',  label: 'Uploaded' },
    { key: 'createdBy', label: 'Created By' },
    { key: 'report',    label: 'Report' },
    { key: 'actions',   label: 'Actions',    required: true },
];

interface EvidenceRowProps {
    item: Evidence;
    engagementId: string;
    router: ReturnType<typeof useRouter>;
    getFileIcon: (mimeType?: string) => React.ReactNode;
    handleToggleReportStatus: (item: Evidence) => void;
    handleDelete: (item: Evidence) => void;
    onLink?: (item: Evidence) => void;
    /** Mark this engagement file as a report (report_generate); undefined hides it. */
    onMarkReport?: (item: Evidence) => void;
    col?: (key: string) => boolean;
}

const EvidenceRow = ({ item, engagementId, router, getFileIcon, handleToggleReportStatus, handleDelete, onLink, onMarkReport, col = () => true }: EvidenceRowProps) => {
    const canEdit = useCanEdit(engagementId, 'evidence', item.created_by);
    const canDelete = useCanDelete(engagementId, 'evidence', item.created_by);

    return (
        <TableRow
            key={item.id}
            className="border-slate-800 hover:bg-slate-800/30 group cursor-pointer"
            {...activate(() => router.push(`/engagements/${engagementId}/evidence/${item.id}?source=evidence`))}
        >
            <TableCell>
                <div className="flex items-center gap-3">
                    <div className="p-2 rounded-lg bg-slate-800 text-slate-400">
                        {getFileIcon(item.mime_type)}
                    </div>
                    <div className="flex flex-col">
                        <span className="flex items-center gap-1.5">
                            {/* Narrower beside the badge, so the column keeps its width. */}
                            <span className={cn('font-medium text-slate-200 truncate', item.report_id ? 'max-w-[136px]' : 'max-w-[200px]')}
                                title={item.original_filename}>
                                {item.original_filename}
                            </span>
                            {item.report_id && (
                                <Badge variant="outline" className="shrink-0 gap-1 px-1.5 py-0 h-4 text-[9px] bg-cyan-500/10 text-cyan-400 border-cyan-500/20"
                                    title="A report of this engagement (Reporting tab)">
                                    <FileBarChart className="h-2.5 w-2.5" /> Report
                                </Badge>
                            )}
                        </span>
                        {item.description && (
                            <span className="text-xs text-slate-500 italic truncate max-w-[200px]">
                                {item.description}
                            </span>
                        )}
                        {item.unresolved_thread_count && item.unresolved_thread_count > 0 ? (
                            <div className="flex items-center gap-1.5 mt-1">
                                <Badge variant="secondary" className="bg-amber-500/10 text-amber-500 border-amber-500/20 px-1 py-0 text-[9px] h-4 gap-1">
                                    <MessageSquare className="h-2.5 w-2.5" />
                                    {item.unresolved_thread_count} Unresolved
                                </Badge>
                            </div>
                        ) : null}
                    </div>
                </div>
            </TableCell>
            {col('context') && <TableCell>
                {item.finding_id ? (
                    <Badge variant="outline" className="text-[10px] bg-amber-500/10 text-amber-500 border-amber-500/20">Finding Evidence</Badge>
                ) : item.testcase_id ? (
                    <Badge variant="outline" className="text-[10px] bg-emerald-500/10 text-emerald-500 border-emerald-500/20">Test Case Evidence</Badge>
                ) : (
                    <Badge variant="outline" className="text-[10px] bg-blue-500/10 text-blue-500 border-blue-500/20">Engagement Evidence</Badge>
                )}
            </TableCell>}
            {col('linkedTo') && <TableCell>
                {item.finding_id && item.finding_title ? (
                    <button
                        className="flex items-center gap-2 text-sm text-red-400 hover:text-red-300 transition-colors group/link"
                        onClick={(e) => {
                            e.stopPropagation();
                            router.push(`/findings/${item.finding_id}?engagementId=${engagementId}&tab=evidence`);
                        }}
                    >
                        <Bug className="h-3.5 w-3.5 shrink-0" />
                        <span className="truncate max-w-[180px] group-hover/link:underline" title={item.finding_title}>{item.finding_title}</span>
                    </button>
                ) : item.testcase_id && item.testcase_title ? (
                    <button
                        className="flex items-center gap-2 text-sm text-emerald-400 hover:text-emerald-300 transition-colors group/link"
                        onClick={(e) => {
                            e.stopPropagation();
                            router.push(`/testcases/${item.testcase_id}?engagementId=${engagementId}&tab=evidence`);
                        }}
                    >
                        <CheckSquare className="h-3.5 w-3.5 shrink-0" />
                        <span className="truncate max-w-[180px] group-hover/link:underline" title={item.testcase_title}>{item.testcase_title}</span>
                    </button>
                ) : (
                    <span className="text-slate-600 text-sm">—</span>
                )}
            </TableCell>}
            {col('size') && <TableCell className="text-slate-400 text-xs">{formatBytes(item.file_size)}</TableCell>}
            {col('uploaded') && <TableCell className="text-slate-500 text-xs">{formatDistanceToNow(parseUTCDate(item.created_at), { addSuffix: true })}</TableCell>}
            {col('createdBy') && <TableCell>
                <TooltipProvider delayDuration={200}>
                    <Tooltip>
                        <TooltipTrigger asChild>
                            <div className="w-fit">
                                <UserAvatar
                                    user={{
                                        id: item.created_by,
                                        username: item.created_by_username || 'Unknown',
                                        profile_photo: item.created_by_profile_photo,
                                    }}
                                    className="h-7 w-7"
                                />
                            </div>
                        </TooltipTrigger>
                        <TooltipContent
                            side="top"
                            className="bg-slate-900 border-slate-700 text-white px-3 py-1.5 rounded-lg shadow-xl shadow-black/40"
                        >
                            <span className="text-xs">{item.created_by_username || 'Unknown'}</span>
                        </TooltipContent>
                    </Tooltip>
                </TooltipProvider>
            </TableCell>}
            {col('report') && <TableCell>
                <Button aria-label={item.include_in_report ? "Included in Report" : "Excluded from Report"}
                    size="icon"
                    variant="ghost"
                    onClick={(e) => {
                        e.stopPropagation();
                        if (canEdit) handleToggleReportStatus(item);
                    }}
                    disabled={!canEdit}
                    className={cn(
                        "h-8 w-8 rounded-full transition-all",
                        item.include_in_report
                            ? "text-green-500 bg-green-500/10 hover:bg-green-500/20"
                            : "text-slate-600 bg-slate-800/50 hover:bg-slate-800",
                        !canEdit && "opacity-50 cursor-not-allowed"
                    )}
                    title={item.include_in_report ? "Included in Report" : "Excluded from Report"}
                >
                    {item.include_in_report ? <CheckCircle2 className="h-4 w-4" /> : <XCircle className="h-4 w-4" />}
            </Button>
            </TableCell>}
            <TableCell className="text-right">
                <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                        <Button aria-label="More actions" variant="ghost" size="icon" className="h-8 w-8 text-slate-500 hover:text-white" onClick={(e) => e.stopPropagation()}>
                            <MoreVertical className="h-4 w-4" />
                        </Button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent className="bg-slate-900 border-slate-800 text-white" align="end">
                        <DropdownMenuItem className="text-slate-300 focus:bg-slate-800/50 focus:text-white" onClick={async (e) => {
                            e.stopPropagation();
                            try {
                                const url = await getEvidenceDownloadUrl(item.id);
                                window.open(url, '_blank');
                            } catch {
                                // surface via existing toast/error UI elsewhere
                            }
                        }}>
                            <Download className="h-4 w-4 mr-2" />
                            Download
                        </DropdownMenuItem>
                        {canEdit && (
                            <DropdownMenuItem className="text-slate-300 focus:bg-slate-800/50 focus:text-white" onClick={(e) => {
                                e.stopPropagation();
                                afterMenuClose(() => onLink?.(item));
                            }}>
                                <Link2 className="h-4 w-4 mr-2" />
                                Link to…
                            </DropdownMenuItem>
                        )}
                        {onMarkReport && !item.report_id && !item.finding_id && !item.testcase_id && (
                            <DropdownMenuItem className="text-slate-300 focus:bg-slate-800/50 focus:text-white" onClick={(e) => {
                                e.stopPropagation();
                                afterMenuClose(() => onMarkReport(item));
                            }}>
                                <FileBarChart className="h-4 w-4 mr-2" />
                                Mark as report
                            </DropdownMenuItem>
                        )}
                        <PinMenuItem kind="evidence" id={item.id} label={item.original_filename} engagementId={engagementId} className="text-slate-300 focus:bg-slate-800/50 focus:text-white" />
                        {canDelete && (
                            <DropdownMenuItem className="text-red-400 focus:bg-red-500/10 focus:text-red-400" onClick={(e) => {
                                e.stopPropagation();
                                afterMenuClose(() => handleDelete(item));
                            }}>
                                <Trash2 className="h-4 w-4 mr-2" />
                                Delete
                            </DropdownMenuItem>
                        )}
                    </DropdownMenuContent>
                </DropdownMenu>
            </TableCell>
        </TableRow>
    );
};

/** URL keys of the evidence list (prefixed e_ on the engagement page). */
function evidenceListSpec() {
    return {
        q: { kind: 'string' },
        sort: { kind: 'enum', values: ['created_at', 'original_filename', 'context', 'file_size', 'created_by_username'], default: readPref('redwire_sort_attachments_field') || 'created_at' },
        dir: { kind: 'enum', values: ['asc', 'desc'], default: readPref('redwire_sort_attachments_order') === 'asc' ? 'asc' : 'desc' },
        page: { kind: 'int', default: 1, min: 1 },
        size: { kind: 'int', default: 50, min: 1, max: 500 },
        // Show only the files that are reports.
        kind: { kind: 'enum', values: ['all', 'reports'], default: 'all' },
    } satisfies ParamSpec;
}

export function EvidenceTab({ engagementId }: EvidenceTabProps) {
    const uploadLimits = useUploadLimits();
    const router = useRouter();
    // View state lives in the URL (e_-prefixed: the engagement page hosts
    // several lists); the sort default is the last one this browser used.
    const evSpec = useMemo(() => evidenceListSpec(), []);
    const [ep, setEp] = useListParams(evSpec, 'e_');
    const paging = useListPaging({ maxRows: LIST_ROW_CAPS.evidence.max, page: ep.page, size: ep.size, setPage: (n) => setEp({ page: n }), setSize: (n) => setEp({ size: n }), resetKey: ep });
    const { data: evPage, isLoading, isFetching: evFetching, isError: loadFailed, error: loadError, refetch: refetchList } = useEngagementEvidencePage(engagementId, {
        q: ep.q || undefined, sort_by: ep.sort, sort_order: ep.dir as 'asc' | 'desc', ...paging.request,
        reports_only: ep.kind === 'reports' || undefined,
    });
    // The unfiltered count, for "N of M" and the empty state.
    const { data: evAll } = useEngagementEvidencePage(engagementId, { skip: 0, limit: 1 });
    const evidence = evPage?.rows ?? [];
    const evTotal = evPage?.total ?? 0;
    // The skeleton draws the rows that will arrive: the tab badge's count.
    const { data: counts } = useEngagementCounts(engagementId);
    const bodyRef = useRef<HTMLTableSectionElement>(null);
    const expected = useExpectedRows('eng-evidence', {
        known: counts?.evidence, skip: paging.request.skip, cap: paging.request.limit, fallback: 8,
        rendered: isLoading || loadFailed ? undefined : evidence.length, total: evTotal, bodyRef,
    });
    const uploadEvidence = useUploadEvidence({ engagementId });
    const updateEvidence = useUpdateEvidence();
    const deleteEvidence = useDeleteEvidence();
    const { confirm, ConfirmDialog } = useConfirmDialog();
    const handleMarkReport = async (item: Evidence) => {
        const ok = await confirm({
            title: 'Mark as report',
            description: `Record “${item.original_filename}” as a report of this engagement? It is listed on the Reporting tab (current when it is the newest, or once pinned) and stays in Evidence.`,
            confirmLabel: 'Mark as report',
        });
        if (!ok) return;
        try {
            await markReport.mutateAsync({ evidence_id: item.id });
            toast.success('Marked as a report', { description: 'Pin it on the Reporting tab to keep it current.' });
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to mark the file as a report'));
        }
    };

    const [isUploadDialogOpen, setIsUploadDialogOpen] = useState(false);
    const [linkingItem, setLinkingItem] = useState<Evidence | null>(null);

    // Permission guards
    const canCreateEvidence = usePermission(engagementId, 'evidence_create');
    const canMarkReport = usePermission(engagementId, 'report_generate');
    const markReport = useMarkEvidenceAsReport(engagementId);
    // A dashboard quick action links here with ?create=1.
    useCreateParam(canCreateEvidence, () => setIsUploadDialogOpen(true));

    const [uploadFile, setUploadFile] = useState<File | null>(null);
    const [description, setDescription] = useState('');
    const [searchTerm, setSearchTerm] = useState(ep.q);
    const debouncedEvSearch = useDebounce(searchTerm, 300);
    useEffect(() => { if (debouncedEvSearch !== ep.q) setEp({ q: debouncedEvSearch }); }, [debouncedEvSearch]); // eslint-disable-line react-hooks/exhaustive-deps
    useEffect(() => { setSearchTerm(ep.q); }, [ep.q]);
    const sortField = ep.sort;
    const sortOrder = ep.dir as 'asc' | 'desc';
    const setSort = (field: string, order: 'asc' | 'desc') => {
        setEp({ sort: field, dir: order });
        writePref('redwire_sort_attachments_field', field);
        writePref('redwire_sort_attachments_order', order);
    };

    // Stored prefs keep their pre-rename keys, so nobody's sort or columns reset.
    const [visibleCols, toggleCol] = useColumnVisibility('redwire_col_attachments', EVIDENCE_COLUMNS);
    const col = (key: string) => visibleCols.has(key);



    const SortIcon = ({ field, currentField, order }: { field: string, currentField: string, order: 'asc' | 'desc' }) => {
        if (currentField !== field) return <ArrowUpDown className="h-3 w-3 ml-1 opacity-50" />;
        return order === 'asc' ? <ArrowUp className="h-3 w-3 ml-1" /> : <ArrowDown className="h-3 w-3 ml-1" />;
    };

    // Searched and sorted on the server.
    const filteredEvidence = evidence;

    const handleUpload = async () => {
        if (!uploadFile) return;

        try {
            await uploadEvidence.mutateAsync({
                file: uploadFile,
                description
            });
            toast.success('File uploaded');
            setIsUploadDialogOpen(false);
            setUploadFile(null);
            setDescription('');
        } catch (err) {
            toast.error('Failed to upload file');
        }
    };

    const handleToggleReportStatus = async (item: Evidence) => {
        try {
            await updateEvidence.mutateAsync({
                id: item.id,
                includeInReport: !item.include_in_report
            });
            toast.success('Reporting status updated');
        } catch (err) {
            toast.error('Failed to update reporting status');
        }
    };

    const handleDelete = async (item: Evidence) => {
        const confirmed = await confirm({
            title: 'Delete Evidence',
            description: 'Are you sure you want to delete this evidence?',
        });
        if (!confirmed) return;

        try {
            await deleteEvidence.mutateAsync(item);
            toast.success('Evidence deleted');
        } catch (err) {
            toast.error(getErrorMessage(err, 'Failed to delete evidence'));
        }
    };

    const getFileIcon = (mimeType?: string) => {
        if (!mimeType) return <FileIcon className="h-4 w-4" />;
        if (mimeType.startsWith('image/')) return <ImageIcon className="h-4 w-4" />;
        if (mimeType.includes('pdf')) return <FileText className="h-4 w-4" />;
        if (mimeType.includes('javascript') || mimeType.includes('json') || mimeType.includes('html')) return <FileCode className="h-4 w-4" />;
        return <FileIcon className="h-4 w-4" />;
    };

    return (
        <Card className="border-slate-800 bg-slate-900/50">
            <CardHeader className="flex flex-row items-center justify-between">
                <div>
                    <CardTitle className="text-white">Engagement Evidence</CardTitle>
                    <CardDescription>All evidence on this engagement</CardDescription>
                </div>
                <div className="flex items-center gap-2">
                    <div className="relative w-64 mr-2">
                        <Search className="absolute left-2 top-2.5 h-4 w-4 text-slate-400" />
                        <Input placeholder="Search evidence…" className="pl-8 bg-slate-900/50 border-slate-700 text-xs h-9" value={searchTerm} onChange={(e) => setSearchTerm(e.target.value)} />
                    </div>
                    <Button size="sm" variant="outline" aria-pressed={ep.kind === 'reports'}
                        onClick={() => setEp({ kind: ep.kind === 'reports' ? 'all' : 'reports' })}
                        title="Show only report files"
                        className={cn('h-9 gap-1.5 text-xs border-slate-700',
                            ep.kind === 'reports' ? 'bg-cyan-500/10 text-cyan-400 border-cyan-500/30 hover:bg-cyan-500/20' : 'text-slate-400 hover:text-white')}>
                        <FileBarChart className="h-3.5 w-3.5" /> Reports
                    </Button>
                    {!isLoading && <ResultCount count={evTotal} total={evAll?.total} noun="evidence" className="mr-1" />}
                    <ColumnToggle columns={EVIDENCE_COLUMNS} visible={visibleCols} onToggle={toggleCol} />
                    {canCreateEvidence && (
                        <Button
                            onClick={() => setIsUploadDialogOpen(true)}
                            size="sm"
                            className="bg-primary hover:bg-primary/90"
                        >
                            <Plus className="h-4 w-4 mr-2" />
                            Upload Evidence
                        </Button>
                    )}
                </div>
            </CardHeader>
            <CardContent>
                <LoadSwap loading={isLoading}>
                    {isLoading ? (
                        <TableRowsSkeleton rows={expected.rows} rowHeight={expected.rowHeight ?? 69} emptyHeight={160} label="Loading evidence" />
                    ) : loadFailed ? (
                        <QueryError title="Couldn't load evidence" error={loadError} onRetry={() => { void refetchList(); }} />
                    ) : evidence.length === 0 ? (
                        <EmptyState icon={FileIcon} title={ep.kind === 'reports'
                            ? (ep.q ? 'No reports match your search' : 'No report files yet')
                            : ep.q ? 'No evidence match your search' : 'No evidence yet'} />
                    ) : (
                        <div className="overflow-x-auto">
                            <Table>
                                <TableHeader>
                                <TableRow className="border-slate-800 hover:bg-transparent">
                                    <TableHead className="text-slate-400 cursor-pointer hover:text-white transition-colors" onClick={() => setSort('original_filename', sortField === 'original_filename' && sortOrder === 'asc' ? 'desc' : 'asc')}>
                                        <div className="flex items-center">File <SortIcon field="original_filename" currentField={sortField} order={sortOrder} /></div>
                                    </TableHead>
                                    {col('context') && <TableHead className="text-slate-400 cursor-pointer hover:text-white transition-colors" onClick={() => setSort('context', sortField === 'context' && sortOrder === 'asc' ? 'desc' : 'asc')}><div className="flex items-center">Context <SortIcon field="context" currentField={sortField} order={sortOrder} /></div></TableHead>}
                                    {col('linkedTo') && <TableHead className="text-slate-400"><div className="flex items-center gap-1"><Link2 className="h-3 w-3" />Linked To</div></TableHead>}
                                    {col('size') && <TableHead className="text-slate-400 cursor-pointer hover:text-white transition-colors" onClick={() => setSort('file_size', sortField === 'file_size' && sortOrder === 'asc' ? 'desc' : 'asc')}><div className="flex items-center">Size <SortIcon field="file_size" currentField={sortField} order={sortOrder} /></div></TableHead>}
                                    {col('uploaded') && <TableHead className="text-slate-400 cursor-pointer hover:text-white transition-colors" onClick={() => setSort('created_at', sortField === 'created_at' ? (sortOrder === 'asc' ? 'desc' : 'asc') : 'desc')}><div className="flex items-center">Uploaded <SortIcon field="created_at" currentField={sortField} order={sortOrder} /></div></TableHead>}
                                    {col('createdBy') && <TableHead className="text-slate-400 cursor-pointer hover:text-white transition-colors" onClick={() => setSort('created_by_username', sortField === 'created_by_username' && sortOrder === 'asc' ? 'desc' : 'asc')}><div className="flex items-center">Created By <SortIcon field="created_by_username" currentField={sortField} order={sortOrder} /></div></TableHead>}
                                    {col('report') && <TableHead className="text-slate-400">Report</TableHead>}
                                    <TableHead className="text-slate-400 text-right">Actions</TableHead>
                                </TableRow>
                                </TableHeader>
                                <TableBody ref={bodyRef}>
                                    {filteredEvidence.map((item) => (
                                        <EvidenceRow
                                            key={item.id}
                                            item={item}
                                            engagementId={engagementId}
                                            router={router}
                                            getFileIcon={getFileIcon}
                                            handleToggleReportStatus={handleToggleReportStatus}
                                            handleDelete={handleDelete}
                                            onLink={setLinkingItem}
                                            onMarkReport={canMarkReport ? handleMarkReport : undefined}
                                            col={col}
                                        />
                                    ))}
                                </TableBody>
                            </Table>
                        </div>
                    )}
                </LoadSwap>
                <ListPagination
                    {...paging.pager} total={isLoading ? (expected.total ?? 0) : evTotal} isFetching={evFetching} placeholder={isLoading}
                />
            </CardContent>

            <EvidenceLinkDialog
                open={!!linkingItem}
                onOpenChange={(v) => { if (!v) setLinkingItem(null); }}
                engagementId={engagementId}
                evidence={linkingItem}
                onApply={async ({ findingId, testcaseId }) => {
                    if (!linkingItem) return;
                    try {
                        await updateEvidence.mutateAsync({ id: linkingItem.id, findingId, testcaseId });
                        toast.success(findingId || testcaseId ? 'Evidence linked' : 'Evidence unlinked');
                    } catch (err) {
                        toast.error(getErrorMessage(err, 'Failed to update link'));
                    }
                }}
            />

            <Dialog open={isUploadDialogOpen} onOpenChange={setIsUploadDialogOpen}>
                <DialogContent className="bg-slate-950 border-slate-800 text-white">
                    <DialogHeader>
                        <DialogTitle>Upload Engagement Evidence</DialogTitle>
                        <DialogDescription>
                            Attach a file directly to this engagement (e.g., Scope, RoE, notes).
                        </DialogDescription>
                    </DialogHeader>

                    <div className="space-y-4 py-4">
                        <div className="space-y-2">
                            <Label>File *</Label>
                            {!uploadFile ? (
                                <FileDropzone
                                    onFiles={(files) => setUploadFile(files[0])}
                                    maxSizeBytes={uploadLimits.evidence}
                                    disabled={uploadEvidence.isPending}
                                    compact
                                    hint="Scope, RoE, notes, or any artifact"
                                />
                            ) : (
                                <SelectedFileCard
                                    file={uploadFile}
                                    onRemove={() => setUploadFile(null)}
                                    disabled={uploadEvidence.isPending}
                                />
                            )}
                        </div>
                        <div className="space-y-2">
                            <Label htmlFor="description">Description</Label>
                            <Textarea
                                id="description"
                                placeholder="Describe this evidence…"
                                value={description}
                                onChange={(e) => setDescription(e.target.value)}
                                className="bg-slate-900 border-slate-700 text-white"
                                rows={3}
                            />
                        </div>
                    </div>

                    <DialogFooter>
                        <Button variant="ghost" onClick={() => setIsUploadDialogOpen(false)}>
                            Cancel
                        </Button>
                        <Button type="submit"
                            onClick={handleUpload}
                            disabled={!uploadFile || uploadEvidence.isPending}
                            className="bg-primary hover:bg-primary/90"
                        >
                            {uploadEvidence.isPending ? (
                                <>
                                    <Spinner className="mr-2" />
                                    Uploading…
                                </>
                            ) : (
                                'Upload'
                            )}
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>
            <ConfirmDialog />
        </Card >
    );
}
